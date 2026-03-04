#!/usr/bin/env python3
"""
Backtester V5 — Refonte complète.

Changements V5:
- Timeframe 1h (primary) + 4h (HTF) au lieu de 5m/15m
- Consensus obligatoire: 2+ stratégies doivent être d'accord
- Force relative vs BTC intégrée
- Ichimoku Cloud + Support/Résistance

Usage:
    python backtest.py --days 30
    python backtest.py --start-date 2025-09-01 --end-date 2025-10-01
"""
import sys
import time
from datetime import datetime, timezone, timedelta
import pandas as pd
import numpy as np

import config
from data_engine import DataEngine
from indicators import compute_all_indicators, compute_relative_strength, get_trend_direction
from strategies import ALL_STRATEGIES
from strategies.base import SignalType
from risk_manager import RiskManager
from learning import LearningModule
from database import Database
from utils import logger


class Backtester:
    """Backteste les stratégies sur données historiques."""

    def __init__(self):
        logger.info("=" * 60)
        logger.info("  BACKTESTER V5 — Initialisation")
        logger.info("=" * 60)

        self.data_engine = DataEngine()
        self.strategies = {name: cls() for name, cls in ALL_STRATEGIES.items()}

    def _fetch_historical(self, symbol: str, days: int,
                          start_date: datetime = None, end_date: datetime = None,
                          timeframe: str = None) -> pd.DataFrame:
        """Télécharge les données historiques pour un symbole."""
        tf = timeframe or config.PRIMARY_TIMEFRAME
        if start_date:
            logger.info(f"Téléchargement {symbol} ({tf}) — {start_date.strftime('%Y-%m-%d')} → {end_date.strftime('%Y-%m-%d') if end_date else 'maintenant'}...")
        else:
            logger.info(f"Téléchargement {symbol} ({tf}) — {days} jours...")

        all_candles = []
        if start_date:
            since = int(start_date.timestamp() * 1000)
            end_ts = int(end_date.timestamp() * 1000) if end_date else int(datetime.now(timezone.utc).timestamp() * 1000)
        else:
            since = int((datetime.now(timezone.utc) - timedelta(days=days)).timestamp() * 1000)
            end_ts = None
        limit = 500

        while True:
            try:
                raw = self.data_engine.exchange.fetch_ohlcv(
                    symbol, tf, since=since, limit=limit
                )
                if not raw:
                    break
                all_candles.extend(raw)
                since = raw[-1][0] + 1
                if end_ts and since >= end_ts:
                    break
                if len(raw) < limit:
                    break
                time.sleep(0.5)
            except Exception as e:
                logger.error(f"Erreur fetch {symbol} ({tf}): {e}")
                break

        if not all_candles:
            return pd.DataFrame()

        df = pd.DataFrame(all_candles, columns=["timestamp", "open", "high", "low", "close", "volume"])
        df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms", utc=True)
        df = df.set_index("timestamp")
        for col in ["open", "high", "low", "close", "volume"]:
            df[col] = df[col].astype(float)

        df = df[~df.index.duplicated(keep="last")]
        df = df.sort_index()

        if end_date:
            df = df[df.index <= end_date]

        if len(df) > 0:
            logger.info(f"  {symbol} ({tf}): {len(df)} candles ({df.index[0]} → {df.index[-1]})")
        return df

    def run(self, days: int = 30, pairs: list[str] = None, start_date: str = None, end_date: str = None, silent: bool = False):
        """Lance le backtest V5. Si silent=True, retourne un dict de résultats sans logger."""
        pairs = pairs or config.TRADING_PAIRS[:6]  # BTC, ETH, SOL, XRP, DOGE, KAS
        lookback = config.CANDLE_LIMIT

        # Parser les dates personnalisées
        sd = None
        ed = None
        if start_date:
            sd = datetime.strptime(start_date, "%Y-%m-%d").replace(tzinfo=timezone.utc)
            if end_date:
                ed = datetime.strptime(end_date, "%Y-%m-%d").replace(tzinfo=timezone.utc)
            else:
                ed = sd + timedelta(days=days)
            period_str = f"{sd.strftime('%Y-%m-%d')} → {ed.strftime('%Y-%m-%d')}"
        else:
            period_str = f"{days} jours (depuis maintenant)"

        min_consensus = getattr(config, "MIN_CONSENSUS_STRATEGIES", 2)

        if not silent:
            logger.info(f"Backtest V5: {period_str} | Paires: {', '.join(pairs)}")
            logger.info(f"Timeframe: {config.PRIMARY_TIMEFRAME} | HTF: {config.SECONDARY_TIMEFRAME}")
            logger.info(f"Stratégies: {', '.join(self.strategies.keys())}")
            logger.info(f"Consensus minimum: {min_consensus} stratégies")
            logger.info("-" * 60)

        # 1. Télécharger données 1h + 4h pour toutes les paires
        historical: dict[str, pd.DataFrame] = {}
        htf_historical: dict[str, pd.DataFrame] = {}

        for symbol in pairs:
            df = self._fetch_historical(symbol, days, start_date=sd, end_date=ed)
            if len(df) > lookback:
                historical[symbol] = df

            htf_df = self._fetch_historical(symbol, days, start_date=sd, end_date=ed,
                                            timeframe=config.SECONDARY_TIMEFRAME)
            if len(htf_df) > 20:
                htf_historical[symbol] = htf_df

        if not historical:
            logger.error("Aucune donnée historique récupérée!")
            return

        # Vérifier que BTC est présent (nécessaire pour la force relative)
        btc_data = historical.get("BTC/USDT")
        if btc_data is None:
            logger.warning("BTC/USDT absent — force relative désactivée")

        # 2. Initialiser
        risk_manager = RiskManager(config.INITIAL_BALANCE)
        db = Database(db_path=":memory:")
        learning = LearningModule(db)

        trade_log = []
        equity_curve = []
        total_signals = 0
        total_executed = 0

        last_close_candle: dict[str, int] = {}
        open_candle: dict[str, int] = {}

        # 3. Simuler candle par candle
        all_timestamps = set()
        for df in historical.values():
            all_timestamps.update(df.index.tolist())
        all_timestamps = sorted(all_timestamps)

        if not silent:
            logger.info(f"Simulation de {len(all_timestamps)} candles (1h)...")

        for i, ts in enumerate(all_timestamps):
            if i < lookback:
                continue

            for symbol, full_df in historical.items():
                window = full_df.loc[:ts]
                if len(window) < lookback:
                    continue

                window = window.iloc[-lookback:]
                price = float(window.iloc[-1]["close"])

                # Calculer les indicateurs (inclut Ichimoku + S/R)
                try:
                    df_ind = compute_all_indicators(window)
                except Exception:
                    continue

                if df_ind is None or len(df_ind) < 30:
                    continue

                # V5: Calculer la force relative vs BTC
                if symbol != "BTC/USDT" and btc_data is not None:
                    btc_window = btc_data.loc[:ts]
                    if len(btc_window) >= config.RS_LOOKBACK_PERIODS:
                        btc_w = btc_window.iloc[-lookback:]
                        rs_series = compute_relative_strength(df_ind, btc_w)
                        df_ind["relative_strength"] = rs_series

                # HTF trend (4h)
                htf_trend = "neutral"
                htf_df = htf_historical.get(symbol)
                if htf_df is not None:
                    htf_window = htf_df.loc[:ts]
                    if len(htf_window) > 20:
                        try:
                            htf_ind = compute_all_indicators(htf_window.iloc[-60:])
                            htf_trend = get_trend_direction(htf_ind)
                        except Exception:
                            pass

                # Vérifier les stops
                if symbol in risk_manager.positions:
                    reason = risk_manager.check_stops(symbol, price)
                    if reason:
                        pos = risk_manager.positions[symbol]
                        result = risk_manager.close_position(symbol, price, reason)
                        if result:
                            trade_log.append({
                                "timestamp": ts, "symbol": symbol,
                                "action": f"CLOSE_{pos.side.upper()}",
                                "price": price, "pnl": result["pnl"],
                                "pnl_pct": result["pnl_pct"],
                                "reason": reason,
                            })
                            total_executed += 1
                            last_close_candle[symbol] = i
                            open_candle.pop(symbol, None)
                        continue

                # ═══════════════════════════════════════
                # V5: FILTRE DE RÉGIME — Rule #1: ne pas trader contre le trend
                # ═══════════════════════════════════════
                # Si le 4h est clairement bearish, on BLOQUE les achats
                # Si le 4h est clairement bullish, on BLOQUE les ventes (on laisse courir)
                block_buys = (htf_trend == "bearish")
                block_sells = False  # On ne bloque jamais les ventes (protection capital)

                # ═══════════════════════════════════════
                # V5: ANALYSE MULTI-STRATÉGIE + CONSENSUS
                # ═══════════════════════════════════════
                buy_strategies = []  # (strategy_name, confidence)
                sell_strategies = []

                for name, strategy in self.strategies.items():
                    try:
                        sig = strategy.analyze(df_ind, symbol)
                        total_signals += 1

                        if sig.type == SignalType.HOLD:
                            continue

                        conf = sig.confidence

                        # MTF confirmation (4h)
                        if sig.type == SignalType.BUY and htf_trend == "bullish":
                            conf *= config.MTF_CONFIRMATION_BOOST
                        elif sig.type == SignalType.BUY and htf_trend == "bearish":
                            conf *= config.MTF_CONTRADICTION_PENALTY
                        elif sig.type == SignalType.SELL and htf_trend == "bearish":
                            conf *= config.MTF_CONFIRMATION_BOOST
                        elif sig.type == SignalType.SELL and htf_trend == "bullish":
                            conf *= config.MTF_CONTRADICTION_PENALTY

                        # VWAP filter
                        vwap = df_ind.iloc[-1].get("vwap")
                        close_price = df_ind.iloc[-1].get("close")
                        if vwap and close_price and not pd.isna(vwap) and vwap > 0:
                            if sig.type == SignalType.BUY and close_price > vwap:
                                conf *= 1.08
                            elif sig.type == SignalType.BUY and close_price < vwap:
                                conf *= 0.90
                            elif sig.type == SignalType.SELL and close_price < vwap:
                                conf *= 1.08
                            elif sig.type == SignalType.SELL and close_price > vwap:
                                conf *= 0.90

                        conf = max(0.0, min(1.0, conf))

                        if conf >= config.MIN_CONFIDENCE:
                            if sig.type == SignalType.BUY:
                                buy_strategies.append((name, conf))
                            elif sig.type in (SignalType.SELL, SignalType.SHORT):
                                sell_strategies.append((name, conf))

                    except Exception:
                        continue

                # ═══════════════════════════════════════
                # V5: CONSENSUS CHECK
                # Au moins N stratégies doivent être d'accord
                # ═══════════════════════════════════════
                buy_consensus = len(buy_strategies) >= min_consensus
                sell_consensus = len(sell_strategies) >= min_consensus

                # Score = moyenne pondérée des stratégies en consensus
                if buy_consensus:
                    buy_score = sum(c for _, c in buy_strategies) / len(buy_strategies)
                    buy_score += 0.05 * (len(buy_strategies) - min_consensus)  # Bonus si >min
                    buy_score = min(1.0, buy_score)
                else:
                    buy_score = 0.0

                if sell_consensus:
                    sell_score = sum(c for _, c in sell_strategies) / len(sell_strategies)
                    sell_score += 0.05 * (len(sell_strategies) - min_consensus)
                    sell_score = min(1.0, sell_score)
                else:
                    sell_score = 0.0

                # Anti-churning: cooldown
                in_cooldown = (symbol in last_close_candle and
                               i - last_close_candle[symbol] < config.COOLDOWN_CANDLES)

                # Exécuter
                if buy_score > sell_score and buy_consensus and not block_buys:
                    if not in_cooldown:
                        can, _ = risk_manager.can_open_position(symbol)
                        if can:
                            qty = risk_manager.calculate_position_size(symbol, price)
                            if qty > 0:
                                strat_names = "+".join(n for n, _ in buy_strategies)
                                risk_manager.open_position(
                                    symbol, price, qty, strat_names,
                                    f"BT-{i}-{symbol}", side="long"
                                )
                                open_candle[symbol] = i
                                trade_log.append({
                                    "timestamp": ts, "symbol": symbol,
                                    "action": "BUY", "price": price,
                                    "confidence": buy_score,
                                    "strategies": strat_names,
                                })
                                total_executed += 1

                elif sell_score > buy_score and sell_consensus:
                    if symbol in risk_manager.positions:
                        candles_held = i - open_candle.get(symbol, 0)
                        if candles_held >= config.MIN_HOLDING_CANDLES:
                            result = risk_manager.close_position(symbol, price, "Consensus SELL")
                            if result:
                                strat_names = "+".join(n for n, _ in sell_strategies)
                                trade_log.append({
                                    "timestamp": ts, "symbol": symbol,
                                    "action": "SELL", "price": price,
                                    "pnl": result["pnl"], "pnl_pct": result["pnl_pct"],
                                    "strategies": strat_names,
                                })
                                total_executed += 1
                                last_close_candle[symbol] = i
                                open_candle.pop(symbol, None)

            # Snapshot equity
            equity_curve.append({
                "timestamp": ts,
                "portfolio_value": risk_manager.portfolio_value,
            })

            # Progress
            if not silent:
                progress = (i - lookback) / max(1, len(all_timestamps) - lookback) * 100
                if i % max(1, (len(all_timestamps) // 10)) == 0:
                    logger.info(f"  Progress: {progress:.0f}% — Portfolio: ${risk_manager.portfolio_value:.2f}")

        # 4. Fermer les positions restantes
        for symbol in list(risk_manager.positions.keys()):
            if symbol in historical:
                last_price = float(historical[symbol].iloc[-1]["close"])
                result = risk_manager.close_position(symbol, last_price, "Fin de backtest")
                if result:
                    trade_log.append({
                        "timestamp": all_timestamps[-1], "symbol": symbol,
                        "action": "CLOSE_EOB", "price": last_price,
                        "pnl": result["pnl"], "pnl_pct": result["pnl_pct"],
                    })

        # 5. Rapport
        if silent:
            # Return results dict for Optuna
            stats = risk_manager.get_stats()
            risk = risk_manager.get_risk_metrics()
            return {
                "total_pnl": stats["total_pnl"],
                "total_pnl_pct": stats["total_pnl_pct"],
                "portfolio_value": stats["portfolio_value"],
                "total_trades": stats["total_trades"],
                "win_rate": stats["win_rate"],
                "sharpe_ratio": risk["sharpe_ratio"],
                "sortino_ratio": risk["sortino_ratio"],
                "max_drawdown": risk["max_drawdown"],
                "profit_factor": risk["profit_factor"],
                "avg_win_pct": risk["avg_win_pct"],
                "avg_loss_pct": risk["avg_loss_pct"],
            }

        self._print_report(risk_manager, trade_log, equity_curve, period_str, pairs)

    def _print_report(self, risk_manager: RiskManager, trade_log: list,
                      equity_curve: list, period: str, pairs: list[str]):
        """Affiche le rapport de backtest."""
        stats = risk_manager.get_stats()
        risk = risk_manager.get_risk_metrics()

        logger.info("")
        logger.info("=" * 60)
        logger.info("  RAPPORT DE BACKTEST V5")
        logger.info("=" * 60)
        logger.info(f"  Période       : {period}")
        logger.info(f"  Paires        : {', '.join(pairs)}")
        logger.info(f"  Timeframes    : {config.PRIMARY_TIMEFRAME} + {config.SECONDARY_TIMEFRAME}")
        logger.info(f"  Consensus     : {getattr(config, 'MIN_CONSENSUS_STRATEGIES', 2)} stratégies min")
        logger.info("-" * 60)
        logger.info(f"  Balance init  : ${stats['initial_balance']:.2f}")
        logger.info(f"  Portfolio fin : ${stats['portfolio_value']:.2f}")
        logger.info(f"  P&L total     : ${stats['total_pnl']:+.2f} ({stats['total_pnl_pct']:+.1%})")
        logger.info("-" * 60)
        logger.info(f"  Trades        : {stats['total_trades']}")
        logger.info(f"  Win rate      : {stats['win_rate']:.1%}")
        logger.info(f"  Profit factor : {risk['profit_factor']:.2f}")
        logger.info(f"  Avg win       : {risk['avg_win_pct']:+.2f}%")
        logger.info(f"  Avg loss      : {risk['avg_loss_pct']:+.2f}%")
        logger.info("-" * 60)
        logger.info(f"  Sharpe ratio  : {risk['sharpe_ratio']:.2f}")
        logger.info(f"  Sortino ratio : {risk['sortino_ratio']:.2f}")
        logger.info(f"  Max drawdown  : {risk['max_drawdown']:.2%}")
        logger.info("=" * 60)

        # Résumé par paire
        pair_pnl: dict[str, float] = {}
        pair_trades: dict[str, int] = {}
        for t in trade_log:
            s = t.get("symbol", "")
            if "pnl" in t:
                pair_pnl[s] = pair_pnl.get(s, 0) + t["pnl"]
                pair_trades[s] = pair_trades.get(s, 0) + 1

        if pair_pnl:
            logger.info("  Performance par paire:")
            for s in sorted(pair_pnl.keys(), key=lambda x: pair_pnl[x], reverse=True):
                logger.info(f"    {s:12s}: ${pair_pnl[s]:+.2f} ({pair_trades.get(s, 0)} trades)")
            logger.info("=" * 60)

        # Verdict
        if risk["sharpe_ratio"] > 1.5 and stats["win_rate"] > 0.45:
            logger.info("  VERDICT: 🔥 Excellente stratégie — Sharpe > 1.5")
        elif risk["sharpe_ratio"] > 1.0 and stats["win_rate"] > 0.40:
            logger.info("  VERDICT: ✅ Stratégie prometteuse — Sharpe > 1")
        elif risk["sharpe_ratio"] > 0.5:
            logger.info("  VERDICT: ⚠️  Stratégie acceptable — à optimiser")
        else:
            logger.info("  VERDICT: ❌ Stratégie à revoir — Sharpe trop faible")


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Backtester V5")
    parser.add_argument("--days", type=int, default=30, help="Nombre de jours")
    parser.add_argument("--pairs", nargs="+", help="Paires à tester")
    parser.add_argument("--start-date", type=str, help="Date de début (YYYY-MM-DD)")
    parser.add_argument("--end-date", type=str, help="Date de fin (YYYY-MM-DD)")
    args = parser.parse_args()

    bt = Backtester()
    bt.run(days=args.days, pairs=args.pairs, start_date=args.start_date, end_date=args.end_date)
