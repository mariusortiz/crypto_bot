"""
V5: Stratégie Support/Résistance Breakout.

Signaux:
- BUY: Prix casse une résistance avec volume + momentum
- SELL: Prix casse un support avec volume
- Rebond sur support (buy) / rejet de résistance (sell)

Les niveaux S/R sont les vrais "murs" du marché — quand ils cassent,
le mouvement est souvent violent et durable.
"""
import pandas as pd
import numpy as np
import config
from strategies.base import Strategy, Signal, SignalType


class SRBreakout(Strategy):
    name = "sr_breakout"

    def analyze(self, df: pd.DataFrame, symbol: str) -> Signal:
        if df is None or len(df) < 50:
            return self._hold("Pas assez de données pour S/R")

        last = df.iloc[-1]
        prev = df.iloc[-2]
        close = last.get("close")
        prev_close = prev.get("close")
        high = last.get("high")
        low = last.get("low")

        nearest_res = last.get("nearest_resistance")
        nearest_sup = last.get("nearest_support")
        res_dist = last.get("sr_resistance_distance")
        sup_dist = last.get("sr_support_distance")

        if close is None or pd.isna(close):
            return self._hold("Pas de prix")

        vol_ratio = last.get("volume_ratio", 1)
        if pd.isna(vol_ratio):
            vol_ratio = 1.0

        adx = last.get("adx", 0)
        if pd.isna(adx):
            adx = 0

        momentum = last.get("momentum_10", 0)
        if pd.isna(momentum):
            momentum = 0

        # ═══════════════════════════════════════════════
        # BREAKOUT RESISTANCE — BUY
        # ═══════════════════════════════════════════════
        if not pd.isna(nearest_res) and prev_close is not None:
            prev_res_dist = prev.get("sr_resistance_distance")

            # Le prix vient de passer AU-DESSUS de la résistance
            if close > nearest_res and prev_close <= nearest_res:
                conf = 0.55

                # Volume spike confirme le breakout
                if vol_ratio > 1.8:
                    conf += 0.15
                elif vol_ratio > 1.3:
                    conf += 0.08

                # Momentum positif
                if momentum > 1.0:
                    conf += 0.10
                elif momentum > 0.5:
                    conf += 0.05

                # ADX fort = trend derrière le breakout
                if adx > 25:
                    conf += 0.08

                # Close bien au-dessus de la résistance (pas juste une mèche)
                breakout_strength = (close - nearest_res) / nearest_res
                if breakout_strength > 0.005:
                    conf += 0.05

                return self._buy(conf, f"BREAKOUT résistance ${nearest_res:.2f} (vol: {vol_ratio:.1f}x)",
                                 resistance_level=nearest_res, breakout_strength=breakout_strength)

            # Prix proche de la résistance et rejeté → potentiel short/sell
            if not pd.isna(res_dist) and res_dist < 0.003:
                # Mèche haute mais close en-dessous = rejet
                if high > nearest_res * 0.998 and close < nearest_res:
                    conf = 0.45
                    if vol_ratio > 1.3:
                        conf += 0.10
                    return self._sell(conf, f"REJET résistance ${nearest_res:.2f}")

        # ═══════════════════════════════════════════════
        # BREAKDOWN SUPPORT — SELL
        # ═══════════════════════════════════════════════
        if not pd.isna(nearest_sup) and prev_close is not None:
            # Le prix vient de passer EN-DESSOUS du support
            if close < nearest_sup and prev_close >= nearest_sup:
                conf = 0.55

                if vol_ratio > 1.8:
                    conf += 0.15
                elif vol_ratio > 1.3:
                    conf += 0.08

                if momentum < -1.0:
                    conf += 0.10
                elif momentum < -0.5:
                    conf += 0.05

                if adx > 25:
                    conf += 0.08

                breakdown_strength = (nearest_sup - close) / nearest_sup
                if breakdown_strength > 0.005:
                    conf += 0.05

                return self._sell(conf, f"BREAKDOWN support ${nearest_sup:.2f} (vol: {vol_ratio:.1f}x)",
                                  support_level=nearest_sup, breakdown_strength=breakdown_strength)

            # Prix rebondit sur le support → BUY
            if not pd.isna(sup_dist) and sup_dist < 0.003:
                # Mèche basse mais close au-dessus = rebond
                if low < nearest_sup * 1.002 and close > nearest_sup:
                    conf = 0.45

                    # Rebond avec volume = plus de conviction
                    if vol_ratio > 1.3:
                        conf += 0.10

                    # RSI survendu confirme le rebond
                    rsi = last.get("rsi_14", 50)
                    if not pd.isna(rsi) and rsi < 35:
                        conf += 0.10

                    return self._buy(conf, f"REBOND support ${nearest_sup:.2f} (RSI: {rsi:.0f})")

        # ═══════════════════════════════════════════════
        # APPROCHE D'UN NIVEAU — signal préparatoire
        # ═══════════════════════════════════════════════
        if not pd.isna(res_dist) and res_dist < 0.008 and momentum > 0.5 and vol_ratio > 1.2:
            # S'approche de la résistance avec momentum — potentiel breakout
            return self._buy(0.35, f"Approche résistance ${nearest_res:.2f} — potentiel breakout")

        if not pd.isna(sup_dist) and sup_dist < 0.008 and momentum < -0.5 and vol_ratio > 1.2:
            return self._sell(0.35, f"Approche support ${nearest_sup:.2f} — potentiel breakdown")

        return self._hold("S/R: pas de signal")
