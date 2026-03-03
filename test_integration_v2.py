#!/usr/bin/env python3
"""
Test d'intégration V2 — Vérifie que tous les modules fonctionnent ensemble.
"""
import sys
import os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pandas as pd
import numpy as np
from datetime import datetime, timezone

# Patcher config pour le test
import config
config.DATABASE_PATH = ":memory:"
config.PAPER_TRADING = True
config.ENABLE_FUTURES = True
config.SENTIMENT_ENABLED = False  # Pas d'API en test
config.TOKEN_DISCOVERY_ENABLED = False  # Pas d'exchange en test
config.META_STRATEGIST_ENABLED = False

errors = []
passes = []

def test(name, func):
    try:
        func()
        passes.append(name)
        print(f"  [PASS] {name}")
    except Exception as e:
        errors.append((name, str(e)))
        print(f"  [FAIL] {name}: {e}")


def make_test_df(n=100, trend="up"):
    """Génère un DataFrame OHLCV réaliste pour les tests."""
    np.random.seed(42)
    dates = pd.date_range("2025-01-01", periods=n, freq="5min")
    if trend == "up":
        base = 100 + np.cumsum(np.random.randn(n) * 0.5 + 0.1)
    elif trend == "down":
        base = 100 + np.cumsum(np.random.randn(n) * 0.5 - 0.1)
    else:
        base = 100 + np.cumsum(np.random.randn(n) * 0.3)

    df = pd.DataFrame({
        "timestamp": dates,
        "open": base,
        "high": base + np.abs(np.random.randn(n) * 0.5),
        "low": base - np.abs(np.random.randn(n) * 0.5),
        "close": base + np.random.randn(n) * 0.2,
        "volume": np.random.randint(1000, 100000, n).astype(float),
    })
    return df


print("\n" + "=" * 60)
print("  TEST D'INTÉGRATION V2")
print("=" * 60 + "\n")

# ── 1. Database V2 ──────────────────────────────────

def test_database():
    from database import Database
    db = Database(":memory:")

    # Tables de base
    db.record_trade_open("T-001", "BTC/USDT", "long", 50000, 0.01, "ema_cross", leverage=1.0, regime="bull")
    db.record_trade_close("T-001", 51000, 10.0, 0.02, "Take profit")

    # Nouvelles tables V2
    db.record_market_regime("BTC/USDT", "bull", 0.8, 30.0, 0.6, 0.7)
    regime = db.get_latest_regime("BTC/USDT")
    assert regime is not None
    assert regime["regime"] == "bull"

    db.record_sentiment(25, "Extreme Fear", "buy", 1.2)
    sentiment = db.get_latest_sentiment()
    assert sentiment is not None
    assert sentiment["fear_greed_index"] == 25

    db.record_token_score("SOL/USDT", 0.8, 0.6, 0.9, 0.7, 0.75)
    scores = db.get_top_token_scores(5)
    assert len(scores) == 1

    # Stats par régime
    db.record_trade_open("T-002", "ETH/USDT", "short", 3000, 1.0, "rsi_reversion", leverage=2.0, regime="bear")
    db.record_trade_close("T-002", 2800, 400.0, 0.067, "Take profit short")
    regime_stats = db.get_strategy_stats_by_regime("bear")
    assert "rsi_reversion" in regime_stats

test("Database V2 (tables + régime + sentiment + token_scores)", test_database)


# ── 2. Regime Detector ──────────────────────────────

def test_regime_detector():
    from database import Database
    from regime_detector import RegimeDetector
    from indicators import compute_all_indicators

    db = Database(":memory:")
    detector = RegimeDetector(db)

    df = make_test_df(100, "up")
    df = compute_all_indicators(df)
    result = detector.detect(df, "BTC/USDT")
    assert result["regime"] in ["bull", "bear", "range", "high_vol"]
    assert 0 <= result["confidence"] <= 1

    # Test boost
    boost = detector.get_regime_boost("bull", "ema_cross")
    assert boost == 1.3

    size_mult = detector.get_size_multiplier("high_vol")
    assert size_mult == config.REGIME_HIGH_VOL_SIZE_MULT

test("Regime Detector (detect + boost + size_multiplier)", test_regime_detector)


# ── 3. Strategies with SHORT ────────────────────────

def test_strategies_short():
    from strategies.base import SignalType
    from strategies import ALL_STRATEGIES
    from indicators import compute_all_indicators

    assert "rsi_reversion" in ALL_STRATEGIES
    assert "macd_cross" in ALL_STRATEGIES
    assert "bollinger_breakout" in ALL_STRATEGIES
    assert "ema_cross" in ALL_STRATEGIES
    assert "volume_momentum" in ALL_STRATEGIES

    # Vérifier que SignalType.SHORT existe
    assert hasattr(SignalType, "SHORT")

    # Test chaque stratégie avec des données
    df = make_test_df(100)
    df = compute_all_indicators(df)
    for name, cls in ALL_STRATEGIES.items():
        strategy = cls()
        sig = strategy.analyze(df, "BTC/USDT")
        assert sig.type in [SignalType.BUY, SignalType.SELL, SignalType.HOLD, SignalType.SHORT]

