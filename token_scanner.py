"""
Token Scanner — Découverte automatique de tokens prometteurs sur MEXC.
Scanne toutes les paires USDT, score chaque token, et met à jour
la liste de trading dynamiquement.
"""
import time
import math
from typing import Optional
import pandas as pd
import config
from database import Database
from utils import logger


class TokenScanner:
    """Scanne MEXC pour découvrir des tokens prometteurs."""

    def __init__(self, exchange, database: Database):
        self.exchange = exchange
        self.db = database
        self._last_scan_time: float = 0
        logger.info("TokenScanner initialisé")

    def should_scan(self) -> bool:
        """Vérifie si un nouveau scan est nécessaire."""
        if not config.TOKEN_DISCOVERY_ENABLED:
            return False
        elapsed = time.time() - self._last_scan_time
        return elapsed > config.DISCOVERY_INTERVAL_HOURS * 3600

    def scan(self) -> list[dict]:
        """
        Scanne toutes les paires USDT sur MEXC et retourne un classement.

        Returns: liste de dicts triés par score décroissant
            [{
                'symbol': 'TOKEN/USDT',
                'volume_score': float,
                'volatility_score': float,
                'spread_score': float,
                'trend_score': float,
                'composite_score': float,
                'volume_24h': float,
                'change_24h': float,
            }]
        """
        logger.info("Token Discovery — Scan en cours...")
        self._last_scan_time = time.time()

        try:
            # Récupérer tous les tickers
            tickers = self.exchange.fetch_tickers()
        except Exception as e:
            logger.error(f"Erreur fetch tickers: {e}")
            return []

        scored_tokens = []

        for symbol, ticker in tickers.items():
            # Filtrer : uniquement les paires USDT spot
            if not symbol.endswith("/USDT"):
                continue
            if ":USDT" in symbol:  # Exclure les futures
                continue

            try:
                score = self._score_token(symbol, ticker)
                if score["composite_score"] > 0.1:  # Filtre minimum
                    scored_tokens.append(score)
            except Exception:
                continue

        # Trier par score composite
        scored_tokens.sort(key=lambda x: x["composite_score"], reverse=True)

        # Enregistrer en DB
        for s in scored_tokens[:50]:  # Top 50 en DB
            self.db.record_token_score(
                symbol=s["symbol"],
                volume_score=s["volume_score"],
                volatility_score=s["volatility_score"],
                spread_score=s["spread_score"],
                trend_score=s["trend_score"],
                composite_score=s["composite_score"],
            )

        logger.info(f"Token Discovery — {len(scored_tokens)} tokens scannés, "
                     f"top 5: {[s['symbol'] for s in scored_tokens[:5]]}")

        return scored_tokens

    def update_trading_pairs(self, current_pairs: list[str]) -> list[str]:
        """
        Met à jour la liste de trading :
        - Garde les paires core (BTC, ETH)
        - Ajoute les meilleurs tokens découverts
        - Retire les sous-performeurs
        """
        # Toujours garder les paires core
        new_pairs = list(config.CORE_PAIRS)

        # Garder les paires actuelles qui performent bien
        for symbol in current_pairs:
            if symbol in new_pairs:
                continue
            avg_pnl = self.db.get_token_avg_pnl(symbol)
            if avg_pnl is None:  # Pas assez de trades, garder
                new_pairs.append(symbol)
            elif avg_pnl >= config.UNDERPERFORMER_THRESHOLD_PNL:
                new_pairs.append(symbol)
            else:
                logger.info(f"Token Discovery — Retrait de {symbol} (avg P&L: {avg_pnl:.4f})")

        # Scanner pour de nouveaux tokens
        scored = self.scan()

        # Ajouter les meilleurs tokens pas encore dans la liste
        added = 0
        for s in scored:
            if added >= config.DISCOVERY_TOP_N:
                break
            if len(new_pairs) >= config.DISCOVERY_MAX_TOTAL_PAIRS:
                break
            if s["symbol"] in new_pairs:
                continue
            if s["composite_score"] >= config.DISCOVERY_MIN_SCORE:
                new_pairs.append(s["symbol"])
                added += 1
                logger.info(f"Token Discovery — Ajout de {s['symbol']} (score: {s['composite_score']:.2f})")

        return new_pairs

    def _score_token(self, symbol: str, ticker: dict) -> dict:
        """Score un token sur 4 axes : volume, volatilité, spread, tendance."""

        volume_24h = float(ticker.get("quoteVolume", 0) or 0)
        change_24h = float(ticker.get("percentage", 0) or 0)
        bid = float(ticker.get("bid", 0) or 0)
        ask = float(ticker.get("ask", 0) or 0)
        last_price = float(ticker.get("last", 0) or 0)

        # ── Volume Score (0-1) ──
        # Logarithmique : $100K=0.2, $1M=0.5, $10M=0.8, $100M=1.0
        if volume_24h > 0:
            volume_score = min(1.0, max(0, (math.log10(volume_24h) - 4) / 4))
        else:
            volume_score = 0

        # ── Volatility Score (0-1) ──
        # Sweet spot : 2-8% de changement 24h
        abs_change = abs(change_24h)
        if 2 < abs_change < 5:
            volatility_score = 0.9  # Idéal
        elif 5 <= abs_change < 8:
            volatility_score = 0.7  # Bon
        elif 1 < abs_change <= 2:
            volatility_score = 0.5  # OK
        elif 8 <= abs_change < 15:
            volatility_score = 0.4  # Risqué
        elif abs_change >= 15:
            volatility_score = 0.2  # Trop volatil
        else:
            volatility_score = 0.1  # Trop calme

        # ── Spread Score (0-1) ──
        if bid > 0 and ask > 0:
            spread = (ask - bid) / bid
            if spread < 0.001:
                spread_score = 1.0  # Excellent
            elif spread < 0.003:
                spread_score = 0.7
            elif spread < 0.005:
                spread_score = 0.4
            elif spread < 0.01:
                spread_score = 0.2
            else:
                spread_score = 0.0
        else:
            spread_score = 0.0

        # ── Trend Score (0-1) ──
        # Basé sur la direction et la force du mouvement 24h
        if abs_change > 1 and volume_24h > config.MIN_24H_VOLUME_USDT:
            trend_score = min(1.0, abs_change / 10)
        else:
            trend_score = 0.2

        # ── Score Composite (pondéré) ──
        composite = (
            volume_score * 0.30 +
            volatility_score * 0.25 +
            spread_score * 0.25 +
            trend_score * 0.20
        )

        return {
            "symbol": symbol,
            "volume_score": round(volume_score, 3),
            "volatility_score": round(volatility_score, 3),
            "spread_score": round(spread_score, 3),
            "trend_score": round(trend_score, 3),
            "composite_score": round(composite, 3),
            "volume_24h": volume_24h,
            "change_24h": change_24h,
        }
