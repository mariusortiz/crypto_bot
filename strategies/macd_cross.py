"""
MACD Crossover Strategy
────────────────────────
Principe : Le croisement de la ligne MACD et de la ligne signal
indique un changement de momentum.
- BUY quand MACD croise au-dessus de la signal line
- SELL quand MACD croise en-dessous de la signal line
- Confirmation avec l'histogramme et l'ADX.

Référence : Appel, G. (2005) "Technical Analysis: Power Tools for Active Investors"
"""
import pandas as pd
from strategies.base import Strategy, Signal


class MACDCross(Strategy):
    name = "macd_cross"

    ADX_TREND_THRESHOLD = 20  # ADX > 20 = tendance confirmée

    def analyze(self, df: pd.DataFrame, symbol: str) -> Signal:
        if df is None or len(df) < 3:
            return self._hold("Données insuffisantes")

        last = df.iloc[-1]
        prev = df.iloc[-2]
        prev2 = df.iloc[-3]

        macd = last.get("macd")
        macd_signal = last.get("macd_signal")
        histogram = last.get("macd_histogram")
        macd_prev = prev.get("macd")
        signal_prev = prev.get("macd_signal")
        hist_prev = prev.get("macd_histogram")
        hist_prev2 = prev2.get("macd_histogram")
        adx = last.get("adx", 0)

        if pd.isna(macd) or pd.isna(macd_signal) or pd.isna(macd_prev):
            return self._hold("Indicateurs MACD non disponibles")

        # Détecter le croisement
        cross_up = macd_prev <= signal_prev and macd > macd_signal
        cross_down = macd_prev >= signal_prev and macd < macd_signal

        # Détecter l'accélération de l'histogramme
        hist_accelerating_up = (
            not pd.isna(hist_prev) and not pd.isna(hist_prev2)
            and histogram > hist_prev > hist_prev2
        )
        hist_accelerating_down = (
            not pd.isna(hist_prev) and not pd.isna(hist_prev2)
            and histogram < hist_prev < hist_prev2
        )

        # ── Signal BUY ──
        if cross_up:
            confidence = 0.55

            # ADX confirme une tendance → plus de confiance
            if not pd.isna(adx) and adx > self.ADX_TREND_THRESHOLD:
                confidence += 0.15

            # Histogramme accélère → momentum fort
            if hist_accelerating_up:
                confidence += 0.1

            # MACD croise au-dessus de zéro → signal plus fort
            if macd > 0:
                confidence += 0.05

            return self._buy(confidence, f"MACD crossover haussier (hist: {histogram:.6f})",
                             macd=macd, histogram=histogram, adx=adx)

        # ── Signal SELL ──
        if cross_down:
            confidence = 0.55

            if not pd.isna(adx) and adx > self.ADX_TREND_THRESHOLD:
                confidence += 0.15

            if hist_accelerating_down:
                confidence += 0.1

            if macd < 0:
                confidence += 0.05

            return self._sell(confidence, f"MACD crossover baissier (hist: {histogram:.6f})",
                              macd=macd, histogram=histogram, adx=adx)

        # V2: SHORT — crossover baissier fort avec MACD très négatif
        if cross_down and macd < 0 and not pd.isna(adx) and adx > 30:
            if hist_accelerating_down:
                return self._short(0.70, f"MACD cross baissier fort + ADX {adx:.0f} → SHORT",
                                   macd=macd, histogram=histogram, adx=adx)

        # Pas de croisement mais momentum fort
        if hist_accelerating_up and histogram > 0:
            return self._buy(0.4, "MACD momentum haussier en accélération",
                             macd=macd, histogram=histogram)

        if hist_accelerating_down and histogram < 0:
            return self._sell(0.4, "MACD momentum baissier en accélération",
                              macd=macd, histogram=histogram)

        return self._hold(f"MACD neutre (hist: {histogram:.6f})" if not pd.isna(histogram) else "MACD neutre")
