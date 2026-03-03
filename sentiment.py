"""
Sentiment Engine — Intègre les données de sentiment externe.
Utilise le Fear & Greed Index (alternative.me) comme signal contrarian.

Approche contrarian (prouvée empiriquement) :
- Quand tout le monde a peur → C'est souvent le moment d'acheter
- Quand tout le monde est euphorique → C'est souvent le moment de vendre

Référence : Buffett — "Be fearful when others are greedy, greedy when others are fearful."
"""
import time
import json
from typing import Optional
from urllib.request import urlopen, Request
from urllib.error import URLError
import config
from utils import logger


class SentimentEngine:
    """Gère la récupération et l'interprétation du sentiment de marché."""

    FNG_URL = "https://api.alternative.me/fng/?limit=1"

    def __init__(self):
        self._cache_value: Optional[dict] = None
        self._cache_time: float = 0
        logger.info("SentimentEngine initialisé")

    def fetch_fear_and_greed(self) -> dict:
        """
        Récupère le Fear & Greed Index.
        Cache le résultat pour éviter le rate-limiting.

        Returns:
            {
                'fear_greed_index': int (0-100),
                'label': str,
                'timestamp': str,
                'is_cached': bool
            }
        """
        # Vérifier le cache
        now = time.time()
        if self._cache_value and (now - self._cache_time) < config.SENTIMENT_CACHE_SECONDS:
            return {**self._cache_value, "is_cached": True}

        try:
            req = Request(self.FNG_URL, headers={"User-Agent": "CryptoBot/2.0"})
            with urlopen(req, timeout=10) as response:
                data = json.loads(response.read().decode())

            if data.get("data") and len(data["data"]) > 0:
                entry = data["data"][0]
                result = {
                    "fear_greed_index": int(entry.get("value", 50)),
                    "label": entry.get("value_classification", "Neutral"),
                    "timestamp": entry.get("timestamp", ""),
                    "is_cached": False,
                }
                self._cache_value = result
                self._cache_time = now
                logger.info(f"Sentiment F&G: {result['fear_greed_index']} ({result['label']})")
                return result

        except (URLError, json.JSONDecodeError, KeyError, TimeoutError) as e:
            logger.warning(f"Erreur fetch F&G Index: {e}")

        # Fallback: retourner le cache ou une valeur neutre
        if self._cache_value:
            return {**self._cache_value, "is_cached": True}
        return {
            "fear_greed_index": 50,
            "label": "Neutral",
            "timestamp": "",
            "is_cached": True,
        }

    def get_sentiment_bias(self, fng_index: int = None) -> dict:
        """
        Calcule le biais de trading basé sur le sentiment.

        Returns:
            {
                'buy_boost': float,      # Multiplicateur pour les signaux BUY (0.7-1.3)
                'sell_boost': float,      # Multiplicateur pour les signaux SELL (0.7-1.3)
                'size_multiplier': float, # Réduction de taille en extrêmes (0.6-1.0)
                'bias': str,             # 'contrarian_buy', 'contrarian_sell', 'neutral'
                'explanation': str
            }
        """
        if fng_index is None:
            data = self.fetch_fear_and_greed()
            fng_index = data["fear_greed_index"]

        if not config.SENTIMENT_USE_CONTRARIAN:
            return self._neutral_bias("Sentiment contrarian désactivé")

        # ── Peur extrême → Contrarian BUY fort ──
        if fng_index <= config.SENTIMENT_EXTREME_FEAR:
            return {
                "buy_boost": 1.30,
                "sell_boost": 0.70,
                "size_multiplier": 0.85,  # Prudent malgré le signal
                "bias": "contrarian_buy",
                "explanation": f"Peur extrême (F&G: {fng_index}) → Contrarian BUY fort",
            }

        # ── Peur modérée → Contrarian BUY ──
        if fng_index <= config.SENTIMENT_FEAR:
            return {
                "buy_boost": 1.15,
                "sell_boost": 0.90,
                "size_multiplier": 0.95,
                "bias": "contrarian_buy",
                "explanation": f"Peur modérée (F&G: {fng_index}) → Contrarian BUY",
            }

        # ── Euphorie extrême → Contrarian SELL fort ──
        if fng_index >= config.SENTIMENT_EXTREME_GREED:
            return {
                "buy_boost": 0.70,
                "sell_boost": 1.30,
                "size_multiplier": 0.75,  # Réduire l'exposition
                "bias": "contrarian_sell",
                "explanation": f"Euphorie extrême (F&G: {fng_index}) → Contrarian SELL fort",
            }

        # ── Euphorie modérée → Contrarian SELL ──
        if fng_index >= config.SENTIMENT_GREED:
            return {
                "buy_boost": 0.90,
                "sell_boost": 1.15,
                "size_multiplier": 0.90,
                "bias": "contrarian_sell",
                "explanation": f"Euphorie modérée (F&G: {fng_index}) → Contrarian SELL",
            }

        # ── Zone neutre ──
        return self._neutral_bias(f"Sentiment neutre (F&G: {fng_index})")

    def _neutral_bias(self, explanation: str) -> dict:
        return {
            "buy_boost": 1.0,
            "sell_boost": 1.0,
            "size_multiplier": 1.0,
            "bias": "neutral",
            "explanation": explanation,
        }