test("Strategies (5 strategies + SignalType.SHORT)", test_strategies_short)


# ── 4. Risk Manager V2 ──────────────────────────────

def test_risk_manager_v2():
    from risk_manager import RiskManager

    rm = RiskManager(1000.0)

    # Test position long
    can, msg = rm.can_open_position("BTC/USDT", "long")
    assert can, msg
    pos = rm.open_position("BTC/USDT", 50000, 0.001, "test", "T-001", side="long", regime="bull")
    assert pos.side == "long"
    assert pos.regime == "bull"

    # Test position short
    can, msg = rm.can_open_position("ETH/USDT", "short")
    assert can, msg
    pos_s = rm.open_position("ETH/USDT", 3000, 0.1, "test", "T-002", side="short", leverage=2.0, regime="bear")
    assert pos_s.side == "short"
    assert pos_s.leverage == 2.0
    assert pos_s.margin_used == pos_s.notional_value / 2.0

    # Test stops long
    stop = rm.check_stops("BTC/USDT", 48000)
    assert stop is not None  # SL touché (2% de 50000 = 49000)

    # Test stops short (prix monte = loss)
    stop_s = rm.check_stops("ETH/USDT", 3100)  # SL short touché (2% au-dessus)
    assert stop_s is not None

    # Close long
    result = rm.close_position("BTC/USDT", 48000, "Stop loss")
    assert result is not None
    assert result["pnl"] < 0
    assert result["side"] == "long"

    # Close short (profit)
    result_s = rm.close_position("ETH/USDT", 2900, "Take profit")
    assert result_s is not None
    assert result_s["pnl"] > 0
    assert result_s["side"] == "short"

    # Regime-aware sizing
    qty_normal = rm.calculate_position_size("SOL/USDT", 100, regime="bull")
    qty_high_vol = rm.calculate_position_size("SOL/USDT", 100, regime="high_vol")
    assert qty_high_vol < qty_normal  # Réduit en haute vol

    # Kelly
    qty_kelly = rm.calculate_position_size("SOL/USDT", 100, kelly_fraction=0.5)
    assert qty_kelly > 0

test("Risk Manager V2 (long + short + leverage + régime + Kelly sizing)", test_risk_manager_v2)


# ── 5. Execution Engine V2 ──────────────────────────

def test_execution_v2():
    from risk_manager import RiskManager
    from database import Database
    from execution import ExecutionEngine

    db = Database(":memory:")
    rm = RiskManager(1000.0)
    exec_engine = ExecutionEngine(rm, db, paper_trading=True)

    # BUY
    result = exec_engine.execute_buy(
        "BTC/USDT", 50000, "ema_cross", 0.75, "test buy",
        regime="bull", kelly_fraction=1.0
    )
    assert result is not None
    assert result["side"] == "long"

    # SELL
    sell_result = exec_engine.execute_sell("BTC/USDT", 51000, "Take profit")
    assert sell_result is not None
    assert sell_result["pnl"] > 0

    # SHORT
    short_result = exec_engine.execute_short(
        "ETH/USDT", 3000, "rsi_reversion", 0.80, "test short",
        regime="bear", leverage=2.0
    )
    assert short_result is not None
    assert short_result["side"] == "short"

    # CLOSE SHORT
    close_result = exec_engine.execute_close_short("ETH/USDT", 2900, "Take profit short")
    assert close_result is not None
    assert close_result["pnl"] > 0

    # close_position generic
    exec_engine.execute_buy("SOL/USDT", 100, "test", 0.7, "test", regime="range")
    close = exec_engine.close_position("SOL/USDT", 102, "Manual close")
    assert close is not None

    # Stops check
    exec_engine.execute_buy("DOT/USDT", 50, "test", 0.7, "test")
    stop_result = exec_engine.check_and_execute_stops("DOT/USDT", 45)  # -10%, well past SL
    assert stop_result is not None

test("Execution Engine V2 (buy + sell + short + close_short + stops)", test_execution_v2)


# ── 6. Learning Module V2 ───────────────────────────

def test_learning_v2():
    from database import Database
    from learning import LearningModule

    db = Database(":memory:")
    learning = LearningModule(db)

    # Ajouter des trades pour le learning
    for i in range(15):
        tid = f"T-{i:03d}"
        pnl = 5.0 if i % 3 != 0 else -3.0
        db.record_trade_open(tid, "BTC/USDT", "long", 50000, 0.01, "ema_cross", regime="bull")
        db.record_trade_close(tid, 50000 + pnl * 100, pnl, pnl / 500, "test")

    # Update weights
    weights = learning.update_weights(current_regime="bull")
    assert "ema_cross" in weights

    # Weighted confidence
    conf = learning.get_weighted_confidence("ema_cross", 0.7, regime="bull", sentiment_bias=1.1)
    assert 0.0 <= conf <= 1.0

    # Kelly
    kelly = learning.calculate_kelly_fraction("ema_cross", regime="bull")
    assert 0.25 <= kelly <= 2.0

    # Summary
    summary = learning.get_learning_summary()
    assert "strategy_weights" in summary
    assert "regime_stats" in summary

