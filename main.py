#!/usr/bin/env python3
"""
╔══════════════════════════════════════════════════════════════╗
║   CRYPTO TRADING BOT V6                                      ║
║   Quantitative + Funding Rate Arbitrage                      ║
║                                                              ║
║   V6: Funding Rate Arb (market-neutral), Data Cache,         ║
║       Optuna hyperopt, Multi-TF, VWAP, BTC correlation       ║
║                                                              ║
║   Usage:                                                     ║
║     python main.py                     # Lance le bot        ║
║     python main.py --dry-run           # Un seul cycle       ║
║     python main.py --status            # Affiche le statut   ║
║     python main.py --backtest          # Lance un backtest   ║
║     python main.py --optimize          # Optuna hyperopt     ║
╚══════════════════════════════════════════════════════════════╝
"""
import sys
import time
import signal
import argparse
from datetime import datetime, timezone

import config
from data_engine import DataEngine
from indicators import compute_all_indicators, compute_vwap, get_trend_direction
from strategies import ALL_STRATEGIES, Signal
from strategies.base import SignalType
from risk_manager import RiskManager
from execution import ExecutionEngine
from learning import LearningModule
from database import Database
from dashboard import Dashboard
from regime_detector import RegimeDetector
from sentiment import SentimentEngine
from token_scanner import TokenScanner
from btc_correlation import BTCCorrelation
from funding_arbitrage import FundingRateArbitrage
from data_cache import DataCache
from utils import logger


