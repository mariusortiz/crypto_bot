"""Test d'intégration complet du bot."""
import numpy as np
import pandas as pd
from datetime import datetime, timezone, timedelta

# Simuler des données OHLCV réalistes
np.random.seed(42)
n = 100
base_price = 95000.0
prices = [base_price]
for i in range(n - 1):
    change = np.random.normal(0, 0.003)
    prices.append(prices[-1] * (1 + change))

timestamps = [datetime.now(timezone.utc) - timedelta(minutes=5 * (n - i)) for i in range(n)]

df = pd.DataFrame({
    "timestamp": timestamps,
    "open": prices,
    "high": [p * (1 + abs(np.random.normal(0, 0.001))) for p in prices],
    "low": [p * (1 - abs(np.random.normal(0, 0.001))) for p in prices],
    "close": [p * (1 + np.random.normal(0, 0.0005)) for p in prices],
    "volume": [np.random.uniform(100, 1000) for _ in range(n)],
})
df = df.set_index("timestamp")

# Calculer les indicateurs
from indicators import compute_all_indicators, get_trend_direction, get_volatility_state

df = compute_all_indicators(df)
print("Indicateurs calculés:", len(df.columns), "colonnes")

# Tester chaque stratégie
from strategies import ALL_STRATEGIES

print("\n--- STRATEGIES ---")
for name, cls in ALL_STRATEGIES.items():
    strategy = cls()
    sig = strategy.analyze(df, "BTC/USDT")
    print(f"  {name:25s} -> {sig.type.value:4s} | conf: {sig.confidence:.2f} | {sig.reason}")

print(f"\nTendance: {get_trend_direction(df)}")
print(f"Volatilite: {get_volatility_state(df)}")

# Tester le Risk Manager
from risk_manager import RiskManager

rm = RiskManager(200.0)
can, msg = rm.can_open_position("BTC/USDT")
print(f"\nCan open position: {can} ({msg})")
size = rm.calculate_position_size("BTC/USDT", 95000)
print(f"Position size: {size:.8f} BTC (${size * 95000:.2f})")

# Tester le flow complet
from database import Database
from execution import ExecutionEngine

db = Database(":memory:")
ee = ExecutionEngine(rm, db, paper_trading=True)

result = ee.execute_buy("BTC/USDT", 95000, "test_strategy", 0.7, "test signal")
print(f"\nBuy executed: {result['trade_id']}")
print(f"Balance after buy: ${rm.current_balance:.2f}")

# Simuler un gain
result = ee.execute_sell("BTC/USDT", 95500, "take profit test")
pnl = result["pnl"]
pnl_pct = result["pnl_pct"]
print(f"Sell executed: P&L=${pnl:.4f} ({pnl_pct:+.2%})")
print(f"Balance after sell: ${rm.current_balance:.2f}")

# Vérifier les stats
stats = rm.get_stats()
print(f"\nStats: trades={stats['total_trades']}, win_rate={stats['win_rate']:.0%}, total_pnl=${stats['total_pnl']:.4f}")

# Dashboard
from dashboard import Dashboard
from learning import LearningModule

lm = LearningModule(db)
dash = Dashboard(db)
html = dash.generate(rm, lm.strategy_weights)
print(f"Dashboard genere: {len(html)} chars")

# Vérifier la DB
trades = db.get_recent_trades()
print(f"Trades en DB: {len(trades)}")

print("\n=== ALL INTEGRATION TESTS PASSED ===")
