"""
Volume-Weighted Momentum Strategy
───────────────────────────────────
Principe : Un mouvement de prix accompagné d'un volume anormalement
élevé a plus de chances de se poursuivre.
- BUY quand momentum positif + volume > 1.5x la moyenne
- SELL quand momentum négatif + volume > 1.5x la moyenne
- Confirmation avec OBV (On-Balance Volume).

Référence : Granville, J.E. (1963) "Granville's New Key to Stock Market Profits"
"""
import pandas as pd
import numpy as np
from strategies.base import Strategy, Signal


class VolumeMomentum(Strategy):
    name = "volume_momentum"

    VOLUME_SPIKE_THRESHOLD = 1.5   # Volume 50% au-dessus de la moyenne
    VOLUME_STRONG_SPIKE = 2.5      # Volume 150% au-dessus
    MOMENTUM_THRESHOLD = 1.0       # Momentum minimum (% sur 10 périodes)
    STRONG_MOMENTUM = 3.0          # Momentum fort

    def analyze(self, df: pd.DataFrame, symbol: str) -> Signal:
        if df is None or len(df) < 5:
            return self._hold("Données insuffisantes")

        last = df.iloc[-1]
        prev = df.iloc[-2]

        close = last.get("close")
        volume_ratio = last.get("volume_ratio")
        momentum = last.get("momentum_10")
        obv = last.get("obv")
        obv_prev = prev.get("obv")

        if pd.isna(volume_ratio) or pd.isna(momentum):
            return self._hold("Indicateurs volume/momentum non disponibles")

        # Vérifier si le volume est anormalement élevé
        has_volume_spike = volume_ratio > self.VOLUME_SPIKE_THRESHOLD
        has_strong_volume = volume_ratio > self.VOLUME_STRONG_SPIKE

        # Vérifier l'OBV (On-Balance Volume) — confirme la pression acheteuse/vendeuse
        obv_rising = not pd.isna(obv) and not pd.isna(obv_prev) and obv > obv_prev
        obv_falling = not pd.isna(obv) and not pd.isna(obv_prev) and obv < obv_prev

        # Calculer la pente du prix récente (3 dernières bougies)
        recent_closes = df["close"].iloc[-4:]
        if len(recent_closes) >= 3:
            price_slope = (recent_closes.iloc[-1] - recent_closes.iloc[0]) / recent_closes.iloc[0] * 100
        else:
            price_slope = 0

        # ── Signal BUY : Momentum haussier + Volume ──
        if has_volume_spike and momentum > self.MOMENTUM_THRESHOLD:
            confidence = 0.45

            if has_strong_volume:
                confidence += 0.15
            elif has_volume_spike:
                confidence += 0.08

            if momentum > self.STRONG_MOMENTUM:
                confidence += 0.15
            else:
                confidence += 0.05

            if obv_rising:
                confidence += 0.1

            if price_slope > 0.5:
                confidence += 0.05

            return self._buy(confidence,
                             f"Volume spike ({volume_ratio:.1f}x) + momentum haussier ({momentum:.1f}%)",
                             volume_ratio=volume_ratio, momentum=momentum, obv_rising=obv_rising)

        # ── Signal SELL : Momentum baissier + Volume ──
        if has_volume_spike and momentum < -self.MOMENTUM_THRESHOLD:
            confidence = 0.45

            if has_strong_volume:
                confidence += 0.15
            elif has_volume_spike:
                confidence += 0.08

            if momentum < -self.STRONG_MOMENTUM:
                confidence += 0.15
            else:
                confidence += 0.05

            if obv_falling:
                confidence += 0.1

            if price_slope < -0.5:
                confidence += 0.05

            return self._sell(confidence,
                              f"Volume spike ({volume_ratio:.1f}x) + momentum baissier ({momentum:.1f}%)",
                              volume_ratio=volume_ratio, momentum=momentum, obv_falling=obv_falling)

        # V2: SHORT — Volume spike + momentum baissier très fort
        if has_strong_volume and momentum < -self.STRONG_MOMENTUM and obv_falling:
            return self._short(0.70, f"Volume spike ({volume_ratio:.1f}x) + momentum crash ({momentum:.1f}%) → SHORT",
                               volume_ratio=volume_ratio, momentum=momentum)

        # Volume élevé sans momentum clair — tension, potentiel mouvement
        if has_strong_volume and abs(momentum) < self.MOMENTUM_THRESHOLD:
            return self._hold(f"Volume très élevé ({volume_ratio:.1f}x) mais momentum faible — accumulation/distribution possible")

        return self._hold(f"Volume/momentum normaux (vol: {volume_ratio:.1f}x, mom: {momentum:.1f}%)")