class TradingBot:
    """Orchestrateur principal du bot de trading V6."""

    def __init__(self):
        logger.info("=" * 60)
        logger.info("  CRYPTO TRADING BOT V6 — Initialisation")
        logger.info("  Quantitative + Funding Rate Arbitrage")
        logger.info("=" * 60)

        # Core
        self.db = Database()
        self.data_engine = DataEngine()
        self.data_cache = DataCache()
        self.risk_manager = RiskManager(config.INITIAL_BALANCE)
        self.execution = ExecutionEngine(
            self.risk_manager, self.db,
            exchange=self.data_engine.exchange,
            paper_trading=config.PAPER_TRADING,
        )
        self.learning = LearningModule(self.db)
        self.dashboard = Dashboard(self.db)

        # V2 modules
        self.regime_detector = RegimeDetector(self.db)
        self.sentiment = SentimentEngine() if config.SENTIMENT_ENABLED else None
        self.token_scanner = TokenScanner(
            self.data_engine.exchange, self.db
        ) if config.TOKEN_DISCOVERY_ENABLED else None

        # V3 modules
        self.btc_correlation = BTCCorrelation(self.data_engine)

        # V6: Funding Rate Arbitrage
        self.funding_arb = FundingRateArbitrage(
            exchange_spot=self.data_engine.exchange,
            paper_trading=config.PAPER_TRADING,
        ) if config.FUNDING_ARB_ENABLED else None

        # V6: Load Optuna best params if available
        self._load_optimized_params()

        # Stratégies
        self.strategies = {name: cls() for name, cls in ALL_STRATEGIES.items()}

        # État
        self._running = True
        self._cycle_count = 0
        self._last_daily_reset = datetime.now(timezone.utc).date()
        self._last_discovery = None
        self._last_meta_reload = None
        self._current_regime: dict[str, str] = {}  # symbol → regime
        self._current_sentiment: dict = {}
        self._htf_dataframes: dict = {}  # V3: higher timeframe data

        # Gestion propre de l'arrêt
        signal.signal(signal.SIGINT, self._handle_shutdown)
        signal.signal(signal.SIGTERM, self._handle_shutdown)

        mode = "PAPER TRADING" if config.PAPER_TRADING else "LIVE TRADING"
        futures = "ON" if config.ENABLE_FUTURES else "OFF"
        arb = "ON" if self.funding_arb else "OFF"
        logger.info(f"Mode: {mode} | Futures: {futures} | Funding Arb: {arb}")
        logger.info(f"Balance initiale: ${config.INITIAL_BALANCE:.2f}")
        logger.info(f"Paires: {', '.join(config.TRADING_PAIRS)}")
        logger.info(f"Stratégies: {', '.join(self.strategies.keys())}")
        logger.info(f"Intervalle: {config.TRADING_INTERVAL_SECONDS}s")
        logger.info(f"Sentiment: {'SIZING-ONLY' if self.sentiment else 'OFF'}")
        logger.info(f"Token Discovery: {'ON' if self.token_scanner else 'OFF'}")
        logger.info(f"Kelly Criterion: {'ON' if config.KELLY_ENABLED else 'OFF'}")
        logger.info(f"Multi-timeframe: {config.PRIMARY_TIMEFRAME} + {config.SECONDARY_TIMEFRAME}")
        logger.info(f"VWAP filter: ON | BTC correlation: ON")
        logger.info(f"Data Cache: {'ON' if config.DATA_CACHE_ENABLED else 'OFF'}")
        logger.info("=" * 60)

    def _load_optimized_params(self):
        """V6: Load Optuna-optimized parameters if available."""
        if config.OPTUNA_ENABLED:
            try:
                from optimizer import load_and_apply_best_params
                params = load_and_apply_best_params(config.OPTUNA_BEST_PARAMS_PATH)
                if params:
                    logger.info(f"✅ Params Optuna chargés (score: {params.get('_score', 'N/A'):.3f})")
                else:
                    logger.info("Pas de params Optuna trouvés — utilisation des défauts")
            except Exception as e:
                logger.debug(f"Optuna params non disponibles: {e}")

    def _handle_shutdown(self, signum, frame):
        logger.info("\nArrêt du bot demandé...")
        self._running = False

    def _check_daily_reset(self):
        today = datetime.now(timezone.utc).date()
        if today > self._last_daily_reset:
            self.risk_manager.reset_daily()
            self._last_daily_reset = today
            logger.info(f"Nouveau jour : {today}")

    # ── V2: Token Discovery ─────────────────────────────

    def _maybe_run_discovery(self):
        """Lance le token scanner toutes les DISCOVERY_INTERVAL_HOURS."""
        if not self.token_scanner:
            return

        now = datetime.now(timezone.utc)
        if self._last_discovery is not None:
            hours_elapsed = (now - self._last_discovery).total_seconds() / 3600
            if hours_elapsed < config.DISCOVERY_INTERVAL_HOURS:
                return

        logger.info("── Token Discovery ──")
        try:
            new_pairs = self.token_scanner.update_trading_pairs(config.TRADING_PAIRS)
            if new_pairs != config.TRADING_PAIRS:
                added = set(new_pairs) - set(config.TRADING_PAIRS)
                removed = set(config.TRADING_PAIRS) - set(new_pairs)
                if added:
                    logger.info(f"Tokens ajoutés: {', '.join(added)}")
                if removed:
                    logger.info(f"Tokens retirés: {', '.join(removed)}")
                config.TRADING_PAIRS = new_pairs
            self._last_discovery = now
        except Exception as e:
            logger.error(f"Erreur token discovery: {e}")

    # ── V3: Sentiment — sizing only ──────────────────────

    def _update_sentiment(self):
        """Met à jour le sentiment Fear & Greed (sizing uniquement, pas d'influence sur les signaux)."""
        if not self.sentiment:
            return

        try:
            sentiment = self.sentiment.fetch_fear_and_greed()
            if sentiment:
                self._current_sentiment = sentiment
                bias = self.sentiment.get_sentiment_bias(sentiment["fear_greed_index"])
                # V3: F&G n'influence que le sizing, pas les signaux buy/sell
                self._current_sentiment["size_multiplier"] = bias["size_multiplier"]
                self._current_sentiment["bias"] = bias["bias"]
                logger.info(
                    f"Sentiment F&G: {sentiment['fear_greed_index']} ({sentiment['label']}) "
                    f"→ size_mult={bias['size_multiplier']:.2f} (signal influence disabled)"
                )
        except Exception as e:
            logger.error(f"Erreur sentiment: {e}")

    # ── V2: Regime Detection ────────────────────────────

    def _detect_regimes(self, dataframes: dict):
        """Détecte le régime de marché pour chaque paire."""
        for symbol, df in dataframes.items():
            if df is not None and len(df) > 30:
                try:
                    regime_info = self.regime_detector.detect(df, symbol)
                    self._current_regime[symbol] = regime_info["regime"]
                except Exception as e:
                    logger.error(f"Erreur détection régime {symbol}: {e}")

    # ── V2: Meta-config reload ──────────────────────────

    def _maybe_reload_meta_config(self):
        """Recharge meta_config.json toutes les 4h."""
        now = datetime.now(timezone.utc)
        if self._last_meta_reload is not None:
            hours_elapsed = (now - self._last_meta_reload).total_seconds() / 3600
            if hours_elapsed < 4:
                return

        self.learning.reload_meta_config()
        self._last_meta_reload = now

    # ── V3: Fetch higher timeframe data ──────────────────

    def _fetch_htf_data(self):
        """Récupère les données du timeframe supérieur pour confirmation multi-TF."""
        for symbol in config.TRADING_PAIRS:
            try:
                htf_df = self.data_engine.fetch_ohlcv(
                    symbol, timeframe=config.SECONDARY_TIMEFRAME
                )
                if htf_df is not None and len(htf_df) > 20:
                    self._htf_dataframes[symbol] = compute_all_indicators(htf_df)
            except Exception as e:
                logger.debug(f"Erreur HTF {symbol}: {e}")

    # ── V3: Multi-timeframe confirmation ─────────────────

    def _get_htf_trend(self, symbol: str) -> str:
        """Retourne la tendance du timeframe supérieur: 'bullish', 'bearish', 'neutral'."""
        htf_df = self._htf_dataframes.get(symbol)
        if htf_df is None:
            return "neutral"
        return get_trend_direction(htf_df)

    # ── V3: VWAP filter ─────────────────────────────────

    def _check_vwap_alignment(self, df, signal_type: SignalType) -> float:
        """
        Vérifie l'alignement avec le VWAP.
        Retourne un multiplicateur: >1 si aligné, <1 si contre-VWAP.
        """
        if df is None or len(df) < 5:
            return 1.0

        last = df.iloc[-1]
        vwap = last.get("vwap")
        close = last.get("close")

        if vwap is None or close is None or vwap == 0:
            return 1.0

        price_vs_vwap = (close - vwap) / vwap

        if signal_type == SignalType.BUY:
            if price_vs_vwap > 0:
                return 1.15  # Prix au-dessus du VWAP → confirmation haussière
            elif price_vs_vwap < -0.005:
                return 0.80  # Prix bien en-dessous → risque de résistance
            return 1.0

        elif signal_type in (SignalType.SELL, SignalType.SHORT):
            if price_vs_vwap < 0:
                return 1.15  # Prix sous le VWAP → confirmation baissière
            elif price_vs_vwap > 0.005:
                return 0.80  # Prix bien au-dessus → risque de support
            return 1.0

        return 1.0

    # ── Analyse ─────────────────────────────────────────

    def analyze_pair(self, symbol: str, df=None) -> list[Signal]:
        """Analyse une paire avec toutes les stratégies + filtres V3."""
        if df is None:
            df = self.data_engine.fetch_ohlcv(symbol)
        if df is None or len(df) < 30:
            logger.debug(f"{symbol}: données insuffisantes")
            return []

        df = compute_all_indicators(df)
        df = compute_vwap(df)  # V3: ajouter le VWAP
        regime = self._current_regime.get(symbol, "")

        # V3: Tendance HTF pour confirmation
        htf_trend = self._get_htf_trend(symbol)

        # V3: BTC correlation filter
        btc_bias = self.btc_correlation.get_altcoin_bias(symbol)

        signals = []
        for name, strategy in self.strategies.items():
            try:
                sig = strategy.analyze(df, symbol)

                if sig.type != SignalType.HOLD:
                    # V3: Pondération par régime uniquement (pas de sentiment sur les signaux)
                    sig.confidence = self.learning.get_weighted_confidence(
                        name, sig.confidence,
                        regime=regime, sentiment_bias=1.0  # V3: neutralisé
                    )

                    # V3: Multi-timeframe confirmation
                    if sig.type == SignalType.BUY and htf_trend == "bullish":
                        sig.confidence *= config.MTF_CONFIRMATION_BOOST
                    elif sig.type == SignalType.BUY and htf_trend == "bearish":
                        sig.confidence *= config.MTF_CONTRADICTION_PENALTY
                    elif sig.type in (SignalType.SELL, SignalType.SHORT) and htf_trend == "bearish":
                        sig.confidence *= config.MTF_CONFIRMATION_BOOST
                    elif sig.type in (SignalType.SELL, SignalType.SHORT) and htf_trend == "bullish":
                        sig.confidence *= config.MTF_CONTRADICTION_PENALTY

                    # V3: VWAP alignment
                    vwap_mult = self._check_vwap_alignment(df, sig.type)
                    sig.confidence *= vwap_mult

                    # V3: BTC correlation filter pour altcoins
                    if symbol != "BTC/USDT":
                        sig.confidence *= btc_bias.get(
                            "buy_mult" if sig.type == SignalType.BUY else "sell_mult", 1.0
                        )

                    # Re-clamp
                    sig.confidence = max(0.0, min(1.0, sig.confidence))

                signals.append(sig)

                self.db.record_signal(
                    symbol=symbol,
                    strategy_name=name,
                    signal_type=sig.type.value,
                    confidence=sig.confidence,
                    reason=sig.reason,
                    regime=regime,
                )

            except Exception as e:
                logger.error(f"Erreur stratégie {name} sur {symbol}: {e}")

        return signals

    def aggregate_signals(self, signals: list[Signal]) -> tuple[SignalType, float, str]:
        """
        Agrège les signaux — approche hybride max + consensus.
        Prend le max des signaux concordants, avec un bonus si plusieurs
        stratégies sont d'accord (au lieu de diviser par N total).
        """
        buy_signals = []
        sell_signals = []
        short_signals = []

        for sig in signals:
            if sig.type == SignalType.BUY:
                buy_signals.append((sig.confidence, sig.strategy_name))
            elif sig.type == SignalType.SELL:
                sell_signals.append((sig.confidence, sig.strategy_name))
            elif sig.type == SignalType.SHORT:
                short_signals.append((sig.confidence, sig.strategy_name))

        def _score(sigs):
            """Score = max confidence + bonus consensus (10% par strat supplémentaire)."""
            if not sigs:
                return 0.0, []
            max_conf = max(c for c, _ in sigs)
            # Bonus si plusieurs stratégies sont d'accord
            consensus_bonus = 0.10 * (len(sigs) - 1)
            score = min(1.0, max_conf + consensus_bonus)
            reasons = [f"{name}({conf:.2f})" for conf, name in sigs]
            return score, reasons

        buy_score, buy_reasons = _score(buy_signals)
        sell_score, sell_reasons = _score(sell_signals)
        short_score, short_reasons = _score(short_signals)

        if (config.ENABLE_FUTURES and short_score >= config.SHORT_CONFIDENCE_THRESHOLD
                and short_score > sell_score):
            reason = f"Consensus SHORT: {', '.join(short_reasons)}"
            return SignalType.SHORT, short_score, reason

        if buy_score > sell_score and buy_score >= config.MIN_CONFIDENCE:
            reason = f"Consensus BUY: {', '.join(buy_reasons)}"
            return SignalType.BUY, buy_score, reason

        if sell_score > buy_score and sell_score >= config.MIN_CONFIDENCE:
            reason = f"Consensus SELL: {', '.join(sell_reasons)}"
            return SignalType.SELL, sell_score, reason

        return SignalType.HOLD, 0.0, "Pas de consensus"

    # ── Cycle principal ─────────────────────────────────

    def run_cycle(self):
        """Exécute un cycle complet d'analyse et de trading."""
        self._cycle_count += 1
        self._check_daily_reset()

        logger.info(f"── Cycle #{self._cycle_count} ──")

        # Tâches périodiques
        self._maybe_run_discovery()
        self._update_sentiment()
        self._maybe_reload_meta_config()

        current_prices: dict[str, float] = {}
        dataframes: dict = {}

        # 0. Pré-fetch des données
        for symbol in config.TRADING_PAIRS:
            df = self.data_engine.fetch_ohlcv(symbol)
            if df is not None and len(df) > 0:
                dataframes[symbol] = compute_all_indicators(df)
                price = self.data_engine.get_current_price(symbol)
                if price:
                    current_prices[symbol] = price

        # V3: Fetch HTF data + BTC correlation
        self._fetch_htf_data()
        self.btc_correlation.update(current_prices)

        # Détecter les régimes
        self._detect_regimes(dataframes)

        regimes = list(self._current_regime.values())
        if regimes:
            dominant = max(set(regimes), key=regimes.count)
            logger.info(f"Régimes: {dict(self._current_regime)} → dominant: {dominant}")

        # V3: Log BTC correlation
        btc_state = self.btc_correlation.get_btc_state()
        if btc_state:
            logger.info(
                f"BTC: {btc_state['trend']} (momentum: {btc_state['momentum']:+.2f}%, "
                f"dominance_shift: {btc_state['dominance_shift']:+.2f}%)"
            )

        # 1. Vérifier les stops
        for symbol in list(self.risk_manager.positions.keys()):
            price = current_prices.get(symbol) or self.data_engine.get_current_price(symbol)
            if price:
                current_prices[symbol] = price
                result = self.execution.check_and_execute_stops(symbol, price)
                if result:
                    logger.info(f"Stop exécuté sur {symbol}: {result['reason']}")

        # 2. Analyser chaque paire et exécuter
        for symbol in config.TRADING_PAIRS:
            try:
                price = current_prices.get(symbol)
                if not price:
                    continue

                df = dataframes.get(symbol)
                signals = self.analyze_pair(symbol, df)
                if not signals:
                    continue

                signal_type, confidence, reason = self.aggregate_signals(signals)
                regime = self._current_regime.get(symbol, "")

                kelly_f = self.learning.calculate_kelly_fraction(
                    reason.split(":")[0] if ":" in reason else "",
                    regime=regime
                )

                # V3: F&G pour le sizing uniquement
                sentiment_size = self._current_sentiment.get("size_multiplier", 1.0)

                if signal_type == SignalType.BUY:
                    result = self.execution.execute_buy(
                        symbol, price,
                        strategy_name=reason.split(":")[0],
                        confidence=confidence, reason=reason,
                        regime=regime, size_multiplier=sentiment_size,
                        kelly_fraction=kelly_f,
                    )
                    if result:
                        htf = self._get_htf_trend(symbol)
                        logger.info(
                            f"ACHAT: {symbol} @ ${price:.4f} "
                            f"(conf: {confidence:.2f}, regime: {regime}, HTF: {htf})"
                        )

                elif signal_type == SignalType.SELL:
                    if symbol in self.risk_manager.positions:
                        result = self.execution.close_position(symbol, price, reason)
                        if result:
                            logger.info(f"VENTE: {symbol} — {reason}")

                elif signal_type == SignalType.SHORT:
                    result = self.execution.execute_short(
                        symbol, price,
                        strategy_name=reason.split(":")[0],
                        confidence=confidence, reason=reason,
                        regime=regime, leverage=config.MAX_LEVERAGE,
                        size_multiplier=sentiment_size,
                        kelly_fraction=kelly_f,
                    )
                    if result:
                        logger.info(
                            f"SHORT: {symbol} @ ${price:.4f} x{config.MAX_LEVERAGE} "
                            f"(conf: {confidence:.2f})"
                        )

            except Exception as e:
                logger.error(f"Erreur sur {symbol}: {e}")

        # 3. V6: Funding Rate Arbitrage
        if self.funding_arb:
            try:
                # Available balance for arb = total balance minus directional positions
                stats_pre = self.risk_manager.get_stats()
                arb_invested = self.funding_arb.get_total_invested()
                directional_invested = sum(
                    p.quantity * current_prices.get(p.symbol, p.entry_price)
                    for p in self.risk_manager.positions.values()
                    if p.side == "long"
                )
                available_for_arb = stats_pre["current_balance"] - directional_invested - arb_invested

                self.funding_arb.run_cycle(available_for_arb, current_prices)

                # Log arb stats periodically
                if self._cycle_count % 12 == 0:  # Every hour (12 * 5min)
                    arb_stats = self.funding_arb.get_stats()
                    if arb_stats["open_positions"] > 0:
                        logger.info(
                            f"💰 Funding Arb: {arb_stats['open_positions']} positions | "
                            f"Invested: ${arb_stats['open_invested']:.2f} | "
                            f"Funding earned: ${arb_stats['total_funding_earned']:.4f} | "
                            f"Net P&L: ${arb_stats['total_net_pnl']:+.4f}"
                        )
            except Exception as e:
                logger.error(f"Erreur funding arbitrage: {e}")

        # 4. Learning
        if self._cycle_count % 10 == 0:
            dominant_regime = ""
            if regimes:
                dominant_regime = max(set(regimes), key=regimes.count)
            self.learning.update_weights(current_regime=dominant_regime)

        # 5. Snapshot — include arb P&L in portfolio value
        stats = self.risk_manager.get_stats()
        arb_pnl = self.funding_arb.get_total_pnl() if self.funding_arb else 0
        total_portfolio = stats["portfolio_value"] + arb_pnl

        self.db.record_portfolio_snapshot(
            balance=stats["current_balance"],
            portfolio_value=total_portfolio,
            open_positions=stats["open_positions"],
            daily_pnl=stats["daily_pnl"],
        )

        # 6. Dashboard
        self.dashboard.generate(
            self.risk_manager,
            self.learning.strategy_weights,
            current_prices,
            current_regimes=self._current_regime,
            current_sentiment=self._current_sentiment,
        )

        # Log du statut
        risk_metrics = self.risk_manager.get_risk_metrics()
        arb_info = ""
        if self.funding_arb and self.funding_arb.positions:
            arb_info = f" | Arb: {len(self.funding_arb.positions)} pos, ${arb_pnl:+.4f}"

        logger.info(
            f"Portfolio: ${total_portfolio:.2f} | "
            f"P&L: {'+' if stats['total_pnl'] + arb_pnl >= 0 else ''}${stats['total_pnl'] + arb_pnl:.2f} | "
            f"Positions: {stats['open_positions']}/{config.MAX_CONCURRENT_POSITIONS} "
            f"(shorts: {stats['short_positions']}) | "
            f"WR: {stats['win_rate']:.0%} | "
            f"Sharpe: {risk_metrics['sharpe_ratio']:.2f} | "
            f"MaxDD: {risk_metrics['max_drawdown']:.1%}"
            f"{arb_info}"
        )

    def run(self, single_cycle: bool = False):
        """Lance la boucle principale du bot."""
        logger.info("Bot V6 démarré !")

        viable_pairs = self.data_engine.filter_viable_pairs(config.TRADING_PAIRS)
        if not viable_pairs:
            logger.warning("Aucune paire viable trouvée, utilisation des paires configurées")
        else:
            config.TRADING_PAIRS = viable_pairs
            logger.info(f"Paires viables: {', '.join(viable_pairs)}")

        if single_cycle:
            self.run_cycle()
            logger.info("Dry run terminé.")
            return

        while self._running:
            try:
                self.run_cycle()
                time.sleep(config.TRADING_INTERVAL_SECONDS)
            except KeyboardInterrupt:
                break
            except Exception as e:
                logger.error(f"Erreur dans la boucle principale: {e}")
                time.sleep(5)

        logger.info("Bot arrêté proprement.")
        self._print_final_stats()

    def _print_final_stats(self):
        stats = self.risk_manager.get_stats()
        risk = self.risk_manager.get_risk_metrics()
        arb_pnl = self.funding_arb.get_total_pnl() if self.funding_arb else 0
        total_pnl = stats["total_pnl"] + arb_pnl

        logger.info("=" * 60)
        logger.info("  RÉSULTATS FINAUX — V6")
        logger.info("=" * 60)
        logger.info(f"  Balance initiale : ${stats['initial_balance']:.2f}")
        logger.info(f"  Portfolio final  : ${stats['portfolio_value'] + arb_pnl:.2f}")
        logger.info(f"  P&L total        : ${total_pnl:+.2f} ({total_pnl / stats['initial_balance']:+.1%})")
        logger.info(f"  ├─ Directionnel  : ${stats['total_pnl']:+.2f}")
        logger.info(f"  └─ Funding Arb   : ${arb_pnl:+.2f}")
        logger.info(f"  Trades           : {stats['total_trades']}")
        logger.info(f"  Win rate         : {stats['win_rate']:.0%}")
        logger.info(f"  Sharpe ratio     : {risk['sharpe_ratio']:.2f}")
        logger.info(f"  Sortino ratio    : {risk['sortino_ratio']:.2f}")
        logger.info(f"  Max drawdown     : {risk['max_drawdown']:.2%}")

        if self.funding_arb:
            arb_stats = self.funding_arb.get_stats()
            logger.info(f"  ── Funding Arb ──")
            logger.info(f"  Positions ouvertes : {arb_stats['open_positions']}")
            logger.info(f"  Positions fermées  : {arb_stats['closed_count']}")
            logger.info(f"  Funding collecté   : ${arb_stats['total_funding_earned']:.4f}")
            logger.info(f"  Frais payés        : ${arb_stats['total_fees_paid']:.4f}")
            logger.info(f"  Net P&L arb        : ${arb_stats['total_net_pnl']:+.4f}")

        logger.info(f"  Dashboard        : {config.DASHBOARD_PATH}")
        logger.info("=" * 60)

    def show_status(self):
        stats = self.risk_manager.get_stats()
        risk = self.risk_manager.get_risk_metrics()
        print(f"\n  Portfolio : ${stats['portfolio_value']:.2f}")
        print(f"  P&L      : ${stats['total_pnl']:+.2f}")
        print(f"  Trades   : {stats['total_trades']}")
        print(f"  Win Rate : {stats['win_rate']:.0%}")
        print(f"  Sharpe   : {risk['sharpe_ratio']:.2f}")
        print(f"  Sortino  : {risk['sortino_ratio']:.2f}")
        print(f"  Max DD   : {risk['max_drawdown']:.2%}")
        print(f"  Positions: {stats['open_positions']} (shorts: {stats['short_positions']})")
        print(f"  Halted   : {'OUI' if stats['is_halted'] else 'NON'}")
        print()


