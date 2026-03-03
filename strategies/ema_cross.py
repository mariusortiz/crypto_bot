"""
EMA Crossover Strategy (9/21)
──────────────────────────────
Principe : Le croisement de deux EMAs de périodes différentes
capte les changements de tendance à court terme.
- BUY quand EMA 9 croise au-dessus de EMA 21
- SELL quand EMA 9 croise en-dessous de EMA 21
- Confirmation avec EMA 50 pour la tendance de fond et l'ADX.

Référence : Murphy, J.J. (1999) "Technical Analysis of the Financial Markets"
"""
import pandas as pd
from strategies.base import Strategy, Signal


class EMACross(Strategy):
    name = "ema_cross"

    def analyze(self, df: pd.DataFrame, symbol: str) -> Signal:
        if df is None or len(df) < 3:
            return self._hold("Données insuffisantes")

        last = df.iloc[-1]
        prev = df.iloc[-2]

        ema_9 = last.get("ema_9")
        ema_21 = last.get("ema_21")
        ema_50 = last.get("ema_50")
        ema_9_prev = prev.get("ema_9")
        ema_21_prev = prev.get("ema_21")
        close = last.get("close")
        adx = last.get("adx", 0)

        if any(pd.isna(v) for v in [ema_9, ema_21, ema_9_prev, ema_21_prev]):
            return self._hold("Indicateurs EMA non disponibles")

        # Détecter le croisement
        cross_up = ema_9_prev <= ema_21_prev and ema_9 > ema_21
        cross_down = ema_9_prev >= ema_21_prev and ema_9 < ema_21

        # Distance entre les EMAs (mesure la force du croisement)
        ema_spread = abs(ema_9 - ema_21) / ema_21 * 100

        # ── Signal BUY ──
        if cross_up:
            confidence = 0.5

            # Tendance de fond haussière (prix au-dessus EMA 50)
            if not pd.isna(ema_50) and close > ema_50:
                confidence += 0.15

            # ADX confirme une tendance
            if not pd.isna(adx) and adx > 20:
                confidence += 0.1

            # Spread significatif entre les EMAs
            if ema_spread > 0.1:
                confidence += 0.05

            return self._buy(confidence,
                             f"EMA 9/21 crossover haussier (spread: {ema_spread:.3f}%)",
                             ema_spread=ema_spread, above_ema50=not pd.isna(ema_50) and close > ema_50)

        # ── Signal SELL ──
        if cross_down:
            confidence = 0.5

            # Tendance de fond baissière
            if not pd.isna(ema_50) and close < ema_50:
                confidence += 0.15

            if not pd.isna(adx) and adx > 20:
                confidence += 0.1

            if ema_spread > 0.1:
                confidence += 0.05

            return self._sell(confidence,
                              f"EMA 9/21 crossover baissier (spread: {ema_spread:.3f}%)",
                              ema_spread=ema_spread, below_ema50=not pd.isna(ema_50) and close < ema_50)

        # V2: SHORT — crossover baissier sous EMA50 avec ADX fort
        if cross_down and not pd.isna(ema_50) and close < ema_50:
            if not pd.isna(adx) and adx > 30 and ema_spread > 0.2:
                return self._short(0.65, f"EMA cross baissier fort sous EMA50 → SHORT",
                                   ema_spread=ema_spread)

        # Pas de croisement — évaluer la position relative
        if ema_9 > ema_21 and not pd.isna(ema_50) and close > ema_50:
            return self._buy(0.3, "EMAs alignées haussières", ema_spread=ema_spread)

        if ema_9 < ema_21 and not pd.isna(ema_50) and close < ema_50:
            return self._sell(0.3, "EMAs alignées baissières", ema_spread=ema_spread)

        return self._hold(f"EMA neutre (spread: {ema_spread:.3f}%)")
