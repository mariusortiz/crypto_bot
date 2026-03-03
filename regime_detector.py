"""
Market Regime Detector — Classifie le marché en 4 régimes.
Chaque régime déclenche des ajustements de stratégie et de risk management.

Régimes :
- bull    : tendance haussière (ADX fort, prix > EMA50)
- bear    : tendance baissière (ADX fort, prix < EMA50)
- range   : pas de tendance claire (ADX faible)
- high_vol: volatilité extrême (ATR élevé, mouvements erratiques)
"""
import pandas as pd
import numpy as np
from typing import Optional
import config
from utils import logger


class RegimeDetector:
    """Classifie le régime de marché à partir des indicateurs techniques."""

    def __init__(self, database=None):
        self.db = database
        logger.info("RegimeDetector initialisé")

    def detect(self, df: pd.DataFrame, symbol: str) -> dict:
        """
        Analyse un DataFrame avec indicateurs et retourne le régime.

        Returns:
            {
                'regime': str,       # bull, bear, range, high_vol
                'confidence': float, # 0-1
                'adx': float,
                'atr_percentile': float,
                'trend_direction': str,  # bullish, bearish, neutral
                'details': str
            }
        """
        self._current_symbol = symbol
        if df is None or len(df) < 30:
            return self._default_regime("Données insuffisantes")

        last = df.iloc[-1]

        # Extraire les indicateurs
        adx = last.get("adx", 0)
        ema_9 = last.get("ema_9")
        ema_21 = last.get("ema_21")
        ema_50 = last.get("ema_50")
        close = last.get("close")
        atr = last.get("atr_14")

        if any(pd.isna(v) for v in [adx, close]) or pd.isna(ema_50):
            return self._default_regime("Indicateurs manquants")

        # ── Calcul ATR percentile (volatilité relative) ──
        atrs = df["atr_14"].dropna()
        if len(atrs) > 10:
            atr_percentile = (atrs < atr).sum() / len(atrs)
        else:
            atr_percentile = 0.5

        # ── Calcul de la direction de tendance ──
        price_vs_ema50 = (close - ema_50) / ema_50

        # Vérifie les EMAs alignées
        emas_bullish = (
            not pd.isna(ema_9) and not pd.isna(ema_21)
            and ema_9 > ema_21 > ema_50 and close > ema_9
        )
        emas_bearish = (
            not pd.isna(ema_9) and not pd.isna(ema_21)
            and ema_9 < ema_21 < ema_50 and close < ema_9
        )

        # ── Classification ──

        # Haute volatilité (prioritaire car affecte le risk management)
        if atr_percentile > config.REGIME_ATR_HIGH_PERCENTILE and adx > 30:
            confidence = min(1.0, atr_percentile)
            if close > ema_50:
                regime = "high_vol"
                details = f"Volatilité extrême haussière (ATR p{atr_percentile:.0%}, ADX {adx:.0f})"
            else:
                regime = "high_vol"
                details = f"Volatilité extrême baissière (ATR p{atr_percentile:.0%}, ADX {adx:.0f})"
            return self._result(regime, confidence, adx, atr_percentile, details)

        # Tendance forte (ADX > seuil)
        if adx > config.REGIME_ADX_TREND_THRESHOLD:
            if close > ema_50 and price_vs_ema50 > 0:
                confidence = 0.5
                if emas_bullish:
                    confidence += 0.25
                if adx > 35:
                    confidence += 0.15
                return self._result("bull", min(1.0, confidence), adx, atr_percentile,
                                    f"Tendance haussière (ADX {adx:.0f}, +{price_vs_ema50:.2%} vs EMA50)")
            else:
                confidence = 0.5
                if emas_bearish:
                    confidence += 0.25
                if adx > 35:
                    confidence += 0.15
                return self._result("bear", min(1.0, confidence), adx, atr_percentile,
                                    f"Tendance baissière (ADX {adx:.0f}, {price_vs_ema50:.2%} vs EMA50)")

        # Pas de tendance → range
        if adx < config.REGIME_ADX_WEAK_THRESHOLD:
            confidence = 0.5 + (config.REGIME_ADX_WEAK_THRESHOLD - adx) / config.REGIME_ADX_WEAK_THRESHOLD * 0.3
            return self._result("range", min(1.0, confidence), adx, atr_percentile,
                                f"Marché en range (ADX {adx:.0f})")

        # Zone grise entre 20 et 25 — tendance faible
        if close > ema_50:
            return self._result("bull", 0.4, adx, atr_percentile,
                                f"Tendance haussière faible (ADX {adx:.0f})")
        else:
            return self._result("bear", 0.4, adx, atr_percentile,
                                f"Tendance baissière faible (ADX {adx:.0f})")

    def get_regime_boost(self, regime: str, strategy_name: str) -> float:
        """Retourne le multiplicateur de boost pour une stratégie dans un régime donné."""
        boosts = config.REGIME_STRATEGY_BOOST.get(regime, {})
        return boosts.get(strategy_name, 1.0)

    def get_size_multiplier(self, regime: str) -> float:
        """Retourne le multiplicateur de taille de position pour un régime."""
        if regime == "high_vol":
            return config.REGIME_HIGH_VOL_SIZE_MULT
        return 1.0

    def _result(self, regime: str, confidence: float, adx: float,
                atr_percentile: float, details: str) -> dict:
        result = {
            "regime": regime,
            "confidence": confidence,
            "adx": adx,
            "atr_percentile": atr_percentile,
            "details": details,
        }
        # Enregistrer en DB si disponible
        if self.db and hasattr(self, '_current_symbol') and self._current_symbol:
            try:
                self.db.record_market_regime(
                    self._current_symbol, regime, confidence, adx, atr_percentile, confidence
                )
            except Exception:
                pass
        return result

    def _default_regime(self, reason: str) -> dict:
        return {
            "regime": "range",
            "confidence": 0.3,
            "adx": 0,
            "atr_percentile": 0.5,
            "details": f"Régime par défaut — {reason}",
        }
