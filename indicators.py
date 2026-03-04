"""
Module d'indicateurs techniques V5.
Refonte: Ichimoku Cloud, Support/Résistance, Force Relative vs BTC.
Garde les classiques (RSI, MACD, EMA, BB, ATR) mais optimisés pour 1h.
"""
import pandas as pd
import numpy as np
import ta
import config


def compute_all_indicators(df: pd.DataFrame) -> pd.DataFrame:
    """
    Calcule tous les indicateurs techniques sur un DataFrame OHLCV.
    Le DataFrame doit avoir les colonnes: open, high, low, close, volume.
    """
    if df is None or len(df) < 30:
        return df

    df = df.copy()

    # ── RSI (7 pour crypto intraday — plus réactif que 14)
    df["rsi_14"] = ta.momentum.RSIIndicator(df["close"], window=14).rsi()
    df["rsi_7"] = ta.momentum.RSIIndicator(df["close"], window=7).rsi()

    # ── MACD (paramètres plus courts pour crypto : 8/17/9)
    macd = ta.trend.MACD(df["close"], window_slow=17, window_fast=8, window_sign=9)
    df["macd"] = macd.macd()
    df["macd_signal"] = macd.macd_signal()
    df["macd_histogram"] = macd.macd_diff()

    # ── Bollinger Bands
    bb = ta.volatility.BollingerBands(df["close"], window=20, window_dev=2)
    df["bb_upper"] = bb.bollinger_hband()
    df["bb_middle"] = bb.bollinger_mavg()
    df["bb_lower"] = bb.bollinger_lband()
    df["bb_width"] = bb.bollinger_wband()
    df["bb_pct"] = bb.bollinger_pband()

    # ── EMA
    df["ema_9"] = ta.trend.EMAIndicator(df["close"], window=9).ema_indicator()
    df["ema_21"] = ta.trend.EMAIndicator(df["close"], window=21).ema_indicator()
    df["ema_50"] = ta.trend.EMAIndicator(df["close"], window=50).ema_indicator()
    if len(df) >= 200:
        df["ema_200"] = ta.trend.EMAIndicator(df["close"], window=200).ema_indicator()
    else:
        df["ema_200"] = np.nan

    # ── Volume
    df["volume_sma_20"] = df["volume"].rolling(window=20).mean()
    df["volume_ratio"] = df["volume"] / df["volume_sma_20"]

    # ── ATR
    df["atr_14"] = ta.volatility.AverageTrueRange(
        df["high"], df["low"], df["close"], window=14
    ).average_true_range()

    # ── Stochastic RSI
    stoch_rsi = ta.momentum.StochRSIIndicator(df["close"], window=14, smooth1=3, smooth2=3)
    df["stoch_rsi_k"] = stoch_rsi.stochrsi_k()
    df["stoch_rsi_d"] = stoch_rsi.stochrsi_d()

    # ── ADX
    adx = ta.trend.ADXIndicator(df["high"], df["low"], df["close"], window=14)
    df["adx"] = adx.adx()
    df["adx_pos"] = adx.adx_pos()
    df["adx_neg"] = adx.adx_neg()

    # ── OBV
    df["obv"] = ta.volume.OnBalanceVolumeIndicator(df["close"], df["volume"]).on_balance_volume()

    # ── Momentum
    df["momentum_10"] = df["close"].pct_change(periods=10) * 100

    # ── V5: ICHIMOKU CLOUD
    df = compute_ichimoku(df)

    # ── V5: SUPPORT / RÉSISTANCE
    df = compute_support_resistance(df)

    # ── VWAP
    df = compute_vwap(df)

    # ── Cleanup
    df = df.replace([np.inf, -np.inf], np.nan)

    return df