test("Learning V2 (régime-aware weights + Kelly + sentiment bias)", test_learning_v2)


# ── 7. Dashboard V2 ─────────────────────────────────

def test_dashboard_v2():
    from database import Database
    from risk_manager import RiskManager
    from dashboard import Dashboard

    config.DASHBOARD_PATH = "/tmp/test_dashboard_v2.html"
    db = Database(":memory:")
    rm = RiskManager(1000.0)
    dashboard = Dashboard(db)

    # Ouvrir une position pour le test
    rm.open_position("BTC/USDT", 50000, 0.001, "ema_cross", "T-001", side="long", regime="bull")
    rm.open_position("ETH/USDT", 3000, 0.1, "rsi_reversion", "T-002", side="short", leverage=2.0, regime="bear")

    html = dashboard.generate(
        rm,
        config.STRATEGY_WEIGHTS,
        current_prices={"BTC/USDT": 51000, "ETH/USDT": 2900},
        current_regimes={"BTC/USDT": "bull", "ETH/USDT": "bear"},
        current_sentiment={"value": 25, "label": "Extreme Fear", "buy_boost": 1.3, "sell_boost": 0.7, "size_multiplier": 0.9},
    )

    assert "BULL" in html
    assert "BEAR" in html
    assert "Extreme Fear" in html
    assert "SHORT" in html
    assert "LONG" in html
    assert len(html) > 1000

test("Dashboard V2 (régime + sentiment + positions long/short)", test_dashboard_v2)


# ── 8. Meta-stratège ────────────────────────────────

def test_meta_strategist():
    from database import Database
    import json

    # Créer une DB fichier pour le test
    test_db = "/tmp/test_meta_strat.db"
    config.DATABASE_PATH = test_db
    config.META_CONFIG_PATH = "/tmp/test_meta_config.json"

    db = Database(test_db)

    # Ajouter des trades
    for i in range(20):
        tid = f"M-{i:03d}"
        strategy = ["ema_cross", "rsi_reversion", "macd_cross"][i % 3]
        side = "short" if i % 5 == 0 else "long"
        pnl = 5.0 if i % 3 != 0 else -3.0
        regime = "bull" if i % 2 == 0 else "bear"
        db.record_trade_open(tid, "BTC/USDT", side, 50000, 0.01, strategy, regime=regime)
        db.record_trade_close(tid, 50000 + pnl * 100, pnl, pnl / 500, "test")

    db.record_portfolio_snapshot(1000, 1050, 2, 5.0)
    db.record_portfolio_snapshot(1050, 1060, 1, 10.0)

    from meta_strategist import analyze_and_recommend
    result = analyze_and_recommend()
    assert result is not None
    assert "strategy_weights" in result

    # Vérifier le fichier
    with open(config.META_CONFIG_PATH) as f:
        data = json.load(f)
    assert "generated_at" in data
    assert "strategy_weights" in data

    # Cleanup
    import os
    os.remove(test_db)
    os.remove(config.META_CONFIG_PATH)

    # Reset config
    config.DATABASE_PATH = ":memory:"

test("Meta-stratège (analyse DB + écriture meta_config.json)", test_meta_strategist)


# ── 9. ENABLE_FUTURES=False désactive les shorts ────

def test_futures_disabled():
    config.ENABLE_FUTURES = False

    from strategies.base import Strategy, SignalType, Signal

    class TestStrat(Strategy):
        name = "test_strat"
        def analyze(self, df, symbol):
            return self._short(0.9, "test short signal")

    strat = TestStrat()
    df = make_test_df(10)
    sig = strat.analyze(df, "TEST/USDT")
    assert sig.type == SignalType.SELL  # SHORT converti en SELL
    assert sig.confidence < 0.9  # Atténué (0.8x)

    config.ENABLE_FUTURES = True  # Restore

test("ENABLE_FUTURES=False convertit SHORT en SELL atténué", test_futures_disabled)


# ── Résultats ───────────────────────────────────────

print("\n" + "=" * 60)
print(f"  RÉSULTATS: {len(passes)} PASS / {len(errors)} FAIL")
print("=" * 60)

if errors:
    print("\n  ERREURS:")
    for name, err in errors:
        print(f"    - {name}: {err}")
    sys.exit(1)
else:
    print("\n  TOUS LES TESTS PASSENT !")
    sys.exit(0)
