"""
V5: Stratégie Ichimoku Cloud — L'indicateur roi pour crypto.

Signaux:
- BUY: TK cross haussier AU-DESSUS du cloud + prix au-dessus du cloud
- SELL: TK cross baissier EN-DESSOUS du cloud + prix en-dessous du cloud
- Confirmation: épaisseur du cloud (cloud fin = signal plus fort)

L'Ichimoku donne en un seul coup d'œil:
1. Direction de la tendance (position vs cloud)
2. Momentum (Tenkan vs Kijun)
3. Support/Résistance dynamique (le cloud lui-même)
"""
import pandas as pd
from strategies.base import Strategy, Signal, SignalType


class IchimokuCloud(Strategy):
    name = "ichimoku"

    def analyze(self, df: pd.DataFrame, symbol: str) -> Signal:
        if df is None or len(df) < 60:
            return self._hold("Pas assez de données pour Ichimoku")

        last = df.iloc[-1]
        prev = df.iloc[-2]

        # Composants Ichimoku
        tenkan = last.get("ichimoku_tenkan")
        kijun = last.get("ichimoku_kijun")
        above_cloud = last.get("ichimoku_above_cloud")
        below_cloud = last.get("ichimoku_below_cloud")
        in_cloud = last.get("ichimoku_in_cloud")
        tk_cross_up = last.get("ichimoku_tk_cross_up")
        tk_cross_down = last.get("ichimoku_tk_cross_down")
        cloud_thickness = last.get("ichimoku_cloud_thickness", 0)
        cloud_top = last.get("ichimoku_cloud_top")
        cloud_bottom = last.get("ichimoku_cloud_bottom")
        close = last.get("close")

        if pd.isna(tenkan) or pd.isna(kijun) or pd.isna(cloud_top):
            return self._hold("Ichimoku non calculé")

        # ═══════════════════════════════════════════════
        # SIGNAL BUY : TK cross up + au-dessus du cloud
        # ═══════════════════════════════════════════════
        if tk_cross_up and above_cloud:
            # Signal fort: cross au-dessus du cloud
            conf = 0.70

            # Cloud fin = moins de résistance → meilleur signal
            if cloud_thickness < 0.01:
                conf += 0.10

            # Volume confirme
            vol_ratio = last.get("volume_ratio", 1)
            if not pd.isna(vol_ratio) and vol_ratio > 1.5:
                conf += 0.10

            # ADX confirme la tendance
            adx = last.get("adx", 0)
            if not pd.isna(adx) and adx > 25:
                conf += 0.05

            return self._buy(conf, f"TK cross UP au-dessus du cloud (épaisseur: {cloud_thickness:.3f})",
                             cloud_thickness=cloud_thickness)

        # TK cross up DANS le cloud — signal faible mais potentiel breakout
        if tk_cross_up and in_cloud:
            # Le prix est dans le cloud, momentum haussier commence
            conf = 0.45
            # Si proche du haut du cloud → potentiel breakout
            if cloud_top and close:
                dist_to_top = (cloud_top - close) / close
                if dist_to_top < 0.005:  # < 0.5% du cloud top
                    conf += 0.15

            return self._buy(conf, "TK cross UP dans le cloud — potentiel breakout")

        # Prix au-dessus du cloud + Tenkan > Kijun (trend continuation)
        if above_cloud and tenkan > kijun:
            # Pas de cross mais trend forte
            prev_above = prev.get("ichimoku_above_cloud")
            prev_tenkan = prev.get("ichimoku_tenkan", 0)
            prev_kijun = prev.get("ichimoku_kijun", 0)

            # Momentum accélère (écart TK s'élargit)
            tk_diff_now = (tenkan - kijun) / close if close else 0
            tk_diff_prev = (prev_tenkan - prev_kijun) / close if close else 0

            if tk_diff_now > tk_diff_prev and tk_diff_now > 0.002:
                conf = 0.50
                adx = last.get("adx", 0)
                if not pd.isna(adx) and adx > 30:
                    conf += 0.10
                return self._buy(conf, "Trend continuation — TK diverge au-dessus du cloud")

        # ═══════════════════════════════════════════════
        # SIGNAL SELL : TK cross down + en-dessous du cloud
        # ═══════════════════════════════════════════════
        if tk_cross_down and below_cloud:
            conf = 0.70
            if cloud_thickness < 0.01:
                conf += 0.10
            vol_ratio = last.get("volume_ratio", 1)
            if not pd.isna(vol_ratio) and vol_ratio > 1.5:
                conf += 0.10
            adx = last.get("adx", 0)
            if not pd.isna(adx) and adx > 25:
                conf += 0.05

            return self._sell(conf, f"TK cross DOWN sous le cloud (épaisseur: {cloud_thickness:.3f})",
                              cloud_thickness=cloud_thickness)

        # TK cross down dans le cloud
        if tk_cross_down and in_cloud:
            conf = 0.45
            if cloud_bottom and close:
                dist_to_bottom = (close - cloud_bottom) / close
                if dist_to_bottom < 0.005:
                    conf += 0.15
            return self._sell(conf, "TK cross DOWN dans le cloud — potentiel breakdown")

        # Trend down continuation
        if below_cloud and tenkan < kijun:
            prev_below = prev.get("ichimoku_below_cloud")
            prev_tenkan = prev.get("ichimoku_tenkan", 0)
            prev_kijun = prev.get("ichimoku_kijun", 0)

            tk_diff_now = (kijun - tenkan) / close if close else 0
            tk_diff_prev = (prev_kijun - prev_tenkan) / close if close else 0

            if tk_diff_now > tk_diff_prev and tk_diff_now > 0.002:
                conf = 0.50
                adx = last.get("adx", 0)
                if not pd.isna(adx) and adx > 30:
                    conf += 0.10
                return self._sell(conf, "Trend DOWN continuation — TK diverge sous le cloud")

        return self._hold("Ichimoku: pas de signal clair")
