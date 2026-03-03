"""
Trend EMA 50/200 Strategy (Golden/Death Cross)
────────────────────────────────────────────────
Strategie de tendance long-terme qui capte les gros mouvements.

- BUY quand EMA 50 croise au-dessus de EMA 200 (Golden Cross)
  ou quand le prix est au-dessus des deux EMAs alignees.
- SELL quand EMA 50 croise en-dessous de EMA 200 (Death Cross)
  ou quand le prix est en-dessous des deux EMAs alignees.

Avantage: filtre le bruit, capte les tendances de fond.
Limitation: lent a reagir aux retournements.
"""
import pandas as pd
from strategies.base import Strategy, Signal


class TrendEMA50_200(Strategy):
    name = "trend_ema50_200"

    def analyze(self, df: pd.DataFrame, symbol: str) -> Signal:
        if df is None or len(df) < 5:
            return self._hold("Donnees insuffisantes")

        last = df.iloc[-1]
        prev = df.iloc[-2]

        ema_50 = last.get("ema_50")
        ema_200 = last.get("ema_200")
        ema_50_prev = prev.get("ema_50")
        ema_200_prev = prev.get("ema_200")
        close = last.get("close")
        adx = last.get("adx", 0)
        atr = last.get("atr_14", 0)
        rsi = last.get("rsi_14", 50)

        if any(pd.isna(v) for v in [ema_50, ema_200, ema_50_prev, ema_200_prev, close]):
            return self._hold("EMA 50/200 non disponibles (besoin de plus de donnees)")

        # Distance entre EMA 50 et 200 (mesure la force de la tendance)
        ema_spread = (ema_50 - ema_200) / ema_200 * 100

        # Detecter les croisements
        golden_cross = ema_50_prev <= ema_200_prev and ema_50 > ema_200
        death_cross = ema_50_prev >= ema_200_prev and ema_50 < ema_200

        # Prix par rapport aux EMAs
        price_above_both = close > ema_50 and close > ema_200
        price_below_both = close < ema_50 and close < ema_200
        ema_bullish = ema_50 > ema_200
        ema_bearish = ema_50 < ema_200

        # ── Golden Cross (signal fort) ──
        if golden_cross:
            confidence = 0.65

            if not pd.isna(adx) and adx > 25:
                confidence += 0.15  # Tendance forte

            if price_above_both:
                confidence += 0.10  # Prix confirme

            return self._buy(
                confidence,
                f"GOLDEN CROSS EMA 50/200 (spread: {ema_spread:+.2f}%)",
                ema_spread=ema_spread,
            )

        # ── Death Cross (signal fort) ──
        if death_cross:
            confidence = 0.65

            if not pd.isna(adx) and adx > 25:
                confidence += 0.15

            if price_below_both:
                confidence += 0.10

            return self._sell(
                confidence,
                f"DEATH CROSS EMA 50/200 (spread: {ema_spread:+.2f}%)",
                ema_spread=ema_spread,
            )

        # ── Tendance haussiere confirmee (pas de croisement mais alignement) ──
        if ema_bullish and price_above_both:
            confidence = 0.40

            # Tendance qui s'accelere (spread grandissant)
            prev_spread = (ema_50_prev - ema_200_prev) / ema_200_prev * 100
            if ema_spread > prev_spread:
                confidence += 0.10

            # ADX fort = tendance solide
            if not pd.isna(adx) and adx > 25:
                confidence += 0.10

            # RSI pas en surachat (encore de la marge pour monter)
            if not pd.isna(rsi) and rsi < 65:
                confidence += 0.05

            # Spread significatif = tendance bien etablie
            if ema_spread > 1.0:
                confidence += 0.05

            return self._buy(
                confidence,
                f"Tendance haussiere EMA 50>200 (spread: {ema_spread:+.2f}%)",
                ema_spread=ema_spread,
            )

        # ── Tendance baissiere confirmee ──
        if ema_bearish and price_below_both:
            confidence = 0.40

            prev_spread = (ema_50_prev - ema_200_prev) / ema_200_prev * 100
            if ema_spread < prev_spread:
                confidence += 0.10

            if not pd.isna(adx) and adx > 25:
                confidence += 0.10

            if not pd.isna(rsi) and rsi > 35:
                confidence += 0.05

            if abs(ema_spread) > 1.0:
                confidence += 0.05

            return self._sell(
                confidence,
                f"Tendance baissiere EMA 50<200 (spread: {ema_spread:+.2f}%)",
                ema_spread=ema_spread,
            )

        return self._hold(f"EMA 50/200 neutre (spread: {ema_spread:+.2f}%)")