def compute_ichimoku(df: pd.DataFrame) -> pd.DataFrame:
    """
    V5: Ichimoku Cloud — l'indicateur roi pour crypto.
    Fournit: trend direction, support/résistance (cloud), momentum (Tenkan/Kijun).

    Composants:
    - Tenkan-sen (9): ligne de conversion — momentum court terme
    - Kijun-sen (26): ligne de base — momentum moyen terme
    - Senkou Span A: moyenne Tenkan+Kijun projetée 26 périodes → bord du cloud
    - Senkou Span B: milieu du range 52 périodes projeté 26 → bord du cloud
    - Chikou Span: close décalé de -26 → confirmation
    """
    tenkan = config.ICHIMOKU_TENKAN
    kijun = config.ICHIMOKU_KIJUN
    senkou_b = config.ICHIMOKU_SENKOU_B

    # Tenkan-sen
    high_tenkan = df["high"].rolling(window=tenkan).max()
    low_tenkan = df["low"].rolling(window=tenkan).min()
    df["ichimoku_tenkan"] = (high_tenkan + low_tenkan) / 2

    # Kijun-sen
    high_kijun = df["high"].rolling(window=kijun).max()
    low_kijun = df["low"].rolling(window=kijun).min()
    df["ichimoku_kijun"] = (high_kijun + low_kijun) / 2

    # Senkou Span A (projeté 26 périodes dans le futur — ici on ne projette pas, on garde actuel)
    df["ichimoku_senkou_a"] = ((df["ichimoku_tenkan"] + df["ichimoku_kijun"]) / 2).shift(kijun)

    # Senkou Span B
    high_senkou = df["high"].rolling(window=senkou_b).max()
    low_senkou = df["low"].rolling(window=senkou_b).min()
    df["ichimoku_senkou_b"] = ((high_senkou + low_senkou) / 2).shift(kijun)

    # Cloud top et bottom
    df["ichimoku_cloud_top"] = df[["ichimoku_senkou_a", "ichimoku_senkou_b"]].max(axis=1)
    df["ichimoku_cloud_bottom"] = df[["ichimoku_senkou_a", "ichimoku_senkou_b"]].min(axis=1)

    # Chikou Span (close décalé de -26)
    df["ichimoku_chikou"] = df["close"].shift(-kijun)

    # Signaux dérivés
    df["ichimoku_above_cloud"] = df["close"] > df["ichimoku_cloud_top"]
    df["ichimoku_below_cloud"] = df["close"] < df["ichimoku_cloud_bottom"]
    df["ichimoku_in_cloud"] = ~df["ichimoku_above_cloud"] & ~df["ichimoku_below_cloud"]

    # TK Cross (Tenkan croise Kijun)
    df["ichimoku_tk_diff"] = df["ichimoku_tenkan"] - df["ichimoku_kijun"]
    df["ichimoku_tk_cross_up"] = (df["ichimoku_tk_diff"] > 0) & (df["ichimoku_tk_diff"].shift(1) <= 0)
    df["ichimoku_tk_cross_down"] = (df["ichimoku_tk_diff"] < 0) & (df["ichimoku_tk_diff"].shift(1) >= 0)

    # Cloud épaisseur (force du support/résistance)
    df["ichimoku_cloud_thickness"] = abs(df["ichimoku_senkou_a"] - df["ichimoku_senkou_b"]) / df["close"]

    return df


def compute_support_resistance(df: pd.DataFrame) -> pd.DataFrame:
    """
    V5: Détecte les niveaux de Support et Résistance via swing highs/lows.
    Un swing high = high > high des N candles avant et après.
    Un swing low = low < low des N candles avant et après.
    """
    lookback = min(config.SR_LOOKBACK_CANDLES, len(df) - 1)
    if lookback < 20:
        df["nearest_support"] = np.nan
        df["nearest_resistance"] = np.nan
        df["sr_support_distance"] = np.nan
        df["sr_resistance_distance"] = np.nan
        return df

    swing_window = 5  # Fenêtre pour détecter les pivots

    # Détecter swing highs et lows
    swing_highs = []
    swing_lows = []

    highs = df["high"].values
    lows = df["low"].values
    closes = df["close"].values

    for i in range(swing_window, len(df) - swing_window):
        # Swing high: le high est le plus haut des 2*swing_window+1 candles
        if highs[i] == max(highs[i - swing_window:i + swing_window + 1]):
            swing_highs.append((i, highs[i]))
        # Swing low: le low est le plus bas
        if lows[i] == min(lows[i - swing_window:i + swing_window + 1]):
            swing_lows.append((i, lows[i]))

    # Regrouper les niveaux proches (cluster)
    threshold = config.SR_TOUCH_THRESHOLD
    resistance_levels = _cluster_levels([p for _, p in swing_highs[-30:]], threshold)
    support_levels = _cluster_levels([p for _, p in swing_lows[-30:]], threshold)

    # Calculer le S/R le plus proche pour chaque candle
    nearest_sup = np.full(len(df), np.nan)
    nearest_res = np.full(len(df), np.nan)
    sup_dist = np.full(len(df), np.nan)
    res_dist = np.full(len(df), np.nan)

    for i in range(lookback, len(df)):
        price = closes[i]

        # Support le plus proche en-dessous
        sups_below = [s for s in support_levels if s < price]
        if sups_below:
            nearest = max(sups_below)
            nearest_sup[i] = nearest
            sup_dist[i] = (price - nearest) / price

        # Résistance la plus proche au-dessus
        res_above = [r for r in resistance_levels if r > price]
        if res_above:
            nearest = min(res_above)
            nearest_res[i] = nearest
            res_dist[i] = (nearest - price) / price

    df["nearest_support"] = nearest_sup
    df["nearest_resistance"] = nearest_res
    df["sr_support_distance"] = sup_dist
    df["sr_resistance_distance"] = res_dist

    return df


