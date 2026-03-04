from strategies.base import Signal, Strategy
from strategies.ichimoku import IchimokuCloud
from strategies.sr_breakout import SRBreakout
from strategies.relative_strength import RelativeStrength
from strategies.trend_ema50_200 import TrendEMA50_200
from strategies.volume_momentum import VolumeMomentum
from strategies.macd_cross import MACDCross

ALL_STRATEGIES: dict[str, type[Strategy]] = {
    "ichimoku": IchimokuCloud,
    "sr_breakout": SRBreakout,
    "relative_strength": RelativeStrength,
    "trend_ema50_200": TrendEMA50_200,
    "volume_momentum": VolumeMomentum,
    "macd_cross": MACDCross,
}
