#!/usr/bin/env python3
"""
Backtester V3 — Framework de backtest pour valider les stratégies.

Télécharge les données historiques via ccxt, rejoue chaque candle
à travers le pipeline complet (indicateurs, stratégies, risk manager)
et produit un rapport de performance.

Usage:
    python main.py --backtest --backtest-days 30
    python backtest.py  # standalone
"""
import sys
import time
from datetime import datetime, timezone, timedelta
import pandas as pd
import numpy as np

import config
from data_engine import DataEngine
from indicators import compute_all_indicators, compute_vwap, get_trend_direction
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
        logger.info("  BACKTESTER V3 — Initialisation")
        logger.info("=" * 60)

        self.data_engine = DataEngine()
        self.strategies = {name: cls() for name, cls in ALL_STRATEGIES.items()}

    def _fetch_historical(self, symbol: str, days: int) -> pd.DataFrame:
        """Télécharge les données historiques pour un symbole."""
        logger.info(f"Téléchargement {symbol} — {days} jours...")

        all_candles = []
        since = int((datetime.now(timezone.utc) - timedelta(days=days)).timestamp() * 1000)
        limit = 500  # Max par requête MEXC

        while True:
            try:
                raw = self.data_engine.exchange.fetch_ohlcv(
                    symbol, config.PRIMARY_TIMEFRAME,
                    since=since, limit=limit
                )
                if not raw:
                    break
                all_candles.extend(raw)
                since = raw[-1][0] + 1
                if len(raw) < limit:
                    break
                time.sleep(0.5)  # Rate limiting
            except Exception as e:
                logger.error(f"Erreur fetch historique {symbol}: {e}")
                break

        if not all_candles:
            return pd.DataFrame()

        df = pd.DataFrame(all_candles, columns=["timestamp", "open", "high", "low", "close", "volume"])
        df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms", utc=True)
        df = df.set_index("timestamp")
        for col in ["open", "high", "low", "close", "volume"]:
            df[col] = df[col].astype(float)

        # Dédupliquer
        df = df[~df.index.duplicated(keep="last")]
        df = df.sort_index()

        logger.info(f"  {symbol}: {len(df)} candles ({df.index[0]} → {df.index[-1]})")
        return df

    def _fetch_htf_historical(self, symbol: str, days: int) -> pd.DataFrame:
        """Télécharge les données HTF pour confirmation multi-timeframe."""
        all_candles = []
        since = int((datetime.now(timezone.utc) - timedelta(days=days)).timestamp() * 1000)
        limit = 500

        while True:
            try:
                raw = self.data_engine.exchange.fetch_ohlcv(
                    symbol, config.SECONDARY_TIMEFRAME,
                    since=since, limit=limit
                )
                if not raw:
                    break
                all_candles.extend(raw)
                since = raw[-1][0] + 1
                if len(raw) < limit:
                    break
                time.sleep(0.5)
            except Exception as e:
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
        return df

    def run(self, days: int = 30, pairs: list[str] = None):
        """
        Lance le backtest complet.

        Args:
            days: Nombre de jours historiques
            pairs: Paires à tester (défaut: config.TRADING_PAIRS)
        """
        pairs = pairs or config.TRADING_PAIRS[:5]  # Limiter pour la vitesse
        lookback = config.CANDLE_LIMIT  # Fenêtre minimum pour les indicateurs

        logger.info(f"Backtest: {days} jours | Paires: {', '.join(pairs)}")
        logger.info(f"Timeframe: {config.PRIMARY_TIMEFRAME} | HTF: {config.SECONDARY_TIMEFRAME}")
        logger.info(f"Stratégies: {', '.join(self.strategies.keys())}")
        logger.info("-" * 60)

        # 1. Télécharger toutes les données
        historical: dict[str, pd.DataFrame] = {}
        htf_historical: dict[str, pd.DataFrame] = {}

        for symbol in pairs:
            df = self._fetch_historical(symbol, days)
            if len(df) > lookback:
                historical[symbol] = df
            htf_df = self._fetch_htf_historical(symbol, days)
            if len(htf_df) > 20:
                htf_historical[symbol] = htf_df

        if not historical:
            logger.error("Aucune donnée historique récupérée!")
            return

        # 2. Initialiser le risk manager pour le backtest
        risk_manager = RiskManager(config.INITIAL_BALANCE)
        db = Database(db_path=":memory:")
        learning = LearningModule(db)

        trade_log = []
        equity_curve = []
        total_signals = 0
        total_executed = 0

        # 3. Simuler candle par candle
        # On utilise la plus petite série comme référence de temps
        all_timestamps = set()
        for df in historical.values():
            all_timestamps.update(df.index.tolist())
        all_timestamps = sorted(all_timestamps)

        logger.info(f"Simulation de {len(all_timestamps)} candles...")

        for i, ts in enumerate(all_timestamps):
            if i < lookback:
                continue

            # Pour chaque paire, créer la fenêtre glissante
            for symbol, full_df in historical.items():
                # Fenêtre: tout jusqu'à ts
                window = full_df.loc[:ts]
                if len(window) < lookback:
                    continue

                window = window.iloc[-lookback:]
                price = float(window.iloc[-1]["close"])

                # Calculer les indicateurs
                try:
                    df_ind = compute_all_indicators(window)
                    df_ind = compute_vwap(df_ind)
                except Exception:
                    continue

                if df_ind is None or len(df_ind) < 30:
                    continue

                # HTF trend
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

                # Vérifier les stops d'abord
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
                        continue

                # Analyser avec toutes les stratégies
                buy_signals = []
                sell_signals = []

                for name, strategy in self.strategies.items():
                    try:
                        sig = strategy.analyze(df_ind, symbol)
                        total_signals += 1

                        if sig.type != SignalType.HOLD:
                            conf = sig.confidence

                            # MTF confirmation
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
                            close = df_ind.iloc[-1].get("close")
                            if vwap and close and vwap > 0:
                                if sig.type == SignalType.BUY and close > vwap:
                                    conf *= 1.10
                                elif sig.type == SignalType.BUY and close < vwap:
                                    conf *= 0.85
                                elif sig.type == SignalType.SELL and close < vwap:
                                    conf *= 1.10
                                elif sig.type == SignalType.SELL and close > vwap:
                                    conf *= 0.85

                            conf = max(0.0, min(1.0, conf))

                            if sig.type == SignalType.BUY:
                                buy_signals.append(conf)
                            elif sig.type in (SignalType.SELL, SignalType.SHORT):
                                sell_signals.append(conf)

                    except Exception:
                        continue

                # Agrégation hybride : max + bonus consensus
                buy_score = (max(buy_signals) + 0.10 * (len(buy_signals) - 1)) if buy_signals else 0.0
                sell_score = (max(sell_signals) + 0.10 * (len(sell_signals) - 1)) if sell_signals else 0.0
                buy_score = min(1.0, buy_score)
                sell_score = min(1.0, sell_score)

                # Exécuter
                if buy_score > sell_score and buy_score >= config.MIN_CONFIDENCE:
                    can, _ = risk_manager.can_open_position(symbol)
                    if can:
                        qty = risk_manager.calculate_position_size(symbol, price)
                        if qty > 0:
                            risk_manager.open_position(
                                symbol, price, qty, "backtest",
                                f"BT-{i}-{symbol}", side="long"
                            )
                            trade_log.append({
                                "timestamp": ts, "symbol": symbol,
                                "action": "BUY", "price": price,
                                "confidence": buy_score,
                            })
                            total_executed += 1

                elif sell_score > buy_score and sell_score >= config.MIN_CONFIDENCE:
                    if symbol in risk_manager.positions:
                        pos = risk_manager.positions[symbol]
                        result = risk_manager.close_position(symbol, price, "Signal SELL")
                        if result:
                            trade_log.append({
                                "timestamp": ts, "symbol": symbol,
                                "action": "SELL", "price": price,
                                "pnl": result["pnl"], "pnl_pct": result["pnl_pct"],
                            })
                            total_executed += 1

            # Snapshot equity
            equity_curve.append({
                "timestamp": ts,
                "portfolio_value": risk_manager.portfolio_value,
            })

            # Progress log tous les 10%
            progress = (i - lookback) / (len(all_timestamps) - lookback) * 100
            if i % max(1, (len(all_timestamps) // 10)) == 0:
                logger.info(f"  Progress: {progress:.0f}% — Portfolio: ${risk_manager.portfolio_value:.2f}")

        # 4. Fermer les positions restantes au dernier prix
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
        self._print_report(risk_manager, trade_log, equity_curve, days, pairs)

    def _print_report(self, risk_manager: RiskManager, trade_log: list,
                      equity_curve: list, days: int, pairs: list[str]):
        """Affiche le rapport de backtest."""
        stats = risk_manager.get_stats()
        risk = risk_manager.get_risk_metrics()

        logger.info("")
        logger.info("=" * 60)
        logger.info("  RAPPORT DE BACKTEST")
        logger.info("=" * 60)
        logger.info(f"  Période       : {days} jours")
        logger.info(f"  Paires        : {', '.join(pairs)}")
        logger.info(f"  Timeframes    : {config.PRIMARY_TIMEFRAME} + {config.SECONDARY_TIMEFRAME}")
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
        if risk["sharpe_ratio"] > 1.0 and stats["win_rate"] > 0.45:
            logger.info("  VERDICT: Stratégie prometteuse — Sharpe > 1 et WR > 45%")
        elif risk["sharpe_ratio"] > 0.5:
            logger.info("  VERDICT: Stratégie acceptable — à optimiser")
        else:
            logger.info("  VERDICT: Stratégie à revoir — Sharpe trop faible")


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Backtester V3")
    parser.add_argument("--days", type=int, default=30, help="Nombre de jours")
    parser.add_argument("--pairs", nargs="+", help="Paires à tester")
    args = parser.parse_args()

    bt = Backtester()
    bt.run(days=args.days, pairs=args.pairs)
