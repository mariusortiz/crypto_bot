"""
Bollinger Band Breakout Strategy
─────────────────────────────────
Principe : Après une période de faible volatilité (squeeze),
le prix tend à faire un mouvement directionnel fort.
- BUY quand le prix casse au-dessus de la bande supérieure après un squeeze
- SELL quand le prix casse en-dessous de la bande inférieure après un squeeze
- Confirmation avec le volume.

Référence : Bollinger, J. (2002) "Bollinger on Bollinger Bands"
"""
import pandas as pd
import numpy as np
from strategies.base import Strategy, Signal


class BollingerBreakout(Strategy):
    name = "bollinger_breakout"

    SQUEEZE_PERCENTILE = 0.25  # BB width dans le 25e percentile = squeeze
    VOLUME_CONFIRMATION = 1.3  # Volume 30% au-dessus de la moyenne

    def analyze(self, df: pd.DataFrame, symbol: str) -> Signal:
        if df is None or len(df) < 5:
            return self._hold("Données insuffisantes")

        last = df.iloc[-1]
        prev = df.iloc[-2]

        close = last.get("close")
        bb_upper = last.get("bb_upper")
        bb_lower = last.get("bb_lower")
        bb_middle = last.get("bb_middle")
        bb_width = last.get("bb_width")
        bb_pct = last.get("bb_pct")
        volume_ratio = last.get("volume_ratio")

        prev_close = prev.get("close")
        prev_bb_upper = prev.get("bb_upper")
        prev_bb_lower = prev.get("bb_lower")

        if any(pd.isna(v) for v in [close, bb_upper, bb_lower, bb_width]):
            return self._hold("Indicateurs Bollinger non disponibles")

        # Détecter le squeeze (volatilité basse récente)
        bb_widths = df["bb_width"].dropna()
        if len(bb_widths) < 10:
            return self._hold("Historique Bollinger insuffisant")

        # Vérifier si on était en squeeze récemment (5 dernières bougies)
        recent_widths = bb_widths.iloc[-5:]
        was_in_squeeze = any(
            (bb_widths < w).sum() / len(bb_widths) < self.SQUEEZE_PERCENTILE
            for w in recent_widths
        )

        # ── Breakout haussier ──
        if close > bb_upper and prev_close is not None and not pd.isna(prev_bb_upper) and prev_close <= prev_bb_upper:
            confidence = 0.5

            if was_in_squeeze:
                confidence += 0.2  # Breakout après squeeze = signal fort

            if not pd.isna(volume_ratio) and volume_ratio > self.VOLUME_CONFIRMATION:
                confidence += 0.15  # Volume confirme le breakout

            return self._buy(confidence,
                             f"Breakout Bollinger haussier {'après squeeze' if was_in_squeeze else ''}",
                             bb_pct=bb_pct, volume_ratio=volume_ratio, was_squeeze=was_in_squeeze)

        # ── Breakout baissier ──
        if close < bb_lower and prev_close is not None and not pd.isna(prev_bb_lower) and prev_close >= prev_bb_lower:
            confidence = 0.5

            if was_in_squeeze:
                confidence += 0.2

            if not pd.isna(volume_ratio) and volume_ratio > self.VOLUME_CONFIRMATION:
                confidence += 0.15

            # V2: Breakout baissier après squeeze avec volume → SHORT
            if was_in_squeeze and not pd.isna(volume_ratio) and volume_ratio > 2.0:
                return self._short(confidence + 0.05,
                                   f"Breakout BB baissier fort après squeeze → SHORT",
                                   bb_pct=bb_pct, volume_ratio=volume_ratio, was_squeeze=True)

            return self._sell(confidence,
                              f"Breakout Bollinger baissier {'après squeeze' if was_in_squeeze else ''}",
                              bb_pct=bb_pct, volume_ratio=volume_ratio, was_squeeze=was_in_squeeze)

        # ── Mean reversion depuis les extrêmes ──
        if not pd.isna(bb_pct):
            if bb_pct > 1.0 and not was_in_squeeze:
                return self._sell(0.35, f"Prix au-dessus de BB supérieure sans squeeze (bb%: {bb_pct:.2f})")
            if bb_pct < 0.0 and not was_in_squeeze:
                return self._buy(0.35, f"Prix en-dessous de BB inférieure sans squeeze (bb%: {bb_pct:.2f})")

        return self._hold(f"BB neutre (bb%: {bb_pct:.2f})" if not pd.isna(bb_pct) else "BB neutre")
