"""
RSI Mean Reversion Strategy
────────────────────────────
Principe : Les prix tendent à revenir vers leur moyenne.
- Achat quand RSI < 30 (survente)
- Vente quand RSI > 70 (surachat)
- Confirmation avec le Stochastic RSI pour réduire les faux signaux.

Référence : Wilder, J.W. (1978) "New Concepts in Technical Trading Systems"
"""
import pandas as pd
from strategies.base import Strategy, Signal


class RSIReversion(Strategy):
    name = "rsi_reversion"

    # Seuils configurables
    RSI_OVERSOLD = 30
    RSI_OVERBOUGHT = 70
    RSI_EXTREME_OVERSOLD = 20
    RSI_EXTREME_OVERBOUGHT = 80
    STOCH_RSI_OVERSOLD = 0.2
    STOCH_RSI_OVERBOUGHT = 0.8

    def analyze(self, df: pd.DataFrame, symbol: str) -> Signal:
        if df is None or len(df) < 3:
            return self._hold("Données insuffisantes")

        last = df.iloc[-1]
        prev = df.iloc[-2]

        rsi = last.get("rsi_14")
        rsi_prev = prev.get("rsi_14")
        stoch_k = last.get("stoch_rsi_k")
        stoch_d = last.get("stoch_rsi_d")

        if pd.isna(rsi) or pd.isna(stoch_k):
            return self._hold("Indicateurs RSI non disponibles")

        # ── Signal BUY : Survente ──
        if rsi < self.RSI_OVERSOLD:
            confidence = 0.5

            # RSI extrêmement bas → plus de confiance
            if rsi < self.RSI_EXTREME_OVERSOLD:
                confidence += 0.15

            # Stochastic RSI confirme → plus de confiance
            if stoch_k < self.STOCH_RSI_OVERSOLD:
                confidence += 0.15

            # RSI remonte (divergence haussière) → plus de confiance
            if rsi_prev is not None and not pd.isna(rsi_prev) and rsi > rsi_prev:
                confidence += 0.1
                return self._buy(confidence, f"RSI survente ({rsi:.1f}) + rebond détecté",
                                 rsi=rsi, stoch_k=stoch_k)

            return self._buy(confidence, f"RSI en zone de survente ({rsi:.1f})",
                             rsi=rsi, stoch_k=stoch_k)

        # ── Signal SELL / SHORT : Surachat ──
        if rsi > self.RSI_OVERBOUGHT:
            confidence = 0.5

            if rsi > self.RSI_EXTREME_OVERBOUGHT:
                confidence += 0.15

            if stoch_k > self.STOCH_RSI_OVERBOUGHT:
                confidence += 0.15

            # RSI descend (divergence baissière)
            if rsi_prev is not None and not pd.isna(rsi_prev) and rsi < rsi_prev:
                confidence += 0.1

            # V2: RSI > 85 + tendance baissière → SHORT
            ema_50 = last.get("ema_50")
            close = last.get("close")
            if rsi > 85 and not pd.isna(ema_50) and close < ema_50:
                return self._short(confidence + 0.05,
                                   f"RSI extrême ({rsi:.1f}) + sous EMA50 → SHORT",
                                   rsi=rsi, stoch_k=stoch_k)

            if rsi_prev is not None and not pd.isna(rsi_prev) and rsi < rsi_prev:
                return self._sell(confidence, f"RSI surachat ({rsi:.1f}) + retournement",
                                  rsi=rsi, stoch_k=stoch_k)

            return self._sell(confidence, f"RSI en zone de surachat ({rsi:.1f})",
                              rsi=rsi, stoch_k=stoch_k)

        return self._hold(f"RSI neutre ({rsi:.1f})")
