"""
Learning Module V2 — Apprentissage adaptatif, régime-aware, Kelly Criterion.
Ajuste les poids des stratégies selon leur performance par régime de marché.
Intègre le sentiment pour moduler la confiance globale.
"""
import math
import json
from typing import Optional
import config
from database import Database
from utils import logger


class LearningModule:
    """Module d'apprentissage adaptatif V2 — régime-aware + Kelly."""

    def __init__(self, database: Database):
        self.db = database
        self.strategy_weights: dict[str, float] = dict(config.STRATEGY_WEIGHTS)
        self._meta_config: dict = {}
        self._load_meta_config()
        logger.info("LearningModule V2 initialisé")

    def _load_meta_config(self):
        """Charge les recommandations de Claude (meta_config.json)."""
        if not config.META_STRATEGIST_ENABLED:
            return
        try:
            with open(config.META_CONFIG_PATH, "r") as f:
                self._meta_config = json.load(f)
            logger.info(f"Meta-config chargée: {list(self._meta_config.keys())}")
        except FileNotFoundError:
            logger.debug("Pas de meta_config.json — utilisation des poids par défaut")
        except (json.JSONDecodeError, Exception) as e:
            logger.warning(f"Erreur lecture meta_config.json: {e}")

    def reload_meta_config(self):
        """Recharge la meta-config (appelé périodiquement par main.py)."""
        self._load_meta_config()

    # ── Poids par régime ────────────────────────────────

    def update_weights(self, current_regime: str = "") -> dict[str, float]:
        """
        Met à jour les poids — globaux + ajustement par régime.
        """
        # 1. Poids globaux basés sur la performance historique
        stats = self.db.get_strategy_stats()
        if not stats:
            return self.strategy_weights

        scores: dict[str, float] = {}
        for name, s in stats.items():
            total = s.get("total_trades", 0)
            if total < config.MIN_TRADES_FOR_LEARNING:
                scores[name] = 1.0
                continue

            win_rate = s.get("win_rate", 0.5)
            profit_factor = s.get("profit_factor", 1.0)
            score = win_rate * min(profit_factor, 3.0)
            scores[name] = max(0.1, score)

        if not scores:
            return self.strategy_weights

        # Normaliser
        total_score = sum(scores.values())
        n_strategies = len(scores)
        if total_score > 0:
            for name in scores:
                scores[name] = (scores[name] / total_score) * n_strategies

        # Appliquer le lissage
        for name, new_score in scores.items():
            if name in self.strategy_weights:
                old_weight = self.strategy_weights[name]
                self.strategy_weights[name] = (
                    config.WEIGHT_DECAY * old_weight +
                    (1 - config.WEIGHT_DECAY) * new_score
                )
            else:
                self.strategy_weights[name] = new_score

        # 2. Ajustement par régime (boost/penalize selon les conditions de marché)
        if current_regime and current_regime in config.REGIME_STRATEGY_BOOST:
            regime_boosts = config.REGIME_STRATEGY_BOOST[current_regime]
            for name in self.strategy_weights:
                boost = regime_boosts.get(name, 1.0)
                self.strategy_weights[name] *= boost

        # 3. Intégrer les ajustements du régime depuis les stats par régime
        if current_regime:
            regime_stats = self.db.get_strategy_stats_by_regime(current_regime)
            for name, rs in regime_stats.items():
                if rs.get("total_trades", 0) >= config.MIN_TRADES_FOR_LEARNING:
                    regime_wr = rs.get("win_rate", 0.5)
                    # Si la stratégie performe bien dans ce régime, booster
                    if regime_wr > 0.55:
                        self.strategy_weights[name] *= 1.1
                    elif regime_wr < 0.35:
                        self.strategy_weights[name] *= 0.8

        # 4. Appliquer les recommandations du meta-stratège Claude
        if self._meta_config:
            meta_weights = self._meta_config.get("strategy_weights", {})
            for name, meta_w in meta_weights.items():
                if name in self.strategy_weights:
                    # Blend : 70% learning + 30% Claude
                    self.strategy_weights[name] = (
                        0.7 * self.strategy_weights[name] + 0.3 * meta_w
                    )

        # Logger
        for name, weight in self.strategy_weights.items():
            logger.debug(f"Poids {name}: {weight:.3f}")

        # Enregistrer en DB
        for name, weight in self.strategy_weights.items():
            s = stats.get(name, {})
            self.db.record_strategy_performance(
                strategy_name=name,
                total_trades=s.get("total_trades", 0),
                winning_trades=s.get("winning_trades", 0),
                total_pnl=s.get("total_pnl", 0),
                avg_pnl=s.get("avg_pnl", 0),
                win_rate=s.get("win_rate", 0),
                current_weight=weight,
            )

        return self.strategy_weights

    # ── Confiance pondérée ──────────────────────────────

    def get_weighted_confidence(self, strategy_name: str, raw_confidence: float,
                                regime: str = "", sentiment_bias: float = 1.0) -> float:
        """
        Ajuste la confiance par :
        1. Poids de la stratégie (learning)
        2. Boost du régime (config)
        3. Biais sentiment (contrarian)
        """
        weight = self.strategy_weights.get(strategy_name, 1.0)
        adjusted = raw_confidence * weight

        # Boost régime
        if regime and regime in config.REGIME_STRATEGY_BOOST:
            boost = config.REGIME_STRATEGY_BOOST[regime].get(strategy_name, 1.0)
            adjusted *= boost

        # Sentiment bias (appliqué globalement sur buy/sell en amont)
        adjusted *= sentiment_bias

        # Clamp entre 0 et 1
        return max(0.0, min(1.0, adjusted))

    # ── Kelly Criterion ─────────────────────────────────

    def calculate_kelly_fraction(self, strategy_name: str, regime: str = "") -> float:
        """
        Kelly Criterion — calcule la fraction optimale de capital à risquer.
        f* = (bp - q) / b
        Utilise les stats par régime si disponibles.
        """
        if not config.KELLY_ENABLED:
            return 1.0

        # Essayer d'abord les stats par régime
        stats = None
        if regime:
            regime_stats = self.db.get_strategy_stats_by_regime(regime)
            s = regime_stats.get(strategy_name)
            if s and s.get("total_trades", 0) >= config.MIN_TRADES_FOR_LEARNING:
                stats = s

        # Sinon, stats globales
        if stats is None:
            all_stats = self.db.get_strategy_stats()
            stats = all_stats.get(strategy_name)

        if not stats or stats.get("total_trades", 0) < config.MIN_TRADES_FOR_LEARNING:
            return 1.0

        win_rate = stats.get("win_rate", 0.5)
        avg_win = abs(stats.get("avg_win", 0) or 0)
        avg_loss = abs(stats.get("avg_loss", 0) or 1)

        if avg_loss == 0:
            return 1.0

        b = avg_win / avg_loss
        p = win_rate
        q = 1 - p

        kelly = (b * p - q) / b if b > 0 else 0

        # Demi-Kelly (conservateur)
        half_kelly = kelly * config.KELLY_FRACTION

        # Borner entre 0.25 et 2.0
        result = max(0.25, min(2.0, half_kelly + 0.5))

        logger.debug(
            f"Kelly {strategy_name} (regime={regime}): "
            f"WR={win_rate:.2f} b={b:.2f} → f*={kelly:.3f} → half={result:.3f}"
        )
        return result

    # ── Token scoring ───────────────────────────────────

    def get_token_score(self, symbol: str, ticker: dict, df=None) -> float:
        """Score un token pour le token discovery (0 à 1)."""
        score = 0.0

        volume = float(ticker.get("quoteVolume", 0) or 0)
        if volume > 10_000_000:
            score += 0.3
        elif volume > 5_000_000:
            score += 0.2
        elif volume > 1_000_000:
            score += 0.1

        change_24h = abs(float(ticker.get("percentage", 0) or 0))
        if 2 < change_24h < 10:
            score += 0.3
        elif 1 < change_24h <= 2:
            score += 0.15
        elif change_24h >= 10:
            score += 0.1

        bid = float(ticker.get("bid", 0) or 0)
        ask = float(ticker.get("ask", 0) or 0)
        if bid > 0 and ask > 0:
            spread = (ask - bid) / bid
            if spread < 0.001:
                score += 0.2
            elif spread < 0.005:
                score += 0.1

        if df is not None and len(df) > 0:
            last = df.iloc[-1]
            adx = last.get("adx", 0)
            if not math.isnan(adx) and adx > 25:
                score += 0.2

        return min(1.0, score)

    # ── Stats summary (pour le meta-stratège) ───────────

    def get_learning_summary(self) -> dict:
        """Résumé complet pour le meta-stratège Claude."""
        stats = self.db.get_strategy_stats()
        regime_data = {}
        for regime in ["bull", "bear", "range", "high_vol"]:
            regime_data[regime] = self.db.get_strategy_stats_by_regime(regime)

        return {
            "strategy_weights": dict(self.strategy_weights),
            "global_stats": stats,
            "regime_stats": regime_data,
            "meta_config_applied": bool(self._meta_config),
            "kelly_enabled": config.KELLY_ENABLED,
        }
