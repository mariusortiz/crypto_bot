"""
Data Engine V6 — Récupération des données de marché via ccxt (MEXC).
Gère les candles OHLCV, le ticker, filtre des paires viables.
V6: Intégration DataCache pour accélérer les backtests.
"""
import ccxt
import pandas as pd
import numpy as np
from datetime import datetime, timezone
from typing import Optional
import config
from utils import logger


class DataEngine:
    """Moteur de données pour récupérer et gérer les données de marché."""

    def __init__(self, use_cache: bool = True):
        self.exchange = ccxt.mexc({
            "apiKey": config.MEXC_API_KEY,
            "secret": config.MEXC_SECRET,
            "options": {"defaultType": "spot"},
            "enableRateLimit": True,
        })
        self._ticker_cache: dict = {}
        self._candle_cache: dict[str, pd.DataFrame] = {}

        # V6: Data cache integration
        self._data_cache = None
        if use_cache and config.DATA_CACHE_ENABLED:
            try:
                from data_cache import DataCache
                self._data_cache = DataCache()
                logger.info("DataEngine V6 initialisé — MEXC + DataCache ON")
            except Exception as e:
                logger.warning(f"DataCache non disponible: {e}")
                logger.info("DataEngine V6 initialisé — MEXC (sans cache)")
        else:
            logger.info("DataEngine initialisé — connecté à MEXC")

    def fetch_ohlcv(
        self,
        symbol: str,
        timeframe: str = None,
        limit: int = None,
        since: int = None,
    ) -> Optional[pd.DataFrame]:
        """
        Récupère les candles OHLCV pour un symbole donné.
        V6: Essaie le cache local d'abord, puis l'API.
        Retourne un DataFrame pandas avec colonnes:
        timestamp, open, high, low, close, volume
        """
        timeframe = timeframe or config.PRIMARY_TIMEFRAME
        limit = limit or config.CANDLE_LIMIT

        # V6: Try cache first
        if self._data_cache and since:
            cached_df = self._data_cache.get_ohlcv(symbol, timeframe, since_ms=since, limit=limit)
            if cached_df is not None and len(cached_df) >= limit * 0.9:
                cache_key = f"{symbol}_{timeframe}"
                self._candle_cache[cache_key] = cached_df
                return cached_df

        try:
            raw = self.exchange.fetch_ohlcv(symbol, timeframe, since=since, limit=limit)
            if not raw:
                logger.warning(f"Pas de données OHLCV pour {symbol}")
                return None

            df = pd.DataFrame(raw, columns=["timestamp", "open", "high", "low", "close", "volume"])
            df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms", utc=True)
            df = df.set_index("timestamp")

            # Convertir en float
            for col in ["open", "high", "low", "close", "volume"]:
                df[col] = df[col].astype(float)

            cache_key = f"{symbol}_{timeframe}"
            self._candle_cache[cache_key] = df

            # V6: Store in local cache for future use
            if self._data_cache:
                self._data_cache.store_ohlcv(symbol, timeframe, df)

            return df

        except ccxt.NetworkError as e:
            logger.error(f"Erreur réseau pour {symbol}: {e}")
            return self._candle_cache.get(f"{symbol}_{timeframe}")
        except ccxt.ExchangeError as e:
            logger.error(f"Erreur exchange pour {symbol}: {e}")
            return None

    def fetch_ticker(self, symbol: str) -> Optional[dict]:
        """Récupère le ticker actuel (prix, bid, ask, volume 24h)."""
        try:
            ticker = self.exchange.fetch_ticker(symbol)
            self._ticker_cache[symbol] = ticker
            return ticker
        except Exception as e:
            logger.error(f"Erreur ticker {symbol}: {e}")
            return self._ticker_cache.get(symbol)

    def get_current_price(self, symbol: str) -> Optional[float]:
        """Retourne le prix actuel d'un symbole."""
        ticker = self.fetch_ticker(symbol)
        if ticker:
            return float(ticker.get("last", 0))
        return None

    def get_spread(self, symbol: str) -> Optional[float]:
        """Calcule le spread bid-ask en pourcentage."""
        ticker = self.fetch_ticker(symbol)
        if ticker and ticker.get("bid") and ticker.get("ask"):
            bid = float(ticker["bid"])
            ask = float(ticker["ask"])
            if bid > 0:
                return (ask - bid) / bid
        return None

    def filter_viable_pairs(self, pairs: list[str]) -> list[str]:
        """
        Filtre les paires selon les critères de viabilité :
        - Volume 24h minimum
        - Spread maximum
        """
        viable = []
        for symbol in pairs:
            try:
                ticker = self.fetch_ticker(symbol)
                if not ticker:
                    continue

                # Vérifier le volume 24h
                volume_usdt = float(ticker.get("quoteVolume", 0) or 0)
                if volume_usdt < config.MIN_24H_VOLUME_USDT:
                    logger.debug(f"{symbol} rejeté — volume 24h: ${volume_usdt:,.0f} < ${config.MIN_24H_VOLUME_USDT:,.0f}")
                    continue

                # Vérifier le spread
                spread = self.get_spread(symbol)
                if spread is not None and spread > config.MAX_SPREAD_PCT:
                    logger.debug(f"{symbol} rejeté — spread: {spread:.4%} > {config.MAX_SPREAD_PCT:.4%}")
                    continue

                viable.append(symbol)
                logger.info(f"✓ {symbol} — Vol 24h: ${volume_usdt:,.0f}, Spread: {spread:.4%}" if spread else f"✓ {symbol} — Vol 24h: ${volume_usdt:,.0f}")

            except Exception as e:
                logger.warning(f"Impossible de vérifier {symbol}: {e}")

        return viable

    def get_multi_timeframe_data(self, symbol: str) -> dict[str, Optional[pd.DataFrame]]:
        """Récupère les données sur les deux timeframes configurés."""
        return {
            config.PRIMARY_TIMEFRAME: self.fetch_ohlcv(symbol, config.PRIMARY_TIMEFRAME),
            config.SECONDARY_TIMEFRAME: self.fetch_ohlcv(symbol, config.SECONDARY_TIMEFRAME),
        }
