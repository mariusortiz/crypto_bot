"""
Configuration du bot de trading crypto V5.
Refonte complète : timeframe 1h/4h, stratégies à vrai edge.
"""
import os

# ═══════════════════════════════════════════════════════
# API MEXC — Remplacer par vos clés
# ═══════════════════════════════════════════════════════
MEXC_API_KEY = os.environ.get("MEXC_API_KEY", "mx0vglqBHB1ALdcDWd")
MEXC_SECRET = os.environ.get("MEXC_SECRET", "5f06677eb7b24ca491ebd406eca67cfd")

# ═══════════════════════════════════════════════════════
# MODE DE TRADING
# ═══════════════════════════════════════════════════════
PAPER_TRADING = True  # True = simulation, False = argent réel
INITIAL_BALANCE = 200.0  # Balance initiale en USDT pour le paper trading

# ═══════════════════════════════════════════════════════
# PAIRES DE TRADING
# ═══════════════════════════════════════════════════════
TRADING_PAIRS = [
    "BTC/USDT",
    "ETH/USDT",
    "SOL/USDT",
    "XRP/USDT",
    "DOGE/USDT",
    "KAS/USDT",
    "PEPE/USDT",
    "SUI/USDT",
    "AVAX/USDT",
]
CORE_PAIRS = ["BTC/USDT", "ETH/USDT", "SOL/USDT"]

# ═══════════════════════════════════════════════════════
# V5: TIMEFRAMES — 1h primary, 4h confirmation
# ═══════════════════════════════════════════════════════
PRIMARY_TIMEFRAME = "1h"
SECONDARY_TIMEFRAME = "4h"
CANDLE_LIMIT = 300  # ~12.5 jours de données 1h — assez pour Ichimoku (52) et EMA 200

# ═══════════════════════════════════════════════════════
# RISK MANAGEMENT V5
# ═══════════════════════════════════════════════════════
MAX_POSITION_PCT = 0.12       # 12% du portfolio — trades plus concentrés, moins fréquents
STOP_LOSS_PCT = 0.025         # -2.5% SL — adapté au 1h, plus de room que le 5m
TAKE_PROFIT_PCT = 0.08        # +8% TP — R:R 1:3.2, on vise les vrais moves
TRAILING_STOP_ACTIVATION = 0.03   # Trailing à +3%
TRAILING_STOP_PCT = 0.015        # Trail -1.5% par défaut

# Trailing progressif V5 — adapté aux moves plus longs
TRAILING_STAGES = [
    (0.03, 0.015),   # +3% → trail -1.5% (protéger le début)
    (0.05, 0.010),   # +5% → trail -1.0% (serrer)
    (0.07, 0.006),   # +7% → trail -0.6% (lock profit)
]
MAX_CONCURRENT_POSITIONS = 6  # Moins de positions, plus concentrées
MAX_DAILY_LOSS_PCT = 0.05     # -5% → arrêt

# Anti-churning V5 — sur 1h, les candles bougent plus
COOLDOWN_CANDLES = 12         # 12h de cooldown (12 candles 1h)
MIN_HOLDING_CANDLES = 4       # 4h minimum de holding (4 candles 1h)

# ═══════════════════════════════════════════════════════
# FUTURES & SHORT
# ═══════════════════════════════════════════════════════
ENABLE_FUTURES = False
MAX_LEVERAGE = 2.0
SHORT_CONFIDENCE_THRESHOLD = 0.70
MAX_SHORT_POSITIONS = 2

# ═══════════════════════════════════════════════════════
# FILTRES DE TOKENS
# ═══════════════════════════════════════════════════════
MIN_24H_VOLUME_USDT = 1_000_000
MAX_SPREAD_PCT = 0.005

# ═══════════════════════════════════════════════════════
# TOKEN DISCOVERY
# ═══════════════════════════════════════════════════════
TOKEN_DISCOVERY_ENABLED = True
DISCOVERY_INTERVAL_HOURS = 4
DISCOVERY_MIN_SCORE = 0.55
DISCOVERY_TOP_N = 5
DISCOVERY_MAX_TOTAL_PAIRS = 15
DISCOVERY_REMOVE_UNDERPERFORMERS = True
UNDERPERFORMER_MIN_TRADES = 5
UNDERPERFORMER_THRESHOLD_PNL = -0.02

# ═══════════════════════════════════════════════════════
# MARKET REGIME DETECTION
# ═══════════════════════════════════════════════════════
REGIME_ADX_TREND_THRESHOLD = 25
REGIME_ADX_WEAK_THRESHOLD = 20
REGIME_ATR_HIGH_PERCENTILE = 0.75
REGIME_HIGH_VOL_SIZE_MULT = 0.6
REGIME_ENABLE_SHORTS_BEAR = True

REGIME_STRATEGY_BOOST = {
    "bull":    {"ichimoku": 1.3, "sr_breakout": 1.2, "relative_strength": 1.4,
                "trend_ema50_200": 1.3, "volume_momentum": 1.1, "macd_cross": 1.1},
    "bear":    {"ichimoku": 1.2, "sr_breakout": 0.8, "relative_strength": 0.7,
                "trend_ema50_200": 1.2, "volume_momentum": 0.9, "macd_cross": 1.0},
    "range":   {"ichimoku": 0.7, "sr_breakout": 1.4, "relative_strength": 0.8,
                "trend_ema50_200": 0.5, "volume_momentum": 0.8, "macd_cross": 0.7},
    "high_vol": {"ichimoku": 0.9, "sr_breakout": 1.1, "relative_strength": 1.0,
                 "trend_ema50_200": 0.8, "volume_momentum": 1.3, "macd_cross": 0.8},
}

