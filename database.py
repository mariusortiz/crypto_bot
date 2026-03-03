"""
Database V2 — Stockage des trades, signaux, régimes, sentiment et token scores.
"""
import sqlite3
import json
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Optional
import config
from utils import logger


class Database:
    """Gère la persistance des données de trading."""

    def __init__(self, db_path: str = None):
        self.db_path = db_path or config.DATABASE_PATH
        self._persistent_conn = None
        if self.db_path == ":memory:":
            self._persistent_conn = sqlite3.connect(":memory:")
        self._init_db()
        logger.info(f"Database initialisée: {self.db_path}")

    @contextmanager
    def _conn(self):
        if self._persistent_conn:
            yield self._persistent_conn
            self._persistent_conn.commit()
        else:
            with sqlite3.connect(self.db_path) as conn:
                yield conn

    def _init_db(self):
        with self._conn() as conn:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS trades (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    trade_id TEXT UNIQUE,
                    symbol TEXT NOT NULL,
                    side TEXT NOT NULL,
                    entry_price REAL NOT NULL,
                    exit_price REAL,
                    quantity REAL NOT NULL,
                    leverage REAL DEFAULT 1.0,
                    pnl REAL,
                    pnl_pct REAL,
                    strategy_name TEXT,
                    regime TEXT,
                    entry_time TEXT NOT NULL,
                    exit_time TEXT,
                    reason TEXT,
                    status TEXT DEFAULT 'open',
                    metadata TEXT
                );

                CREATE TABLE IF NOT EXISTS signals (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp TEXT NOT NULL,
                    symbol TEXT NOT NULL,
                    strategy_name TEXT NOT NULL,
                    signal_type TEXT NOT NULL,
                    confidence REAL,
                    reason TEXT,
                    regime TEXT,
                    was_executed INTEGER DEFAULT 0
                );

                CREATE TABLE IF NOT EXISTS strategy_performance (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    strategy_name TEXT NOT NULL,
                    timestamp TEXT NOT NULL,
                    total_trades INTEGER DEFAULT 0,
                    winning_trades INTEGER DEFAULT 0,
                    total_pnl REAL DEFAULT 0,
                    avg_pnl REAL DEFAULT 0,
                    win_rate REAL DEFAULT 0,
                    current_weight REAL DEFAULT 1.0
                );

                CREATE TABLE IF NOT EXISTS portfolio_snapshots (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp TEXT NOT NULL,
                    balance REAL NOT NULL,
                    portfolio_value REAL NOT NULL,
                    open_positions INTEGER DEFAULT 0,
                    daily_pnl REAL DEFAULT 0
                );

                CREATE TABLE IF NOT EXISTS market_regimes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp TEXT NOT NULL,
                    symbol TEXT NOT NULL,
                    regime TEXT NOT NULL,
                    confidence REAL,
                    adx REAL,
                    atr_percentile REAL,
                    trend_strength REAL
                );

                CREATE TABLE IF NOT EXISTS sentiment_readings (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp TEXT NOT NULL,
                    fear_greed_index INTEGER,
                    label TEXT,
                    bias_direction TEXT,
                    size_multiplier REAL DEFAULT 1.0
                );

                CREATE TABLE IF NOT EXISTS token_scores (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp TEXT NOT NULL,
                    symbol TEXT NOT NULL,
                    volume_score REAL,
                    volatility_score REAL,
                    spread_score REAL,
                    trend_score REAL,
                    composite_score REAL,
                    status TEXT DEFAULT 'active'
                );

                CREATE INDEX IF NOT EXISTS idx_trades_symbol ON trades(symbol);
                CREATE INDEX IF NOT EXISTS idx_trades_strategy ON trades(strategy_name);
                CREATE INDEX IF NOT EXISTS idx_trades_regime ON trades(regime);
                CREATE INDEX IF NOT EXISTS idx_signals_timestamp ON signals(timestamp);
                CREATE INDEX IF NOT EXISTS idx_regimes_symbol ON market_regimes(symbol);
                CREATE INDEX IF NOT EXISTS idx_token_scores_symbol ON token_scores(symbol);
            """)

    # ── Trades ────────────────────────────────────────

    def record_trade_open(self, trade_id: str, symbol: str, side: str,
                          entry_price: float, quantity: float,
                          strategy_name: str, leverage: float = 1.0,
                          regime: str = "", metadata: dict = None):
        with self._conn() as conn:
            conn.execute(
                """INSERT INTO trades (trade_id, symbol, side, entry_price, quantity,
                   leverage, strategy_name, regime, entry_time, status, metadata)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'open', ?)""",
                (trade_id, symbol, side, entry_price, quantity, leverage,
                 strategy_name, regime,
                 datetime.now(timezone.utc).isoformat(),
                 json.dumps(metadata or {}))
            )

    def record_trade_close(self, trade_id: str, exit_price: float, pnl: float,
                           pnl_pct: float, reason: str):
        with self._conn() as conn:
            conn.execute(
                """UPDATE trades SET exit_price = ?, pnl = ?, pnl_pct = ?,
                   exit_time = ?, reason = ?, status = 'closed'
                   WHERE trade_id = ?""",
                (exit_price, pnl, pnl_pct,
                 datetime.now(timezone.utc).isoformat(), reason, trade_id)
            )

    def record_signal(self, symbol: str, strategy_name: str, signal_type: str,
                      confidence: float, reason: str, regime: str = "",
                      was_executed: bool = False):
        with self._conn() as conn:
            conn.execute(
                """INSERT INTO signals (timestamp, symbol, strategy_name, signal_type,
                   confidence, reason, regime, was_executed) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (datetime.now(timezone.utc).isoformat(), symbol, strategy_name,
                 signal_type, confidence, reason, regime, int(was_executed))
            )

    def record_portfolio_snapshot(self, balance: float, portfolio_value: float,
                                  open_positions: int, daily_pnl: float):
        with self._conn() as conn:
            conn.execute(
                """INSERT INTO portfolio_snapshots (timestamp, balance, portfolio_value,
                   open_positions, daily_pnl) VALUES (?, ?, ?, ?, ?)""",
                (datetime.now(timezone.utc).isoformat(), balance, portfolio_value,
                 open_positions, daily_pnl)
            )

    def record_strategy_performance(self, strategy_name: str, total_trades: int,
                                     winning_trades: int, total_pnl: float,
                                     avg_pnl: float, win_rate: float,
                                     current_weight: float):
        with self._conn() as conn:
            conn.execute(
                """INSERT INTO strategy_performance (strategy_name, timestamp,
                   total_trades, winning_trades, total_pnl, avg_pnl, win_rate,
                   current_weight) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (strategy_name, datetime.now(timezone.utc).isoformat(),
                 total_trades, winning_trades, total_pnl, avg_pnl,
                 win_rate, current_weight)
            )

    # ── Régime ────────────────────────────────────────

    def record_market_regime(self, symbol: str, regime: str, confidence: float,
                             adx: float, atr_percentile: float, trend_strength: float):
        with self._conn() as conn:
            conn.execute(
                """INSERT INTO market_regimes (timestamp, symbol, regime, confidence,
                   adx, atr_percentile, trend_strength) VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (datetime.now(timezone.utc).isoformat(), symbol, regime,
                 confidence, adx, atr_percentile, trend_strength)
            )

    def get_latest_regime(self, symbol: str) -> Optional[dict]:
        with self._conn() as conn:
            conn.row_factory = sqlite3.Row
            row = conn.execute(
                "SELECT * FROM market_regimes WHERE symbol = ? ORDER BY id DESC LIMIT 1",
                (symbol,)
            ).fetchone()
            return dict(row) if row else None

    # ── Sentiment ─────────────────────────────────────

    def record_sentiment(self, fng_index: int, label: str,
                         bias_direction: str, size_multiplier: float):
        with self._conn() as conn:
            conn.execute(
                """INSERT INTO sentiment_readings (timestamp, fear_greed_index, label,
                   bias_direction, size_multiplier) VALUES (?, ?, ?, ?, ?)""",
                (datetime.now(timezone.utc).isoformat(), fng_index, label,
                 bias_direction, size_multiplier)
            )

    def get_latest_sentiment(self) -> Optional[dict]:
        with self._conn() as conn:
            conn.row_factory = sqlite3.Row
            row = conn.execute(
                "SELECT * FROM sentiment_readings ORDER BY id DESC LIMIT 1"
            ).fetchone()
            return dict(row) if row else None

    # ── Token Scores ──────────────────────────────────

    def record_token_score(self, symbol: str, volume_score: float,
                           volatility_score: float, spread_score: float,
                           trend_score: float, composite_score: float,
                           status: str = "active"):
        with self._conn() as conn:
            # Upsert : update si le symbole existe, sinon insert
            conn.execute(
                """INSERT INTO token_scores (timestamp, symbol, volume_score,
                   volatility_score, spread_score, trend_score, composite_score, status)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (datetime.now(timezone.utc).isoformat(), symbol, volume_score,
                 volatility_score, spread_score, trend_score, composite_score, status)
            )

    def get_top_token_scores(self, limit: int = 20) -> list[dict]:
        with self._conn() as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                """SELECT symbol, composite_score, volume_score, volatility_score,
                   spread_score, trend_score, status, MAX(id)
                   FROM token_scores GROUP BY symbol
                   ORDER BY composite_score DESC LIMIT ?""",
                (limit,)
            ).fetchall()
            return [dict(r) for r in rows]

    # ── Queries ───────────────────────────────────────

    def get_recent_trades(self, limit: int = 50) -> list[dict]:
        with self._conn() as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT * FROM trades ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
            return [dict(r) for r in rows]

    def get_closed_trades_by_strategy(self, strategy_name: str, limit: int = 50) -> list[dict]:
        with self._conn() as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                """SELECT * FROM trades WHERE strategy_name = ? AND status = 'closed'
                   ORDER BY id DESC LIMIT ?""",
                (strategy_name, limit)
            ).fetchall()
            return [dict(r) for r in rows]

    def get_portfolio_history(self, limit: int = 500) -> list[dict]:
        with self._conn() as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT * FROM portfolio_snapshots ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
            return [dict(r) for r in reversed(rows)]

    def get_strategy_stats(self) -> dict[str, dict]:
        with self._conn() as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                """SELECT strategy_name,
                   COUNT(*) as total_trades,
                   SUM(CASE WHEN pnl >= 0 THEN 1 ELSE 0 END) as winning_trades,
                   SUM(pnl) as total_pnl,
                   AVG(pnl) as avg_pnl,
                   AVG(CASE WHEN pnl >= 0 THEN pnl ELSE NULL END) as avg_win,
                   AVG(CASE WHEN pnl < 0 THEN pnl ELSE NULL END) as avg_loss
                   FROM trades WHERE status = 'closed'
                   GROUP BY strategy_name"""
            ).fetchall()

            stats = {}
            for r in rows:
                d = dict(r)
                total = d["total_trades"]
                wins = d["winning_trades"] or 0
                d["win_rate"] = wins / total if total > 0 else 0
                avg_win = abs(d["avg_win"] or 0)
                avg_loss = abs(d["avg_loss"] or 1)
                d["profit_factor"] = avg_win / avg_loss if avg_loss > 0 else 0
                stats[d["strategy_name"]] = d
            return stats

    def get_strategy_stats_by_regime(self, regime: str) -> dict[str, dict]:
        """Stats par stratégie pour un régime de marché donné."""
        with self._conn() as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                """SELECT strategy_name,
                   COUNT(*) as total_trades,
                   SUM(CASE WHEN pnl >= 0 THEN 1 ELSE 0 END) as winning_trades,
                   SUM(pnl) as total_pnl,
                   AVG(pnl) as avg_pnl
                   FROM trades WHERE status = 'closed' AND regime = ?
                   GROUP BY strategy_name""",
                (regime,)
            ).fetchall()

            stats = {}
            for r in rows:
                d = dict(r)
                total = d["total_trades"]
                wins = d["winning_trades"] or 0
                d["win_rate"] = wins / total if total > 0 else 0
                stats[d["strategy_name"]] = d
            return stats

    def get_token_avg_pnl(self, symbol: str) -> Optional[float]:
        """P&L moyen pour un token (pour identifier les sous-performeurs)."""
        with self._conn() as conn:
            row = conn.execute(
                "SELECT AVG(pnl) as avg_pnl, COUNT(*) as cnt FROM trades WHERE symbol = ? AND status = 'closed'",
                (symbol,)
            ).fetchone()
            if row and row[1] >= config.UNDERPERFORMER_MIN_TRADES:
                return row[0]
            return None
