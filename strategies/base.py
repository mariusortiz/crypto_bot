"""Classe abstraite pour les stratégies de trading V2."""
from abc import ABC, abstractmethod
from dataclasses import dataclass
from enum import Enum
import pandas as pd
import config


class SignalType(Enum):
    BUY = "BUY"
    SELL = "SELL"
    SHORT = "SHORT"  # V2: vente à découvert (futures)
    HOLD = "HOLD"


@dataclass
class Signal:
    """Signal de trading émis par une stratégie."""
    type: SignalType
    confidence: float  # 0.0 à 1.0
    strategy_name: str
    reason: str
    metadata: dict = None

    def __post_init__(self):
        self.confidence = max(0.0, min(1.0, self.confidence))
        if self.metadata is None:
            self.metadata = {}


class Strategy(ABC):
    """Classe de base pour toutes les stratégies."""

    name: str = "base"

    @abstractmethod
    def analyze(self, df: pd.DataFrame, symbol: str) -> Signal:
        """Analyse les données et retourne un signal."""
        pass

    def _hold(self, reason: str = "Pas de signal clair") -> Signal:
        return Signal(SignalType.HOLD, 0.0, self.name, reason)

    def _buy(self, confidence: float, reason: str, **metadata) -> Signal:
        return Signal(SignalType.BUY, confidence, self.name, reason, metadata)

    def _sell(self, confidence: float, reason: str, **metadata) -> Signal:
        return Signal(SignalType.SELL, confidence, self.name, reason, metadata)

    def _short(self, confidence: float, reason: str, **metadata) -> Signal:
        """Signal SHORT — si futures désactivé, converti en SELL atténué."""
        if not config.ENABLE_FUTURES:
            return self._sell(confidence * 0.8, f"[SHORT>SELL] {reason}", **metadata)
        return Signal(SignalType.SHORT, confidence, self.name, reason, metadata)
