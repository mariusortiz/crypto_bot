from strategies.base import Signal, Strategy
from strategies.rsi_reversion import RSIReversion
from strategies.macd_cross import MACDCross
from strategies.bollinger import BollingerBreakout
from strategies.ema_cross import EMACross
from strategies.volume_momentum import VolumeMomentum
from strategies.trend_ema50_200 import TrendEMA50_200

ALL_STRATEGIES: dict[str, type[Strategy]] = {
    "rsi_reversion": RSIReversion,
    "macd_cross": MACDCross,
    "bollinger_breakout": BollingerBreakout,
    "ema_cross": EMACross,
    "volume_momentum": VolumeMomentum,
    "trend_ema50_200": TrendEMA50_200,
}
