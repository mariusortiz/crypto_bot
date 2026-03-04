"""
Risk Manager V3 — Gestion du risque, position sizing, support long + short.
V3: Sharpe ratio, Sortino ratio, Max Drawdown, tracking des retours.
Le gardien du capital. Aucun trade ne passe sans son approbation.
"""
import math
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional
import config
from utils import logger


@dataclass
class Position:
    """Représente une position ouverte (long ou short)."""
    symbol: str
    side: str  # "long" ou "short"
    entry_price: float
    quantity: float
    entry_time: datetime
    stop_loss: float
    take_profit: float
    leverage: float = 1.0
    trailing_stop: Optional[float] = None
    highest_price: float = 0.0
    lowest_price: float = float("inf")
    strategy_name: str = ""
    trade_id: str = ""
    regime: str = ""

    @property
    def notional_value(self) -> float:
        return self.entry_price * self.quantity

    @property
    def margin_used(self) -> float:
        return self.notional_value / self.leverage if self.leverage > 0 else self.notional_value

    def update_trailing_stop(self, current_price: float) -> bool:
        """
        Trailing stop progressif: le trail se resserre à mesure que le gain augmente.
        Utilise config.TRAILING_STAGES pour adapter dynamiquement le %.
        """
        # Déterminer le trail % dynamique basé sur le gain depuis l'entrée
        stages = getattr(config, "TRAILING_STAGES", [(config.TRAILING_STOP_ACTIVATION, config.TRAILING_STOP_PCT)])

        if self.side == "long":
            if current_price > self.highest_price:
                self.highest_price = current_price
            gain_pct = (self.highest_price - self.entry_price) / self.entry_price

            # Trouver le stage actif (le plus restrictif applicable)
            trail_pct = config.TRAILING_STOP_PCT
            activated = False
            for threshold, pct in stages:
                if gain_pct >= threshold:
                    trail_pct = pct
                    activated = True

            if activated:
                new_stop = self.highest_price * (1 - trail_pct)
                if self.trailing_stop is None or new_stop > self.trailing_stop:
                    self.trailing_stop = new_stop
            if self.trailing_stop is not None and current_price <= self.trailing_stop:
                return True
        else:
            if current_price < self.lowest_price:
                self.lowest_price = current_price
            gain_pct = (self.entry_price - self.lowest_price) / self.entry_price

            trail_pct = config.TRAILING_STOP_PCT
            activated = False
            for threshold, pct in stages:
                if gain_pct >= threshold:
                    trail_pct = pct
                    activated = True

            if activated:
                new_stop = self.lowest_price * (1 + trail_pct)
                if self.trailing_stop is None or new_stop < self.trailing_stop:
                    self.trailing_stop = new_stop
            if self.trailing_stop is not None and current_price >= self.trailing_stop:
                return True
        return False


