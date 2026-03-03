"""
Configuration du bot de trading crypto V2.
Modifier les valeurs ci-dessous selon vos besoins.
"""
import os

# ═══════════════════════════════════════════════════════
# API MEXC — Remplacer par vos clés
# ═══════════════════════════════════════════════════════
MEXC_API_KEY = os.environ.get("MEXC_API_KEY", "YOUR_API_KEY_HERE")
MEXC_SECRET = os.environ.get("MEXC_SECRET", "YOUR_SECRET_HERE")

# ═══════════════════════════════════════════════════════
# MODE DE TRADING
# ═══════════════════════════════════════════════════════
PAPER_TRADING = True  # True = simulation, False = argent réel
INITIAL_BALANCE = 200.0  # Balance initiale en USDT pour le paper trading

# ═══════════════════════════════════════════════════════
# PAIRES DE TRADING (modifiées dynamiquement par le Token Scanner)
# ═══════════════════════════════════════════════════════
TRADING_PAIRS = [
    "BTC/USDT",
    "ETH/USDT",
    "SOL/USDT",
    "XRP/USDT",
    "DOGE/USDT",
    "PEPE/USDT",
    "SUI/USDT",
    "AVAX/USDT",
]
# Paires protégées (jamais retirées par le scanner)
CORE_PAIRS = ["BTC/USDT", "ETH/USDT", "SOL/USDT"]

# ═══════════════════════════════════════════════════════
# TIMEFRAMES
# ═══════════════════════════════════════════════════════
PRIMARY_TIMEFRAME = "5m"
SECONDARY_TIMEFRAME = "15m"
CANDLE_LIMIT = 250  # Augmenté (was 100) — nécessaire pour EMA 200

# ═══════════════════════════════════════════════════════
# RISK MANAGEMENT
# ═══════════════════════════════════════════════════════
MAX_POSITION_PCT = 0.08       # 8% du portfolio max par trade (was 5%)
STOP_LOSS_PCT = 0.018         # -1.8% stop loss (was 2%)
TAKE_PROFIT_PCT = 0.04        # +4% take profit (was 3%) → ratio R:R 1:2.2
TRAILING_STOP_ACTIVATION = 0.02  # Activer à +2% (was 1.5%) — laisser respirer
TRAILING_STOP_PCT = 0.007     # Trail -0.7% (was 1%) — plus serré une fois activé
MAX_CONCURRENT_POSITIONS = 8  # Augmenté pour plus de tokens
MAX_DAILY_LOSS_PCT = 0.05     # -5% → arrêt

# ═══════════════════════════════════════════════════════
# FUTURES & SHORT
# ═══════════════════════════════════════════════════════
ENABLE_FUTURES = False        # True = active les shorts via MEXC futures
MAX_LEVERAGE = 2.0            # Levier max (conservateur)
SHORT_CONFIDENCE_THRESHOLD = 0.70  # Confiance plus élevée requise pour shorter
MAX_SHORT_POSITIONS = 2       # Max shorts simultanés

# ═══════════════════════════════════════════════════════
# FILTRES DE TOKENS
# ═══════════════════════════════════════════════════════
MIN_24H_VOLUME_USDT = 1_000_000
MAX_SPREAD_PCT = 0.005

# ═══════════════════════════════════════════════════════
# TOKEN DISCOVERY
# ═══════════════════════════════════════════════════════
TOKEN_DISCOVERY_ENABLED = True
DISCOVERY_INTERVAL_HOURS = 4       # Scan toutes les 4h
DISCOVERY_MIN_SCORE = 0.55         # Score minimum pour ajouter un token
DISCOVERY_TOP_N = 5                # Max tokens à ajouter par scan
DISCOVERY_MAX_TOTAL_PAIRS = 15     # Max paires totales à trader
DISCOVERY_REMOVE_UNDERPERFORMERS = True
UNDERPERFORMER_MIN_TRADES = 5      # Trades minimum avant évaluation
UNDERPERFORMER_THRESHOLD_PNL = -0.02  # Retirer si P&L moyen < -2%

