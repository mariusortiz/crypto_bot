"""
V5: Stratégie Force Relative vs BTC.

Concept: trader les altcoins qui SURPERFORMENT Bitcoin.
Si un alt monte plus que BTC (ou baisse moins), il a de la force propre.
C'est le concept de "rotation sectorielle" appliqué à la crypto.

Signaux:
- BUY: Alt surperforme BTC de >1.5x sur 24h + momentum positif
- SELL: Alt sous-performe BTC de <0.5x + momentum négatif

Note: ne s'applique PAS à BTC/USDT (retourne toujours HOLD).
"""
import pandas as pd
import numpy as np
import config
from strategies.base import Strategy, Signal, SignalType


class RelativeStrength(Strategy):
    name = "relative_strength"

    def analyze(self, df: pd.DataFrame, symbol: str) -> Signal:
        """
        Analyse standard (sans données BTC).
        Utilise la colonne 'relative_strength' si elle existe dans le df.
        Sinon, retourne HOLD.
        """
        if symbol == "BTC/USDT":
            return self._hold("RS non applicable à BTC")

        if df is None or len(df) < 30:
            return self._hold("Pas assez de données")

        last = df.iloc[-1]
        prev = df.iloc[-2] if len(df) >= 2 else last

        rs = last.get("relative_strength")
        if rs is None or pd.isna(rs):
            return self._hold("Force relative non calculée")

        prev_rs = prev.get("relative_strength")
        close = last.get("close")
        momentum = last.get("momentum_10", 0)
        vol_ratio = last.get("volume_ratio", 1)
        adx = last.get("adx", 0)

        if pd.isna(momentum):
            momentum = 0
        if pd.isna(vol_ratio):
            vol_ratio = 1
        if pd.isna(adx):
            adx = 0

        # RS croissant ou décroissant
        rs_trend = "flat"
        if not pd.isna(prev_rs) and prev_rs > 0:
            rs_change = (rs - prev_rs) / prev_rs
            if rs_change > 0.01:
                rs_trend = "rising"
            elif rs_change < -0.01:
                rs_trend = "falling"

        # ═══════════════════════════════════════════════
        # BUY: Alt surperforme BTC fortement
        # ═══════════════════════════════════════════════
        if rs >= config.RS_STRONG_THRESHOLD:
            # L'alt fait 1.5x la performance de BTC → force réelle
            conf = 0.55

            # RS en hausse (momentum de surperformance)
            if rs_trend == "rising":
                conf += 0.15

            # Volume confirme (pas juste un spike isolé)
            if vol_ratio > 1.3:
                conf += 0.08

            # Momentum propre positif
            if momentum > 1.0:
                conf += 0.10
            elif momentum > 0:
                conf += 0.05

            # Trend forte
            if adx > 25:
                conf += 0.05

            return self._buy(conf, f"RS forte {rs:.2f}x vs BTC ({rs_trend})",
                             relative_strength=rs)

        # RS modérément forte (1.2x - 1.5x) avec momentum croissant
        if rs >= 1.2 and rs_trend == "rising" and momentum > 0.5:
            conf = 0.45
            if vol_ratio > 1.3:
                conf += 0.08
            if adx > 25:
                conf += 0.05
            return self._buy(conf, f"RS croissante {rs:.2f}x vs BTC",
                             relative_strength=rs)

        # ═══════════════════════════════════════════════
        # SELL: Alt sous-performe BTC fortement
        # ═══════════════════════════════════════════════
        if rs <= config.RS_WEAK_THRESHOLD:
            # L'alt fait seulement 0.5x la perf de BTC → faiblesse
            conf = 0.55

            if rs_trend == "falling":
                conf += 0.15

            if vol_ratio > 1.3:
                conf += 0.08

            if momentum < -1.0:
                conf += 0.10
            elif momentum < 0:
                conf += 0.05

            if adx > 25:
                conf += 0.05

            return self._sell(conf, f"RS faible {rs:.2f}x vs BTC ({rs_trend})",
                              relative_strength=rs)

        # RS modérément faible avec momentum décroissant
        if rs <= 0.8 and rs_trend == "falling" and momentum < -0.5:
            conf = 0.45
            if vol_ratio > 1.3:
                conf += 0.08
            return self._sell(conf, f"RS décroissante {rs:.2f}x vs BTC",
                              relative_strength=rs)

        return self._hold(f"RS neutre: {rs:.2f}x vs BTC")

    def analyze_with_btc(self, df: pd.DataFrame, df_btc: pd.DataFrame, symbol: str) -> Signal:
        """
        Analyse complète avec données BTC fournies.
        Calcule la force relative on-the-fly.
        """
        if symbol == "BTC/USDT":
            return self._hold("RS non applicable à BTC")

        from indicators import compute_relative_strength
        rs_series = compute_relative_strength(df, df_btc)

        if rs_series is not None and not rs_series.empty:
            df = df.copy()
            df["relative_strength"] = rs_series

        return self.analyze(df, symbol)