class RiskManager:
    """Gestionnaire de risque V3 — long, short, régime-aware, risk-adjusted metrics."""

    def __init__(self, initial_balance: float):
        self.initial_balance = initial_balance
        self.current_balance = initial_balance
        self.positions: dict[str, Position] = {}
        self.daily_pnl = 0.0
        self.daily_start_balance = initial_balance
        self.total_trades = 0
        self.winning_trades = 0
        self.losing_trades = 0
        self.total_pnl = 0.0
        self._daily_loss_halt = False

        # V3: Risk-adjusted metrics tracking
        self._trade_returns: list[float] = []       # PnL% de chaque trade
        self._portfolio_history: list[float] = [initial_balance]  # Snapshots pour drawdown
        self._peak_portfolio: float = initial_balance

        logger.info(f"RiskManager V3 initialisé — Balance: ${initial_balance:.2f}")

    @property
    def portfolio_value(self) -> float:
        return self.current_balance + sum(
            p.margin_used for p in self.positions.values()
        )

    @property
    def open_position_count(self) -> int:
        return len(self.positions)

    @property
    def short_count(self) -> int:
        return sum(1 for p in self.positions.values() if p.side == "short")

    @property
    def win_rate(self) -> float:
        if self.total_trades == 0:
            return 0.0
        return self.winning_trades / self.total_trades

    def can_open_position(self, symbol: str, side: str = "long") -> tuple[bool, str]:
        if self._daily_loss_halt:
            return False, "Bot en pause — perte journalière max atteinte"
        if symbol in self.positions:
            return False, f"Position déjà ouverte sur {symbol}"
        if self.open_position_count >= config.MAX_CONCURRENT_POSITIONS:
            return False, f"Max positions atteint ({config.MAX_CONCURRENT_POSITIONS})"
        if side == "short" and self.short_count >= config.MAX_SHORT_POSITIONS:
            return False, f"Max shorts atteint ({config.MAX_SHORT_POSITIONS})"
        daily_loss_pct = -self.daily_pnl / self.daily_start_balance if self.daily_start_balance > 0 else 0
        if daily_loss_pct >= config.MAX_DAILY_LOSS_PCT:
            self._daily_loss_halt = True
            logger.warning(f"HALT — Perte journalière: {daily_loss_pct:.2%}")
            return False, "Perte journalière maximum atteinte"
        return True, "OK"

    def calculate_position_size(self, symbol: str, price: float,
                                 regime: str = "", size_multiplier: float = 1.0,
                                 kelly_fraction: float = 1.0) -> float:
        base_notional = self.current_balance * config.MAX_POSITION_PCT
        if regime == "high_vol":
            base_notional *= config.REGIME_HIGH_VOL_SIZE_MULT
        base_notional *= size_multiplier
        if config.KELLY_ENABLED:
            base_notional *= max(0.25, min(2.0, kelly_fraction))
        quantity = base_notional / price
        return quantity

    def calculate_stop_loss(self, entry_price: float, side: str = "long") -> float:
        if side == "long":
            return entry_price * (1 - config.STOP_LOSS_PCT)
        return entry_price * (1 + config.STOP_LOSS_PCT)

    def calculate_take_profit(self, entry_price: float, side: str = "long") -> float:
        if side == "long":
            return entry_price * (1 + config.TAKE_PROFIT_PCT)
        return entry_price * (1 - config.TAKE_PROFIT_PCT)

    def open_position(self, symbol: str, price: float, quantity: float,
                      strategy_name: str, trade_id: str, side: str = "long",
                      leverage: float = 1.0, regime: str = "") -> Position:
        leverage = min(leverage, config.MAX_LEVERAGE)
        position = Position(
            symbol=symbol, side=side, entry_price=price, quantity=quantity,
            entry_time=datetime.now(timezone.utc),
            stop_loss=self.calculate_stop_loss(price, side),
            take_profit=self.calculate_take_profit(price, side),
            leverage=leverage, highest_price=price, lowest_price=price,
            strategy_name=strategy_name, trade_id=trade_id, regime=regime,
        )
        self.positions[symbol] = position
        margin = position.margin_used
        self.current_balance -= margin

        side_label = "LONG" if side == "long" else "SHORT"
        lev_label = f" x{leverage}" if leverage > 1 else ""
        logger.info(
            f"OPEN {side_label}{lev_label} {symbol} @ ${price:.4f} x {quantity:.6f} "
            f"(margin: ${margin:.2f}) — SL: ${position.stop_loss:.4f}, TP: ${position.take_profit:.4f}"
        )
        return position

    def close_position(self, symbol: str, exit_price: float, reason: str) -> Optional[dict]:
        if symbol not in self.positions:
            return None

        pos = self.positions.pop(symbol)

        if pos.side == "long":
            pnl = (exit_price - pos.entry_price) * pos.quantity
            pnl_pct = (exit_price - pos.entry_price) / pos.entry_price
        else:
            pnl = (pos.entry_price - exit_price) * pos.quantity * pos.leverage
            pnl_pct = (pos.entry_price - exit_price) / pos.entry_price

        self.current_balance += pos.margin_used + pnl
        self.daily_pnl += pnl
        self.total_pnl += pnl
        self.total_trades += 1

        if pnl >= 0:
            self.winning_trades += 1
        else:
            self.losing_trades += 1

        # V3: Track returns for risk metrics
        self._trade_returns.append(pnl_pct)
        self._update_portfolio_history()

        result = {
            "symbol": symbol, "side": pos.side, "leverage": pos.leverage,
            "entry_price": pos.entry_price, "exit_price": exit_price,
            "quantity": pos.quantity, "pnl": pnl, "pnl_pct": pnl_pct,
            "entry_time": pos.entry_time, "exit_time": datetime.now(timezone.utc),
            "strategy_name": pos.strategy_name, "reason": reason,
            "trade_id": pos.trade_id, "regime": pos.regime,
        }

        side_label = "LONG" if pos.side == "long" else "SHORT"
        logger.info(
            f"CLOSE {side_label} {symbol} @ ${exit_price:.4f} — "
            f"P&L: ${pnl:+.2f} ({pnl_pct:+.2%}) — {reason}"
        )
        return result

    def check_stops(self, symbol: str, current_price: float) -> Optional[str]:
        if symbol not in self.positions:
            return None
        pos = self.positions[symbol]
        if pos.side == "long":
            if current_price <= pos.stop_loss:
                return f"Stop-loss touché @ ${pos.stop_loss:.4f}"
            if current_price >= pos.take_profit:
                return f"Take-profit touché @ ${pos.take_profit:.4f}"
        else:
            if current_price >= pos.stop_loss:
                return f"Stop-loss SHORT touché @ ${pos.stop_loss:.4f}"
            if current_price <= pos.take_profit:
                return f"Take-profit SHORT touché @ ${pos.take_profit:.4f}"
        if pos.update_trailing_stop(current_price):
            return f"Trailing stop touché @ ${pos.trailing_stop:.4f}"
        return None

    def reset_daily(self):
        self.daily_pnl = 0.0
        self.daily_start_balance = self.portfolio_value
        self._daily_loss_halt = False
        logger.info(f"Reset journalier — Balance: ${self.daily_start_balance:.2f}")

    # ── V3: Risk-adjusted metrics ────────────────────────

    def _update_portfolio_history(self):
        """Met à jour l'historique du portfolio pour le drawdown."""
        pv = self.portfolio_value
        self._portfolio_history.append(pv)
        if pv > self._peak_portfolio:
            self._peak_portfolio = pv

    def get_risk_metrics(self) -> dict:
        """
        Calcule les métriques de risque ajustées:
        - Sharpe ratio: rendement moyen / écart-type des rendements
        - Sortino ratio: comme Sharpe mais ne pénalise que la volatilité baissière
        - Max drawdown: perte maximale depuis un pic
        - Profit factor: gains bruts / pertes brutes
        - Average win/loss ratio
        """
        returns = self._trade_returns

        # Sharpe Ratio (annualisé, approximé)
        if len(returns) >= 2:
            mean_ret = sum(returns) / len(returns)
            std_ret = math.sqrt(sum((r - mean_ret) ** 2 for r in returns) / (len(returns) - 1))
            # Annualisation approx: ~17520 cycles de 30s par an (365*24*2)
            sharpe = (mean_ret / std_ret) * math.sqrt(len(returns)) if std_ret > 0 else 0.0
        else:
            sharpe = 0.0
            mean_ret = 0.0

        # Sortino Ratio (ne pénalise que les retours négatifs)
        if len(returns) >= 2:
            negative_returns = [r for r in returns if r < 0]
            if negative_returns:
                downside_std = math.sqrt(
                    sum(r ** 2 for r in negative_returns) / len(negative_returns)
                )
                sortino = (mean_ret / downside_std) * math.sqrt(len(returns)) if downside_std > 0 else 0.0
            else:
                sortino = float("inf") if mean_ret > 0 else 0.0
        else:
            sortino = 0.0

        # Max Drawdown
        max_dd = 0.0
        peak = self.initial_balance
        for pv in self._portfolio_history:
            if pv > peak:
                peak = pv
            dd = (peak - pv) / peak if peak > 0 else 0
            if dd > max_dd:
                max_dd = dd

        # Profit Factor
        gross_wins = sum(r for r in returns if r > 0)
        gross_losses = abs(sum(r for r in returns if r < 0))
        profit_factor = gross_wins / gross_losses if gross_losses > 0 else float("inf") if gross_wins > 0 else 0.0

        # Average win / average loss
        wins = [r for r in returns if r > 0]
        losses = [r for r in returns if r < 0]
        avg_win = sum(wins) / len(wins) if wins else 0.0
        avg_loss = sum(losses) / len(losses) if losses else 0.0

        return {
            "sharpe_ratio": round(sharpe, 3),
            "sortino_ratio": round(min(sortino, 99.99), 3),
            "max_drawdown": round(max_dd, 5),
            "profit_factor": round(min(profit_factor, 99.99), 3),
            "avg_win_pct": round(avg_win * 100, 3),
            "avg_loss_pct": round(avg_loss * 100, 3),
            "total_returns": len(returns),
            "current_drawdown": round(
                (self._peak_portfolio - self.portfolio_value) / self._peak_portfolio
                if self._peak_portfolio > 0 else 0.0, 5
            ),
        }

    def get_stats(self) -> dict:
        return {
            "initial_balance": self.initial_balance,
            "current_balance": self.current_balance,
            "portfolio_value": self.portfolio_value,
            "total_pnl": self.total_pnl,
            "total_pnl_pct": self.total_pnl / self.initial_balance if self.initial_balance > 0 else 0,
            "daily_pnl": self.daily_pnl,
            "total_trades": self.total_trades,
            "winning_trades": self.winning_trades,
            "losing_trades": self.losing_trades,
            "win_rate": self.win_rate,
            "open_positions": self.open_position_count,
            "short_positions": self.short_count,
            "is_halted": self._daily_loss_halt,
        }