# ═══════════════════════════════════════════════════════
# MARKET REGIME DETECTION
# ═══════════════════════════════════════════════════════
REGIME_ADX_TREND_THRESHOLD = 25    # ADX > 25 = tendance
REGIME_ADX_WEAK_THRESHOLD = 20     # ADX < 20 = range
REGIME_ATR_HIGH_PERCENTILE = 0.75  # ATR > 75e percentile = haute volatilité
REGIME_HIGH_VOL_SIZE_MULT = 0.6    # Réduire position à 60% en haute vol
REGIME_ENABLE_SHORTS_BEAR = True   # Shorter en bear market

# Boost par régime (multiplicateur sur la confiance)
REGIME_STRATEGY_BOOST = {
    "bull": {"ema_cross": 1.3, "macd_cross": 1.2, "volume_momentum": 1.1,
             "rsi_reversion": 0.8, "bollinger_breakout": 1.0, "trend_ema50_200": 1.4},
    "bear": {"rsi_reversion": 1.2, "bollinger_breakout": 1.1, "macd_cross": 1.1,
             "ema_cross": 0.7, "volume_momentum": 0.9, "trend_ema50_200": 1.3},
    "range": {"rsi_reversion": 1.4, "bollinger_breakout": 1.3,
              "ema_cross": 0.6, "macd_cross": 0.7, "volume_momentum": 0.8, "trend_ema50_200": 0.5},
    "high_vol": {"bollinger_breakout": 1.2, "volume_momentum": 1.3,
                 "rsi_reversion": 0.9, "macd_cross": 0.8, "ema_cross": 0.7, "trend_ema50_200": 0.8},
}

# ═══════════════════════════════════════════════════════
# SENTIMENT
# ═══════════════════════════════════════════════════════
SENTIMENT_ENABLED = True
SENTIMENT_CACHE_SECONDS = 3600     # Cache 1h
SENTIMENT_USE_CONTRARIAN = True    # Approche contrarian
# Seuils F&G
SENTIMENT_EXTREME_FEAR = 20        # F&G < 20 → contrarian BUY fort
SENTIMENT_FEAR = 35                # F&G < 35 → contrarian BUY modéré
SENTIMENT_GREED = 65               # F&G > 65 → contrarian SELL modéré
SENTIMENT_EXTREME_GREED = 80       # F&G > 80 → contrarian SELL fort

# ═══════════════════════════════════════════════════════
# STRATÉGIES — Poids initiaux
# ═══════════════════════════════════════════════════════
STRATEGY_WEIGHTS = {
    "rsi_reversion": 1.0,
    "macd_cross": 1.0,
    "bollinger_breakout": 1.0,
    "ema_cross": 1.0,
    "volume_momentum": 1.0,
    "trend_ema50_200": 1.2,  # NEW: poids plus fort — capte les gros moves
}
MIN_CONFIDENCE = 0.50  # Abaissé (was 0.6) — plus de trades déclenchés

# ═══════════════════════════════════════════════════════
# LEARNING MODULE
# ═══════════════════════════════════════════════════════
LEARNING_WINDOW = 50
MIN_TRADES_FOR_LEARNING = 10
WEIGHT_DECAY = 0.95
KELLY_ENABLED = True               # Activer Kelly Criterion pour le sizing
KELLY_FRACTION = 0.5               # Demi-Kelly (conservateur)

# ═══════════════════════════════════════════════════════
# CLAUDE META-STRATEGIST
# ═══════════════════════════════════════════════════════
META_STRATEGIST_ENABLED = True
META_CONFIG_PATH = "meta_config.json"  # Fichier écrit par Claude, lu par le bot

# ═══════════════════════════════════════════════════════
# V3: MULTI-TIMEFRAME CONFIRMATION
# ═══════════════════════════════════════════════════════
MTF_CONFIRMATION_BOOST = 1.20      # Signal aligné avec HTF → +20% confiance
MTF_CONTRADICTION_PENALTY = 0.75   # Signal contre HTF → -25% confiance

# ═══════════════════════════════════════════════════════
# INTERVALLES
# ═══════════════════════════════════════════════════════
TRADING_INTERVAL_SECONDS = 30
DASHBOARD_REFRESH_SECONDS = 60

# ═══════════════════════════════════════════════════════
# FICHIERS
# ═══════════════════════════════════════════════════════
DATABASE_PATH = "trading_bot.db"
DASHBOARD_PATH = "dashboard.html"
LOG_FILE = "trading_bot.log"