def _cluster_levels(prices: list[float], threshold: float) -> list[float]:
    """Regroupe les prix proches en niveaux moyens."""
    if not prices:
        return []

    prices = sorted(prices)
    clusters = []
    current_cluster = [prices[0]]

    for p in prices[1:]:
        if (p - current_cluster[-1]) / current_cluster[-1] <= threshold:
            current_cluster.append(p)
        else:
            clusters.append(sum(current_cluster) / len(current_cluster))
            current_cluster = [p]

    clusters.append(sum(current_cluster) / len(current_cluster))
    return clusters


def compute_relative_strength(df_alt: pd.DataFrame, df_btc: pd.DataFrame) -> pd.Series:
    """
    V5: Calcule la force relative d'un altcoin vs BTC.
    RS = performance_alt / performance_btc sur N périodes.
    RS > 1 = l'alt surperforme BTC.
    """
    lookback = config.RS_LOOKBACK_PERIODS

    if df_alt is None or df_btc is None or len(df_alt) < lookback or len(df_btc) < lookback:
        return pd.Series(np.nan, index=df_alt.index if df_alt is not None else [])

    # Aligner les index
    common_idx = df_alt.index.intersection(df_btc.index)
    if len(common_idx) < lookback:
        return pd.Series(np.nan, index=df_alt.index)

    alt_close = df_alt.loc[common_idx, "close"]
    btc_close = df_btc.loc[common_idx, "close"]

    # Performance relative sur lookback
    alt_perf = alt_close.pct_change(periods=lookback)
    btc_perf = btc_close.pct_change(periods=lookback)

    # RS ratio: (1 + alt_perf) / (1 + btc_perf)
    rs = (1 + alt_perf) / (1 + btc_perf)

    # Réindexer sur l'index original
    result = pd.Series(np.nan, index=df_alt.index)
    result.loc[common_idx] = rs
    return result


def compute_vwap(df: pd.DataFrame) -> pd.DataFrame:
    """VWAP (Volume Weighted Average Price) — rolling 50 périodes."""
    if df is None or len(df) < 5:
        return df

    df = df.copy()
    typical_price = (df["high"] + df["low"] + df["close"]) / 3

    window = min(50, len(df))
    cum_tp_vol = (typical_price * df["volume"]).rolling(window=window).sum()
    cum_vol = df["volume"].rolling(window=window).sum()

    df["vwap"] = cum_tp_vol / cum_vol
    df["vwap_distance"] = (df["close"] - df["vwap"]) / df["vwap"]

    df = df.replace([np.inf, -np.inf], np.nan)
    return df


def get_trend_direction(df: pd.DataFrame) -> str:
    """Retourne 'bullish', 'bearish', ou 'neutral' — V5: utilise Ichimoku + EMA."""
    if df is None or len(df) < 2:
        return "neutral"

    last = df.iloc[-1]

    # V5: priorité à Ichimoku
    above_cloud = last.get("ichimoku_above_cloud")
    below_cloud = last.get("ichimoku_below_cloud")
    if above_cloud is True:
        return "bullish"
    if below_cloud is True:
        return "bearish"

    # Fallback: EMA + ADX
    ema_9 = last.get("ema_9")
    ema_21 = last.get("ema_21")
    adx = last.get("adx", 0)

    if pd.isna(ema_9) or pd.isna(ema_21):
        return "neutral"
    if adx < 20:
        return "neutral"
    if ema_9 > ema_21:
        return "bullish"
    elif ema_9 < ema_21:
        return "bearish"
    return "neutral"


def get_volatility_state(df: pd.DataFrame) -> str:
    """Retourne 'low', 'normal', 'high' selon Bollinger width."""
    if df is None or len(df) < 2:
        return "normal"

    last = df.iloc[-1]
    bb_width = last.get("bb_width", 0)
    if pd.isna(bb_width):
        return "normal"

    bb_widths = df["bb_width"].dropna()
    if len(bb_widths) < 10:
        return "normal"

    percentile = (bb_widths < bb_width).sum() / len(bb_widths)
    if percentile < 0.2:
        return "low"
    elif percentile > 0.8:
        return "high"
    return "normal"
