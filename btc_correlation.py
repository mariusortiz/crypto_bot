"""
BTC Correlation Module V3 — Analyse de la corrélation BTC/altcoins.

Principe scientifique:
Quand BTC chute brutalement, ~85% des altcoins suivent (corrélation systémique).
Ce module détecte les mouvements BTC et ajuste les signaux altcoin en conséquence:
- BTC en chute → pénaliser les BUY altcoins, booster les SELL
- BTC en hausse → booster les BUY altcoins
- BTC stable → neutre

Référence: Bouri et al. (2019) "Co-explosivity in the cryptocurrency market"
"""
from collections import deque
from datetime import datetime, timezone
from typing import Optional
from utils import logger


class BTCCorrelation:
    """Analyse la corrélation BTC/altcoins pour filtrer les signaux."""

    def __init__(self, data_engine):
        self.data_engine = data_engine
        self._btc_prices: deque = deque(maxlen=60)  # ~30 min de prix à 30s
        self._btc_momentum: float = 0.0
        self._btc_trend: str = "neutral"  # bullish, bearish, neutral
        self._btc_dominance_shift: float = 0.0  # Variation relative BTC vs altcoins
        self._last_total_mcap_proxy: float = 0.0
        logger.info("BTCCorrelation V3 initialisé")

    def update(self, current_prices: dict[str, float]):
        """Met à jour l'état BTC avec les prix courants."""
        btc_price = current_prices.get("BTC/USDT")
        if btc_price is None:
            return

        self._btc_prices.append(btc_price)

        if len(self._btc_prices) < 5:
            return

        # Momentum court terme (5 dernières observations ~ 2.5 min)
        recent = list(self._btc_prices)
        short_momentum = (recent[-1] - recent[-5]) / recent[-5] * 100

        # Momentum moyen terme (20 dernières ~ 10 min)
        if len(recent) >= 20:
            mid_momentum = (recent[-1] - recent[-20]) / recent[-20] * 100
        else:
            mid_momentum = short_momentum

        self._btc_momentum = (short_momentum * 0.6 + mid_momentum * 0.4)

        # Classifier la tendance BTC
        if self._btc_momentum > 0.3:
            self._btc_trend = "bullish"
        elif self._btc_momentum < -0.3:
            self._btc_trend = "bearish"
        else:
            self._btc_trend = "neutral"

        # Proxy de dominance: comparer le mouvement BTC vs moyenne des altcoins
        alt_prices = {s: p for s, p in current_prices.items() if s != "BTC/USDT" and p > 0}
        if alt_prices and len(self._btc_prices) >= 10:
            btc_change = (recent[-1] - recent[-10]) / recent[-10] * 100 if recent[-10] > 0 else 0
            # On ne peut pas tracker les altcoins historiques ici,
            # mais on peut utiliser le ratio BTC/alt courant
            self._btc_dominance_shift = btc_change - self._btc_momentum * 0.5

    def get_altcoin_bias(self, symbol: str) -> dict:
        """
        Retourne le biais de corrélation pour un altcoin donné.
        Utilisé comme multiplicateur sur la confiance des signaux.

        Returns:
            {
                'buy_mult': float,   # Multiplicateur pour les signaux BUY (0.7-1.2)
                'sell_mult': float,  # Multiplicateur pour les signaux SELL (0.8-1.2)
            }
        """
        if symbol == "BTC/USDT":
            return {"buy_mult": 1.0, "sell_mult": 1.0}

        if len(self._btc_prices) < 5:
            return {"buy_mult": 1.0, "sell_mult": 1.0}

        # BTC en chute → pénaliser les achats altcoin, booster les ventes
        if self._btc_trend == "bearish":
            severity = min(abs(self._btc_momentum) / 2.0, 1.0)  # 0 à 1
            buy_penalty = 1.0 - (severity * 0.30)   # Jusqu'à -30% sur les BUY
            sell_boost = 1.0 + (severity * 0.20)     # Jusqu'à +20% sur les SELL
            return {
                "buy_mult": max(0.70, buy_penalty),
                "sell_mult": min(1.20, sell_boost),
            }

        # BTC en hausse → booster les achats altcoin (marée montante)
        if self._btc_trend == "bullish":
            severity = min(abs(self._btc_momentum) / 2.0, 1.0)
            buy_boost = 1.0 + (severity * 0.15)     # Jusqu'à +15% sur les BUY
            sell_penalty = 1.0 - (severity * 0.10)   # Jusqu'à -10% sur les SELL
            return {
                "buy_mult": min(1.15, buy_boost),
                "sell_mult": max(0.90, sell_penalty),
            }

        return {"buy_mult": 1.0, "sell_mult": 1.0}

    def get_btc_state(self) -> Optional[dict]:
        """Retourne l'état courant de BTC pour le logging/dashboard."""
        if len(self._btc_prices) < 5:
            return None
        return {
            "trend": self._btc_trend,
            "momentum": round(self._btc_momentum, 4),
            "dominance_shift": round(self._btc_dominance_shift, 4),
            "price": self._btc_prices[-1] if self._btc_prices else 0,
            "samples": len(self._btc_prices),
        }