# ═══════════════════════════════════════════════════════
# SENTIMENT
# ═══════════════════════════════════════════════════════
SENTIMENT_ENABLED = True
SENTIMENT_CACHE_SECONDS = 3600
SENTIMENT_USE_CONTRARIAN = True
SENTIMENT_EXTREME_FEAR = 20
SENTIMENT_FEAR = 35
SENTIMENT_GREED = 65
SENTIMENT_EXTREME_GREED = 80

# ═══════════════════════════════════════════════════════
# V5: STRATÉGIES — Nouvelles avec consensus
# ═══════════════════════════════════════════════════════
STRATEGY_WEIGHTS = {
    "ichimoku": 1.3,           # Meilleur indicateur all-in-one crypto
    "sr_breakout": 1.2,        # Support/Résistance — niveaux clés
    "relative_strength": 1.1,  # Force relative vs BTC — rotation sectorielle
    "trend_ema50_200": 1.0,    # Trend long-terme — gardé de V3
    "volume_momentum": 0.9,    # Volume — gardé comme confirmation
    "macd_cross": 0.8,         # MACD — gardé mais poids réduit
}
MIN_CONFIDENCE = 0.60  # Confiance minimum par stratégie
MIN_CONSENSUS_STRATEGIES = 1  # V5.1: les stratégies sont déjà sélectives, pas besoin de consensus strict

# ═══════════════════════════════════════════════════════
# V5: ICHIMOKU PARAMS
# ═══════════════════════════════════════════════════════
ICHIMOKU_TENKAN = 9
ICHIMOKU_KIJUN = 26
ICHIMOKU_SENKOU_B = 52

# ═══════════════════════════════════════════════════════
# V5: SUPPORT/RESISTANCE
# ═══════════════════════════════════════════════════════
SR_LOOKBACK_CANDLES = 100     # Fenêtre pour détecter les niveaux S/R
SR_TOUCH_THRESHOLD = 0.003    # ±0.3% pour considérer un "touch" du niveau
SR_MIN_TOUCHES = 2            # Minimum 2 touches pour valider un niveau
SR_BREAKOUT_CONFIRM_CANDLES = 2  # 2 candles au-dessus/en-dessous pour confirmer

# ═══════════════════════════════════════════════════════
# V5: RELATIVE STRENGTH
# ═══════════════════════════════════════════════════════
RS_LOOKBACK_PERIODS = 24      # 24h de lookback pour la force relative
RS_STRONG_THRESHOLD = 1.5     # Surperformance de 1.5x vs BTC → signal fort
RS_WEAK_THRESHOLD = 0.5       # Sous-performance de 0.5x → éviter

# ═══════════════════════════════════════════════════════
# LEARNING MODULE
# ═══════════════════════════════════════════════════════
LEARNING_WINDOW = 50
MIN_TRADES_FOR_LEARNING = 10
WEIGHT_DECAY = 0.95
KELLY_ENABLED = True
KELLY_FRACTION = 0.5

# ═══════════════════════════════════════════════════════
# CLAUDE META-STRATEGIST
# ═══════════════════════════════════════════════════════
META_STRATEGIST_ENABLED = True
META_CONFIG_PATH = "meta_config.json"

# ═══════════════════════════════════════════════════════
# V5: MULTI-TIMEFRAME CONFIRMATION (1h + 4h)
# ═══════════════════════════════════════════════════════
MTF_CONFIRMATION_BOOST = 1.25     # Signal aligné avec 4h → +25% confiance
MTF_CONTRADICTION_PENALTY = 0.65  # Signal contre 4h → -35% confiance

# ═══════════════════════════════════════════════════════
# FUNDING RATE ARBITRAGE — Market-neutral strategy
# ═══════════════════════════════════════════════════════
FUNDING_ARB_ENABLED = True
FUNDING_ARB_MIN_RATE = 0.00015      # 0.015%/8h min pour entrer (~16.4% APR)
FUNDING_ARB_EXIT_RATE = 0.00005     # 0.005%/8h — fermer si rate tombe en dessous
FUNDING_ARB_MAX_POSITIONS = 3       # Max 3 positions arb simultanées
FUNDING_ARB_POSITION_PCT = 0.15     # 15% du portfolio par position arb
FUNDING_ARB_MAX_PORTFOLIO_PCT = 0.50  # Max 50% du portfolio en arb total
FUNDING_ARB_CHECK_INTERVAL = 300    # Vérifier toutes les 5 minutes
FUNDING_ARB_MIN_VOLUME = 5_000_000  # Volume 24h minimum pour le contrat perp
FUNDING_ARB_MAX_DAYS_BREAKEVEN = 7  # Breakeven max en jours (sinon skip)

# ═══════════════════════════════════════════════════════
# DATA CACHE — Cache local pour accélérer les backtests
# ═══════════════════════════════════════════════════════
DATA_CACHE_ENABLED = True
DATA_CACHE_PATH = "data_cache.db"
DATA_CACHE_OHLCV_TTL = 3600        # 1h TTL pour données OHLCV récentes

# ═══════════════════════════════════════════════════════
# OPTUNA OPTIMIZER
# ═══════════════════════════════════════════════════════
OPTUNA_ENABLED = True
OPTUNA_BEST_PARAMS_PATH = "best_params.json"

# ═══════════════════════════════════════════════════════
# INTERVALLES
# ═══════════════════════════════════════════════════════
TRADING_INTERVAL_SECONDS = 300  # Check toutes les 5min (suffisant en 1h)
DASHBOARD_REFRESH_SECONDS = 60

# ═══════════════════════════════════════════════════════
# FICHIERS
# ═══════════════════════════════════════════════════════
DATABASE_PATH = "trading_bot.db"
DASHBOARD_PATH = "dashboard.html"
LOG_FILE = "trading_bot.log"
