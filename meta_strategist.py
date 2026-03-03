#!/usr/bin/env python3
"""
Meta-Stratège — Script standalone que Claude exécute toutes les 4h.
Analyse la DB du bot, calcule des recommandations, écrit meta_config.json.

Usage:
    python meta_strategist.py
    # Ou via tâche planifiée Cowork (cron 0 */4 * * *)
"""
import json
import sqlite3
from datetime import datetime, timezone, timedelta
import config
from utils import logger


def analyze_and_recommend():
    """
    Analyse la DB et produit des recommandations.
    Écrit meta_config.json pour que le bot les applique.
    """
    logger.info("=" * 50)
    logger.info("  META-STRATÈGE — Analyse en cours")
    logger.info("=" * 50)

    db_path = config.DATABASE_PATH
    if db_path == ":memory:":
        logger.warning("DB en mémoire — pas de données à analyser")
        return

    try:
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row
    except Exception as e:
        logger.error(f"Impossible d'ouvrir la DB: {e}")
        return

    recommendations = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "strategy_weights": {},
        "regime_notes": {},
        "alerts": [],
        "suggestions": [],
    }

    # ── 1. Analyser la performance des stratégies ───────

    rows = conn.execute("""
        SELECT strategy_name,
               COUNT(*) as total_trades,
               SUM(CASE WHEN pnl >= 0 THEN 1 ELSE 0 END) as wins,
               SUM(pnl) as total_pnl,
               AVG(pnl) as avg_pnl,
               AVG(CASE WHEN pnl >= 0 THEN pnl ELSE NULL END) as avg_win,
               AVG(CASE WHEN pnl < 0 THEN pnl ELSE NULL END) as avg_loss
        FROM trades WHERE status = 'closed'
        GROUP BY strategy_name
    """).fetchall()

    strategy_perf = {}
    for r in rows:
        d = dict(r)
        name = d["strategy_name"]
        total = d["total_trades"]
        wins = d["wins"] or 0
        d["win_rate"] = wins / total if total > 0 else 0
        strategy_perf[name] = d

    # Calculer les poids recommandés
    for name in config.STRATEGY_WEIGHTS:
        if name not in strategy_perf or strategy_perf[name]["total_trades"] < 5:
            recommendations["strategy_weights"][name] = 1.0
            continue

        s = strategy_perf[name]
        wr = s["win_rate"]
        avg_win = abs(s["avg_win"] or 0)
        avg_loss = abs(s["avg_loss"] or 1)
        pf = avg_win / avg_loss if avg_loss > 0 else 1.0

        # Score : WR * PF, normalisé
        score = wr * min(pf, 3.0)
        weight = max(0.3, min(2.0, score * 2))  # Scale 0.3 - 2.0
        recommendations["strategy_weights"][name] = round(weight, 3)

        # Alertes
        if wr < 0.35 and s["total_trades"] >= 10:
            recommendations["alerts"].append(
                f"{name}: win rate faible ({wr:.0%}) sur {s['total_trades']} trades"
            )
        if s["total_pnl"] < -10 and s["total_trades"] >= 10:
            recommendations["alerts"].append(
                f"{name}: P&L négatif significatif (${s['total_pnl']:.2f})"
            )

    # ── 2. Analyser par régime ──────────────────────────

    for regime in ["bull", "bear", "range", "high_vol"]:
        regime_rows = conn.execute("""
            SELECT strategy_name,
                   COUNT(*) as total_trades,
                   SUM(CASE WHEN pnl >= 0 THEN 1 ELSE 0 END) as wins,
                   SUM(pnl) as total_pnl
            FROM trades WHERE status = 'closed' AND regime = ?
            GROUP BY strategy_name
        """, (regime,)).fetchall()

        if regime_rows:
            regime_info = {}
            for r in regime_rows:
                d = dict(r)
                total = d["total_trades"]
                wins = d["wins"] or 0
                regime_info[d["strategy_name"]] = {
                    "trades": total,
                    "win_rate": wins / total if total > 0 else 0,
                    "pnl": d["total_pnl"] or 0,
                }
            recommendations["regime_notes"][regime] = regime_info

    # ── 3. Analyser les tokens ──────────────────────────

    token_rows = conn.execute("""
        SELECT symbol,
               COUNT(*) as trades,
               SUM(pnl) as total_pnl,
               AVG(pnl) as avg_pnl
        FROM trades WHERE status = 'closed'
        GROUP BY symbol
        HAVING trades >= 3
        ORDER BY avg_pnl DESC
    """).fetchall()

    top_tokens = []
    underperformers = []
    for r in token_rows:
        d = dict(r)
        if d["avg_pnl"] and d["avg_pnl"] > 0:
            top_tokens.append(d["symbol"])
        elif d["avg_pnl"] and d["avg_pnl"] < -0.5:
            underperformers.append(d["symbol"])

    if top_tokens:
        recommendations["suggestions"].append(
            f"Tokens performants: {', '.join(top_tokens[:5])}"
        )
    if underperformers:
        recommendations["suggestions"].append(
            f"Considérer retirer: {', '.join(underperformers[:3])}"
        )

    # ── 4. Tendance globale du portfolio ────────────────

    recent_snapshots = conn.execute("""
        SELECT portfolio_value, daily_pnl
        FROM portfolio_snapshots
        ORDER BY id DESC LIMIT 50
    """).fetchall()

    if len(recent_snapshots) > 5:
        values = [r["portfolio_value"] for r in recent_snapshots]
        trend = (values[0] - values[-1]) / values[-1] * 100 if values[-1] > 0 else 0
        if trend < -3:
            recommendations["alerts"].append(
                f"Portfolio en baisse: {trend:+.1f}% sur les derniers snapshots"
            )
            recommendations["suggestions"].append(
                "Considérer réduire l'exposition ou augmenter les seuils de confiance"
            )
        elif trend > 5:
            recommendations["suggestions"].append(
                "Performance positive — maintenir la stratégie actuelle"
            )

    # ── 5. Analyser les shorts si activés ───────────────

    if config.ENABLE_FUTURES:
        short_rows = conn.execute("""
            SELECT COUNT(*) as total,
                   SUM(CASE WHEN pnl >= 0 THEN 1 ELSE 0 END) as wins,
                   SUM(pnl) as total_pnl
            FROM trades WHERE status = 'closed' AND side = 'short'
        """).fetchone()

        if short_rows and short_rows["total"] > 0:
            short_wr = (short_rows["wins"] or 0) / short_rows["total"]
            if short_wr < 0.4 and short_rows["total"] >= 5:
                recommendations["alerts"].append(
                    f"Shorts sous-performent: {short_wr:.0%} WR sur {short_rows['total']} trades"
                )
                recommendations["suggestions"].append(
                    "Considérer augmenter SHORT_CONFIDENCE_THRESHOLD ou désactiver les shorts"
                )

    conn.close()

    # ── Écrire meta_config.json ─────────────────────────

    output_path = config.META_CONFIG_PATH
    with open(output_path, "w") as f:
        json.dump(recommendations, f, indent=2)

    logger.info(f"Meta-config écrite: {output_path}")
    logger.info(f"  Poids: {recommendations['strategy_weights']}")
    logger.info(f"  Alertes: {len(recommendations['alerts'])}")
    logger.info(f"  Suggestions: {len(recommendations['suggestions'])}")

    for alert in recommendations["alerts"]:
        logger.warning(f"  ALERTE: {alert}")
    for suggestion in recommendations["suggestions"]:
        logger.info(f"  SUGGESTION: {suggestion}")

    logger.info("=" * 50)
    return recommendations


if __name__ == "__main__":
    analyze_and_recommend()