def main():
    parser = argparse.ArgumentParser(description="Crypto Trading Bot V6")
    parser.add_argument("--dry-run", action="store_true", help="Exécuter un seul cycle")
    parser.add_argument("--status", action="store_true", help="Afficher le statut")
    parser.add_argument("--backtest", action="store_true", help="Lancer un backtest")
    parser.add_argument("--backtest-days", type=int, default=30, help="Nombre de jours de backtest")
    parser.add_argument("--start-date", type=str, help="Date de début backtest (YYYY-MM-DD)")
    parser.add_argument("--end-date", type=str, help="Date de fin backtest (YYYY-MM-DD)")
    parser.add_argument("--optimize", action="store_true", help="Lancer l'optimisation Optuna")
    parser.add_argument("--opt-trials", type=int, default=100, help="Nombre de trials Optuna")
    args = parser.parse_args()

    if args.optimize:
        from optimizer import main as opt_main
        sys.argv = ["optimizer.py", "--trials", str(args.opt_trials), "--period", "multi"]
        opt_main()
    elif args.backtest:
        from backtest import Backtester
        bt = Backtester()
        bt.run(days=args.backtest_days, start_date=args.start_date, end_date=args.end_date)
    else:
        bot = TradingBot()
        if args.status:
            bot.show_status()
        else:
            bot.run(single_cycle=args.dry_run)


if __name__ == "__main__":
    main()
