"""
Module d'indicateurs techniques V3.
Utilise la librairie 'ta' pour calculer tous les indicateurs nécessaires
aux stratégies du bot. Ajout du VWAP en V3.
"""
import pandas as pd
import numpy as np
import ta


def compute_all_indicators(df: pd.DataFrame) -> pd.DataFrame:
    """
    Calcule tous les indicateurs techniques sur un DataFrame OHLCV.
    Le DataFrame doit avoir les colonnes: open, high, low, close, volume.
    """
    if df is None or len(df) < 30:
        return df

    df = df.copy()

    # ── RSI
    df["rsi_14"] = ta.momentum.RSIIndicator(df["close"], window=14).rsi()
    df["rsi_7"] = ta.momentum.RSIIndicator(df["close"], window=7).rsi()

    # ── MACD
    macd = ta.trend.MACD(df["close"], window_slow=26, window_fast=12, window_sign=9)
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
    df["ema_200"] = ta.trend.EMAIndicator(df["close"], window=200).ema_indicator()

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

    # ── Cleanup
    df = df.replace([np.inf, -np.inf], np.nan)

    return df


def compute_vwap(df: pd.DataFrame) -> pd.DataFrame:
    """
    V3: VWAP (Volume Weighted Average Price).
    Niveau de référence institutionnel : au-dessus = force, en-dessous = faiblesse.
    Rolling VWAP sur 50 périodes (pas de "session" fixe en crypto).
    """
    if df is None or len(df) < 5:
        return df

    df = df.copy()
    typical_price = (df["high"] + df["low"] + df["close"]) / 3

    window = min(50, len(df))
    cum_tp_vol = (typical_price * df["volume"]).rolling(window=window).sum()
    cum_vol = df["volume"].rolling(window=window).sum()

    df["vwap"] = cum_tp_vol / cum_vol
    df["vwap_distance"] = (df["close"] - df["vwap"]) / df["vwap"]

    # Bandes VWAP (±1 écart-type)
    squared_diff = ((typical_price - df["vwap"]) ** 2 * df["volume"]).rolling(window=window).sum()
    vwap_std = np.sqrt(squared_diff / cum_vol)
    df["vwap_upper"] = df["vwap"] + vwap_std
    df["vwap_lower"] = df["vwap"] - vwap_std

    df = df.replace([np.inf, -np.inf], np.nan)
    return df


def get_trend_direction(df: pd.DataFrame) -> str:
    """Retourne 'bullish', 'bearish', ou 'neutral' selon EMAs + ADX."""
    if df is None or len(df) < 2:
        return "neutral"

    last = df.iloc[-1]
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
