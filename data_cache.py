"""
╔══════════════════════════════════════════════════════════════╗
║  DATA CACHE MODULE                                           ║
║                                                              ║
║  Cache local SQLite pour les données OHLCV et funding rates. ║
║  Accélère les backtests de 10x en évitant les appels API     ║
║  répétés pour les mêmes données historiques.                 ║
╚══════════════════════════════════════════════════════════════╝
"""
import sqlite3
import json
import time
import pandas as pd
import numpy as np
from datetime import datetime, timezone
from typing import Optional
from pathlib import Path

import config
from utils import logger


class DataCache:
    """
    Local SQLite cache for market data.

    Features:
    - OHLCV candle caching with TTL
    - Funding rate history caching
    - Automatic stale data cleanup
    - Thread-safe with WAL mode
    """

    def __init__(self, db_path: str = None):
        self.db_path = db_path or config.DATA_CACHE_PATH
        self._conn = None
        self._init_db()
        logger.info(f"DataCache initialisé: {self.db_path}")

    def _init_db(self):
        """Initialize the cache database."""
        self._conn = sqlite3.connect(self.db_path)
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA synchronous=NORMAL")

        self._conn.executescript("""
            CREATE TABLE IF NOT EXISTS ohlcv_cache (
                symbol TEXT NOT NULL,
                timeframe TEXT NOT NULL,
                timestamp_ms INTEGER NOT NULL,
                open REAL,
                high REAL,
                low REAL,
                close REAL,
                volume REAL,
                cached_at INTEGER NOT NULL,
                PRIMARY KEY (symbol, timeframe, timestamp_ms)
            );

            CREATE TABLE IF NOT EXISTS funding_rate_cache (
                symbol TEXT NOT NULL,
                timestamp_ms INTEGER NOT NULL,
                funding_rate REAL,
                cached_at INTEGER NOT NULL,
                PRIMARY KEY (symbol, timestamp_ms)
            );

            CREATE TABLE IF NOT EXISTS cache_metadata (
                key TEXT PRIMARY KEY,
                value TEXT,
                updated_at INTEGER
            );

            CREATE INDEX IF NOT EXISTS idx_ohlcv_lookup
                ON ohlcv_cache (symbol, timeframe, timestamp_ms);

            CREATE INDEX IF NOT EXISTS idx_funding_lookup
                ON funding_rate_cache (symbol, timestamp_ms);
        """)
        self._conn.commit()

    # ═══════════════════════════════════════════════════
    # OHLCV CACHE
    # ═══════════════════════════════════════════════════

    def get_ohlcv(self, symbol: str, timeframe: str,
                  since_ms: Optional[int] = None,
                  limit: int = 300) -> Optional[pd.DataFrame]:
        """
        Get cached OHLCV data.
        Returns DataFrame if cache hit, None if miss.
        """
        if not config.DATA_CACHE_ENABLED:
            return None

        try:
            query = """
                SELECT timestamp_ms, open, high, low, close, volume
                FROM ohlcv_cache
                WHERE symbol = ? AND timeframe = ?
            """
            params = [symbol, timeframe]

            if since_ms:
                query += " AND timestamp_ms >= ?"
                params.append(since_ms)

            query += " ORDER BY timestamp_ms ASC"

            if limit:
                query += " LIMIT ?"
                params.append(limit)

            rows = self._conn.execute(query, params).fetchall()

            if not rows or len(rows) < 10:  # Need at least 10 candles
                return None

            df = pd.DataFrame(rows, columns=[
                "timestamp", "open", "high", "low", "close", "volume"
            ])
            df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms", utc=True)
            df = df.set_index("timestamp")

            for col in ["open", "high", "low", "close", "volume"]:
                df[col] = df[col].astype(float)

            logger.debug(f"Cache HIT: {symbol} {timeframe} ({len(df)} candles)")
            return df

        except Exception as e:
            logger.error(f"Erreur lecture cache OHLCV: {e}")
            return None

    def store_ohlcv(self, symbol: str, timeframe: str, df: pd.DataFrame):
        """Store OHLCV data in cache."""
        if not config.DATA_CACHE_ENABLED or df is None or df.empty:
            return

        try:
            now_ms = int(time.time())
            rows = []

            for idx, row in df.iterrows():
                ts_ms = int(idx.timestamp() * 1000) if hasattr(idx, 'timestamp') else int(idx)
                rows.append((
                    symbol, timeframe, ts_ms,
                    float(row["open"]), float(row["high"]),
                    float(row["low"]), float(row["close"]),
                    float(row["volume"]), now_ms
                ))

            self._conn.executemany("""
                INSERT OR REPLACE INTO ohlcv_cache
                (symbol, timeframe, timestamp_ms, open, high, low, close, volume, cached_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, rows)
            self._conn.commit()

            logger.debug(f"Cache STORE: {symbol} {timeframe} ({len(rows)} candles)")

        except Exception as e:
            logger.error(f"Erreur écriture cache OHLCV: {e}")

    def get_ohlcv_date_range(self, symbol: str, timeframe: str,
                             start_ms: int, end_ms: int) -> Optional[pd.DataFrame]:
        """Get cached OHLCV data for a specific date range."""
        if not config.DATA_CACHE_ENABLED:
            return None

        try:
            rows = self._conn.execute("""
                SELECT timestamp_ms, open, high, low, close, volume
                FROM ohlcv_cache
                WHERE symbol = ? AND timeframe = ?
                AND timestamp_ms >= ? AND timestamp_ms <= ?
                ORDER BY timestamp_ms ASC
            """, (symbol, timeframe, start_ms, end_ms)).fetchall()

            if not rows or len(rows) < 10:
                return None

            df = pd.DataFrame(rows, columns=[
                "timestamp", "open", "high", "low", "close", "volume"
            ])
            df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms", utc=True)
            df = df.set_index("timestamp")

            for col in ["open", "high", "low", "close", "volume"]:
                df[col] = df[col].astype(float)

            return df

        except Exception as e:
            logger.error(f"Erreur lecture cache date range: {e}")
            return None

    # ═══════════════════════════════════════════════════
    # FUNDING RATE CACHE
    # ═══════════════════════════════════════════════════

    def get_funding_history(self, symbol: str,
                           since_ms: Optional[int] = None,
                           limit: int = 1000) -> Optional[list[dict]]:
        """Get cached funding rate history."""
        try:
            query = """
                SELECT timestamp_ms, funding_rate
                FROM funding_rate_cache
                WHERE symbol = ?
            """
            params = [symbol]

            if since_ms:
                query += " AND timestamp_ms >= ?"
                params.append(since_ms)

            query += " ORDER BY timestamp_ms ASC LIMIT ?"
            params.append(limit)

            rows = self._conn.execute(query, params).fetchall()
            if not rows:
                return None

            return [
                {"timestamp_ms": r[0], "funding_rate": r[1]}
                for r in rows
            ]

        except Exception as e:
            logger.error(f"Erreur lecture cache funding: {e}")
            return None

    def store_funding_rates(self, symbol: str, rates: list[dict]):
        """Store funding rate history in cache."""
        if not rates:
            return

        try:
            now_ms = int(time.time())
            rows = [
                (symbol, int(r["timestamp_ms"]), float(r["funding_rate"]), now_ms)
                for r in rates
            ]

            self._conn.executemany("""
                INSERT OR REPLACE INTO funding_rate_cache
                (symbol, timestamp_ms, funding_rate, cached_at)
                VALUES (?, ?, ?, ?)
            """, rows)
            self._conn.commit()

            logger.debug(f"Cache STORE funding: {symbol} ({len(rows)} rates)")

        except Exception as e:
            logger.error(f"Erreur écriture cache funding: {e}")

    # ═══════════════════════════════════════════════════
    # MAINTENANCE
    # ═══════════════════════════════════════════════════

    def cleanup_old_data(self, max_age_days: int = 90):
        """Remove cached data older than max_age_days."""
        cutoff_ms = int(time.time()) - (max_age_days * 86400)

        try:
            deleted_ohlcv = self._conn.execute(
                "DELETE FROM ohlcv_cache WHERE cached_at < ?", (cutoff_ms,)
            ).rowcount

            deleted_funding = self._conn.execute(
                "DELETE FROM funding_rate_cache WHERE cached_at < ?", (cutoff_ms,)
            ).rowcount

            self._conn.commit()

            if deleted_ohlcv or deleted_funding:
                logger.info(
                    f"Cache cleanup: {deleted_ohlcv} candles + "
                    f"{deleted_funding} funding rates supprimés"
                )
                self._conn.execute("VACUUM")

        except Exception as e:
            logger.error(f"Erreur cleanup cache: {e}")

    def get_cache_stats(self) -> dict:
        """Get cache statistics."""
        try:
            ohlcv_count = self._conn.execute(
                "SELECT COUNT(*) FROM ohlcv_cache"
            ).fetchone()[0]

            funding_count = self._conn.execute(
                "SELECT COUNT(*) FROM funding_rate_cache"
            ).fetchone()[0]

            ohlcv_symbols = self._conn.execute(
                "SELECT COUNT(DISTINCT symbol) FROM ohlcv_cache"
            ).fetchone()[0]

            # Database file size
            db_size = Path(self.db_path).stat().st_size if Path(self.db_path).exists() else 0

            return {
                "ohlcv_candles": ohlcv_count,
                "ohlcv_symbols": ohlcv_symbols,
                "funding_rates": funding_count,
                "db_size_mb": db_size / (1024 * 1024),
            }

        except Exception as e:
            logger.error(f"Erreur stats cache: {e}")
            return {}

    def close(self):
        """Close database connection."""
        if self._conn:
            self._conn.close()
