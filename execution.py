"""
Execution Engine V2 — Exécution des trades (paper trading & live).
Supporte long, short, leverage, régime-aware.
"""
import uuid
import random
from datetime import datetime, timezone
from typing import Optional
import config
from risk_manager import RiskManager, Position
from database import Database
from utils import logger


class ExecutionEngine:
    """Moteur d'exécution des ordres — spot + futures."""

    def __init__(self, risk_manager: RiskManager, database: Database,
                 exchange=None, paper_trading: bool = True):
        self.risk_manager = risk_manager
        self.db = database
        self.exchange = exchange
        self.paper_trading = paper_trading
        mode = "PAPER" if paper_trading else "LIVE"
        logger.info(f"ExecutionEngine V2 initialisé en mode {mode}")

    def _generate_trade_id(self) -> str:
        return f"T-{uuid.uuid4().hex[:8]}"

    def _simulate_slippage(self, price: float, side: str) -> float:
        """Simule le slippage réaliste en paper trading."""
        slippage = random.uniform(0.0001, 0.001)  # 0.01% à 0.1%
        if side in ("buy", "short_close"):
            return price * (1 + slippage)  # Prix légèrement plus haut
        return price * (1 - slippage)  # Prix légèrement plus bas

    # ── BUY (LONG) ──────────────────────────────────────

    def execute_buy(self, symbol: str, current_price: float,
                    strategy_name: str, confidence: float,
                    reason: str, regime: str = "",
                    size_multiplier: float = 1.0,
                    kelly_fraction: float = 1.0) -> Optional[dict]:
        """Exécute un ordre d'achat (ouverture long)."""
        can_trade, msg = self.risk_manager.can_open_position(symbol, "long")
        if not can_trade:
            logger.debug(f"Trade rejeté pour {symbol}: {msg}")
            return None

        quantity = self.risk_manager.calculate_position_size(
            symbol, current_price, regime=regime,
            size_multiplier=size_multiplier, kelly_fraction=kelly_fraction
        )
        if quantity <= 0:
            logger.debug(f"Quantité invalide pour {symbol}")
            return None

        trade_id = self._generate_trade_id()

        if self.paper_trading:
            fill_price = self._simulate_slippage(current_price, "buy")
        else:
            try:
                order = self.exchange.create_market_buy_order(symbol, quantity)
                fill_price = float(order.get("average", current_price))
                quantity = float(order.get("filled", quantity))
                trade_id = str(order.get("id", trade_id))
            except Exception as e:
                logger.error(f"Erreur d'exécution BUY {symbol}: {e}")
                return None

        position = self.risk_manager.open_position(
            symbol, fill_price, quantity, strategy_name, trade_id,
            side="long", regime=regime
        )

        self.db.record_trade_open(
            trade_id=trade_id, symbol=symbol, side="long",
            entry_price=fill_price, quantity=quantity,
            strategy_name=strategy_name, leverage=1.0, regime=regime,
            metadata={"confidence": confidence, "reason": reason}
        )

        return {
            "trade_id": trade_id, "symbol": symbol, "side": "long",
            "price": fill_price, "quantity": quantity,
            "strategy": strategy_name, "regime": regime,
        }

    # ── SELL (CLOSE LONG) ───────────────────────────────

    def execute_sell(self, symbol: str, current_price: float,
                     reason: str) -> Optional[dict]:
        """Ferme une position longue existante."""
        if symbol not in self.risk_manager.positions:
            return None

        position = self.risk_manager.positions[symbol]

        if self.paper_trading:
            fill_price = self._simulate_slippage(current_price, "sell")
        else:
            try:
                order = self.exchange.create_market_sell_order(symbol, position.quantity)
                fill_price = float(order.get("average", current_price))
            except Exception as e:
                logger.error(f"Erreur d'exécution SELL {symbol}: {e}")
                return None

        result = self.risk_manager.close_position(symbol, fill_price, reason)
        if result is None:
            return None

        self.db.record_trade_close(
            trade_id=position.trade_id,
            exit_price=fill_price,
            pnl=result["pnl"],
            pnl_pct=result["pnl_pct"],
            reason=reason,
        )

        return result

    # ── SHORT (OPEN SHORT) ──────────────────────────────

    def execute_short(self, symbol: str, current_price: float,
                      strategy_name: str, confidence: float,
                      reason: str, regime: str = "",
                      leverage: float = 1.0,
                      size_multiplier: float = 1.0,
                      kelly_fraction: float = 1.0) -> Optional[dict]:
        """Ouvre une position short (futures)."""
        if not config.ENABLE_FUTURES:
            logger.debug(f"SHORT ignoré — futures désactivés")
            return None

        if confidence < config.SHORT_CONFIDENCE_THRESHOLD:
            logger.debug(f"SHORT rejeté — confiance {confidence:.2f} < {config.SHORT_CONFIDENCE_THRESHOLD}")
            return None

        can_trade, msg = self.risk_manager.can_open_position(symbol, "short")
        if not can_trade:
            logger.debug(f"SHORT rejeté pour {symbol}: {msg}")
            return None

        leverage = min(leverage, config.MAX_LEVERAGE)

        quantity = self.risk_manager.calculate_position_size(
            symbol, current_price, regime=regime,
            size_multiplier=size_multiplier, kelly_fraction=kelly_fraction
        )
        if quantity <= 0:
            return None

        trade_id = self._generate_trade_id()

        if self.paper_trading:
            fill_price = self._simulate_slippage(current_price, "sell")
        else:
            try:
                # Futures short via MEXC
                if hasattr(self.exchange, 'set_leverage'):
                    self.exchange.set_leverage(int(leverage), symbol)
                order = self.exchange.create_market_sell_order(
                    symbol, quantity, params={"type": "future"}
                )
                fill_price = float(order.get("average", current_price))
                quantity = float(order.get("filled", quantity))
                trade_id = str(order.get("id", trade_id))
            except Exception as e:
                logger.error(f"Erreur d'exécution SHORT {symbol}: {e}")
                return None

        position = self.risk_manager.open_position(
            symbol, fill_price, quantity, strategy_name, trade_id,
            side="short", leverage=leverage, regime=regime
        )

        self.db.record_trade_open(
            trade_id=trade_id, symbol=symbol, side="short",
            entry_price=fill_price, quantity=quantity,
            strategy_name=strategy_name, leverage=leverage, regime=regime,
            metadata={"confidence": confidence, "reason": reason}
        )

        logger.info(
            f"SHORT ouvert: {symbol} @ ${fill_price:.4f} x{leverage} "
            f"(confiance: {confidence:.2f})"
        )
        return {
            "trade_id": trade_id, "symbol": symbol, "side": "short",
            "price": fill_price, "quantity": quantity, "leverage": leverage,
            "strategy": strategy_name, "regime": regime,
        }

    # ── CLOSE SHORT ─────────────────────────────────────

    def execute_close_short(self, symbol: str, current_price: float,
                            reason: str) -> Optional[dict]:
        """Ferme une position short."""
        if symbol not in self.risk_manager.positions:
            return None

        position = self.risk_manager.positions[symbol]
        if position.side != "short":
            return None

        if self.paper_trading:
            fill_price = self._simulate_slippage(current_price, "short_close")
        else:
            try:
                order = self.exchange.create_market_buy_order(
                    symbol, position.quantity, params={"type": "future"}
                )
                fill_price = float(order.get("average", current_price))
            except Exception as e:
                logger.error(f"Erreur close SHORT {symbol}: {e}")
                return None

        result = self.risk_manager.close_position(symbol, fill_price, reason)
        if result is None:
            return None

        self.db.record_trade_close(
            trade_id=position.trade_id,
            exit_price=fill_price,
            pnl=result["pnl"],
            pnl_pct=result["pnl_pct"],
            reason=reason,
        )

        return result

    # ── CLOSE ANY POSITION ──────────────────────────────

    def close_position(self, symbol: str, current_price: float,
                       reason: str) -> Optional[dict]:
        """Ferme n'importe quelle position (long ou short)."""
        if symbol not in self.risk_manager.positions:
            return None

        pos = self.risk_manager.positions[symbol]
        if pos.side == "short":
            return self.execute_close_short(symbol, current_price, reason)
        return self.execute_sell(symbol, current_price, reason)

    # ── STOPS CHECK ─────────────────────────────────────

    def check_and_execute_stops(self, symbol: str, current_price: float) -> Optional[dict]:
        """Vérifie les stops et exécute si nécessaire (long ou short)."""
        reason = self.risk_manager.check_stops(symbol, current_price)
        if reason:
            return self.close_position(symbol, current_price, reason)
        return None
