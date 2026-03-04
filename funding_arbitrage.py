"""
╔══════════════════════════════════════════════════════════════╗
║  FUNDING RATE ARBITRAGE MODULE V1                            ║
║                                                              ║
║  Stratégie market-neutral : Long Spot + Short Perpetual      ║
║  Earn funding rate payments every 8h (00:00/08:00/16:00 UTC) ║
║                                                              ║
║  MEXC fees:                                                  ║
║    Spot: 0.1% maker/taker                                    ║
║    Futures: 0% maker, 0.02% taker                            ║
║    Round-trip cost: ~0.24%                                   ║
║                                                              ║
║  Expected returns: 15-50% APR depending on market conditions ║
╚══════════════════════════════════════════════════════════════╝
"""
import ccxt
import uuid
import random
import requests
from datetime import datetime, timezone
from dataclasses import dataclass, field
from typing import Optional

import config
from utils import logger


# ═══════════════════════════════════════════════════════
# POSITION TRACKING
# ═══════════════════════════════════════════════════════

@dataclass
class ArbPosition:
    """Tracks a delta-neutral funding rate arbitrage position."""
    position_id: str
    symbol: str                  # Spot symbol, e.g., "BTC/USDT"
    perp_symbol: str             # Perp symbol, e.g., "BTC/USDT:USDT"
    spot_quantity: float
    perp_quantity: float
    spot_entry_price: float
    perp_entry_price: float
    usdt_invested: float         # Total USDT committed
    open_time: datetime
    total_funding_earned: float = 0.0
    funding_payments: int = 0
    total_fees_paid: float = 0.0
    last_funding_rate: float = 0.0
    status: str = "open"

    @property
    def net_pnl(self) -> float:
        return self.total_funding_earned - self.total_fees_paid

    @property
    def net_pnl_pct(self) -> float:
        if self.usdt_invested > 0:
            return self.net_pnl / self.usdt_invested
        return 0.0

    @property
    def annualized_return(self) -> float:
        if self.usdt_invested <= 0:
            return 0.0
        hours_held = max(1, (datetime.now(timezone.utc) - self.open_time).total_seconds() / 3600)
        return (self.net_pnl / self.usdt_invested) * (8760 / hours_held)

    @property
    def hours_held(self) -> float:
        return (datetime.now(timezone.utc) - self.open_time).total_seconds() / 3600


# ═══════════════════════════════════════════════════════
# FUNDING RATE ARBITRAGE ENGINE
# ═══════════════════════════════════════════════════════

class FundingRateArbitrage:
    """
    Funding Rate Arbitrage Engine.

    Scans for high positive funding rates across MEXC perpetuals,
    opens delta-neutral positions (long spot + short perp), and
    collects funding payments every 8 hours.

    In bull markets, funding rates are consistently positive (longs pay shorts),
    generating steady income on the short perp side while the spot position
    hedges the price risk.
    """

    # Fee structure for MEXC
    SPOT_TAKER_FEE = 0.001      # 0.1%
    FUTURES_TAKER_FEE = 0.0002  # 0.02%
    OPEN_COST_PCT = SPOT_TAKER_FEE + FUTURES_TAKER_FEE   # 0.12%
    CLOSE_COST_PCT = SPOT_TAKER_FEE + FUTURES_TAKER_FEE  # 0.12%
    ROUND_TRIP_COST = OPEN_COST_PCT + CLOSE_COST_PCT      # 0.24%

    def __init__(self, exchange_spot=None, paper_trading: bool = True):
        self.paper_trading = paper_trading

        # Spot exchange (reuse from DataEngine if provided)
        if exchange_spot:
            self.exchange_spot = exchange_spot
        else:
            self.exchange_spot = ccxt.mexc({
                "apiKey": config.MEXC_API_KEY,
                "secret": config.MEXC_SECRET,
                "options": {"defaultType": "spot"},
                "enableRateLimit": True,
            })

        # Futures exchange (separate instance for swap/perp)
        self.exchange_futures = ccxt.mexc({
            "apiKey": config.MEXC_API_KEY,
            "secret": config.MEXC_SECRET,
            "options": {"defaultType": "swap"},
            "enableRateLimit": True,
        })

        # State
        self.positions: dict[str, ArbPosition] = {}
        self.closed_positions: list[ArbPosition] = []
        self.total_funding_earned: float = 0.0
        self.total_fees_paid: float = 0.0
        self._funding_rate_cache: dict[str, dict] = {}
        self._last_scan_time: Optional[datetime] = None
        self._markets_loaded: bool = False

        mode = "PAPER" if paper_trading else "LIVE"
        logger.info(f"FundingRateArbitrage V1 initialisé — mode {mode}")

    def _ensure_markets(self):
        """Load futures markets if not already loaded."""
        if not self._markets_loaded:
            try:
                self.exchange_futures.load_markets()
                self._markets_loaded = True
                logger.info(f"Marchés futures chargés: {len(self.exchange_futures.markets)} contrats")
            except Exception as e:
                logger.error(f"Erreur chargement marchés futures: {e}")

    # ═══════════════════════════════════════════════════
    # SCANNING — Find high funding rate opportunities
    # ═══════════════════════════════════════════════════

    def scan_funding_rates(self) -> list[dict]:
        """
        Scan all MEXC perpetual contracts for funding rate opportunities.
        Uses MEXC native API (batch, single call) instead of CCXT
        since fetchFundingRates() is not supported for MEXC.
        Returns sorted list of pairs with rate > FUNDING_ARB_MIN_RATE.
        """
        self._ensure_markets()
        opportunities = []

        try:
            # Use MEXC native contract API for batch funding rate scan
            resp = requests.get(
                "https://contract.mexc.com/api/v1/contract/ticker",
                timeout=10
            )
            data = resp.json()

            if not data.get("success"):
                logger.error(f"MEXC contract API error: {data}")
                return []

            tickers = data["data"]

            for t in tickers:
                symbol_raw = t.get("symbol", "")
                rate = t.get("fundingRate")
                volume_24h = t.get("volume24", 0)

                if rate is None:
                    continue

                rate = float(rate)
                volume_24h = float(volume_24h) if volume_24h else 0

                # Only USDT-margined contracts
                if not symbol_raw.endswith("_USDT"):
                    continue

                # Only positive funding (long spot + short perp earns)
                if rate < config.FUNDING_ARB_MIN_RATE:
                    continue

                # Volume filter
                if volume_24h < config.FUNDING_ARB_MIN_VOLUME:
                    continue

                # Convert symbol format: BTC_USDT → BTC/USDT (spot), BTC/USDT:USDT (perp)
                base = symbol_raw.replace("_USDT", "")
                spot_symbol = f"{base}/USDT"
                perp_symbol = f"{base}/USDT:USDT"

                annualized = rate * 3 * 365 * 100
                last_price = float(t.get("lastPrice", 0) or 0)

                opportunities.append({
                    "perp_symbol": perp_symbol,
                    "spot_symbol": spot_symbol,
                    "funding_rate": rate,
                    "annualized_pct": annualized,
                    "daily_rate": rate * 3,
                    "volume_24h": volume_24h,
                    "last_price": last_price,
                })

                # Cache
                self._funding_rate_cache[perp_symbol] = {
                    "rate": rate,
                    "time": datetime.now(timezone.utc),
                }

            # Sort by funding rate (highest first)
            opportunities.sort(key=lambda x: x["funding_rate"], reverse=True)

            self._last_scan_time = datetime.now(timezone.utc)

            if opportunities:
                logger.info(f"📡 Funding scan: {len(opportunities)} opportunités (vol > ${config.FUNDING_ARB_MIN_VOLUME:,.0f})")
                for opp in opportunities[:5]:
                    logger.info(
                        f"  💰 {opp['spot_symbol']}: {opp['funding_rate']:.6f}/8h "
                        f"({opp['annualized_pct']:.1f}% APR) | Vol: ${opp['volume_24h']:,.0f}"
                    )
            else:
                logger.debug("Funding scan: aucune opportunité au-dessus du seuil")

            return opportunities

        except Exception as e:
            logger.error(f"Erreur scan funding rates: {e}")
            return []

    def get_funding_rate(self, perp_symbol: str) -> Optional[float]:
        """Get current funding rate for a specific perpetual contract."""
        try:
            data = self.exchange_futures.fetch_funding_rate(perp_symbol)
            rate = data.get("fundingRate")
            if rate is not None:
                self._funding_rate_cache[perp_symbol] = {
                    "rate": rate,
                    "time": datetime.now(timezone.utc),
                }
            return rate
        except Exception as e:
            logger.debug(f"Erreur fetch funding rate {perp_symbol}: {e}")
            cached = self._funding_rate_cache.get(perp_symbol)
            if cached:
                return cached["rate"]
            return None

    def _get_perp_volume(self, perp_symbol: str) -> float:
        """Get 24h volume for a perpetual contract."""
        try:
            ticker = self.exchange_futures.fetch_ticker(perp_symbol)
            return float(ticker.get("quoteVolume", 0) or 0)
        except Exception:
            return 0

    # ═══════════════════════════════════════════════════
    # POSITION MANAGEMENT — Open/Close delta-neutral
    # ═══════════════════════════════════════════════════

    def can_open_position(self, available_balance: float) -> tuple[bool, str]:
        """Check if we can open a new arb position."""
        if not config.FUNDING_ARB_ENABLED:
            return False, "Funding arbitrage désactivé"

        if len(self.positions) >= config.FUNDING_ARB_MAX_POSITIONS:
            return False, f"Max {config.FUNDING_ARB_MAX_POSITIONS} positions atteintes"

        total_invested = sum(p.usdt_invested for p in self.positions.values())
        max_alloc = available_balance * config.FUNDING_ARB_MAX_PORTFOLIO_PCT
        if total_invested >= max_alloc:
            return False, f"Allocation max ({config.FUNDING_ARB_MAX_PORTFOLIO_PCT:.0%}) atteinte"

        return True, "OK"

    def calculate_position_size(self, available_balance: float) -> float:
        """Calculate position size for a new arb position."""
        total_invested = sum(p.usdt_invested for p in self.positions.values())
        max_alloc = available_balance * config.FUNDING_ARB_MAX_PORTFOLIO_PCT
        remaining = max_alloc - total_invested

        size = min(
            available_balance * config.FUNDING_ARB_POSITION_PCT,
            remaining,
        )
        return max(0, size)

    def open_position(self, spot_symbol: str, perp_symbol: str,
                      usdt_amount: float, current_price: float) -> Optional[ArbPosition]:
        """
        Open a delta-neutral position:
        1. Buy on spot market (long)
        2. Short on perpetual market
        Price movements cancel out → earn funding rate.
        """
        if spot_symbol in self.positions:
            logger.warning(f"Position arb déjà ouverte pour {spot_symbol}")
            return None

        if usdt_amount < 10:
            logger.debug(f"Position trop petite: ${usdt_amount:.2f}")
            return None

        position_id = f"ARB-{uuid.uuid4().hex[:8]}"
        quantity = usdt_amount / current_price

        # Opening fees
        spot_fee = usdt_amount * self.SPOT_TAKER_FEE
        futures_fee = usdt_amount * self.FUTURES_TAKER_FEE
        total_open_fees = spot_fee + futures_fee

        if self.paper_trading:
            # Simulate small slippage
            spot_fill = current_price * (1 + random.uniform(0.0001, 0.0005))
            perp_fill = current_price * (1 - random.uniform(0.0001, 0.0005))
        else:
            try:
                # 1. Buy spot
                spot_order = self.exchange_spot.create_market_buy_order(
                    spot_symbol, quantity
                )
                spot_fill = float(spot_order.get("average", current_price))
                quantity = float(spot_order.get("filled", quantity))

                # 2. Short perpetual
                perp_order = self.exchange_futures.create_market_sell_order(
                    perp_symbol, quantity
                )
                perp_fill = float(perp_order.get("average", current_price))

            except Exception as e:
                logger.error(f"Erreur ouverture arb {spot_symbol}: {e}")
                # TODO: If one leg executed, close it immediately
                return None

        position = ArbPosition(
            position_id=position_id,
            symbol=spot_symbol,
            perp_symbol=perp_symbol,
            spot_quantity=quantity,
            perp_quantity=quantity,
            spot_entry_price=spot_fill if not self.paper_trading else current_price,
            perp_entry_price=perp_fill if not self.paper_trading else current_price,
            usdt_invested=usdt_amount,
            open_time=datetime.now(timezone.utc),
            total_fees_paid=total_open_fees,
        )

        self.positions[spot_symbol] = position
        self.total_fees_paid += total_open_fees

        logger.info(
            f"🔓 ARB OUVERT: {spot_symbol} | ${usdt_amount:.2f} | "
            f"Qty: {quantity:.6f} | Fees: ${total_open_fees:.4f}"
        )
        return position

    def close_position(self, spot_symbol: str, current_price: float,
                       reason: str = "") -> Optional[dict]:
        """Close both legs of an arb position."""
        if spot_symbol not in self.positions:
            return None

        position = self.positions[spot_symbol]

        # Closing fees
        close_value = position.spot_quantity * current_price
        spot_fee = close_value * self.SPOT_TAKER_FEE
        futures_fee = close_value * self.FUTURES_TAKER_FEE
        total_close_fees = spot_fee + futures_fee

        if self.paper_trading:
            spot_fill = current_price * (1 - random.uniform(0.0001, 0.0005))
            perp_fill = current_price * (1 + random.uniform(0.0001, 0.0005))
        else:
            try:
                # Close spot (sell)
                self.exchange_spot.create_market_sell_order(
                    spot_symbol, position.spot_quantity
                )
                # Close futures short (buy to cover)
                self.exchange_futures.create_market_buy_order(
                    position.perp_symbol, position.perp_quantity,
                    params={"reduceOnly": True}
                )
            except Exception as e:
                logger.error(f"Erreur fermeture arb {spot_symbol}: {e}")
                return None

        # Price P&L (should be ~0 for delta-neutral)
        spot_pnl = (current_price - position.spot_entry_price) * position.spot_quantity
        perp_pnl = (position.perp_entry_price - current_price) * position.perp_quantity
        price_pnl = spot_pnl + perp_pnl

        # Finalize position
        position.total_fees_paid += total_close_fees
        position.status = "closed"

        total_pnl = position.total_funding_earned + price_pnl - position.total_fees_paid
        total_pnl_pct = total_pnl / position.usdt_invested if position.usdt_invested > 0 else 0

        # Move to closed
        del self.positions[spot_symbol]
        self.closed_positions.append(position)
        self.total_fees_paid += total_close_fees

        emoji = "✅" if total_pnl >= 0 else "❌"
        logger.info(
            f"{emoji} ARB FERMÉ: {spot_symbol} | {reason} | "
            f"Funding: ${position.total_funding_earned:.4f} | "
            f"Price P&L: ${price_pnl:.4f} | "
            f"Fees: ${position.total_fees_paid:.4f} | "
            f"Net: ${total_pnl:+.4f} ({total_pnl_pct:+.2%}) | "
            f"Durée: {position.hours_held:.1f}h"
        )

        return {
            "symbol": spot_symbol,
            "total_pnl": total_pnl,
            "total_pnl_pct": total_pnl_pct,
            "funding_earned": position.total_funding_earned,
            "price_pnl": price_pnl,
            "fees_paid": position.total_fees_paid,
            "payments": position.funding_payments,
            "hours_held": position.hours_held,
            "reason": reason,
        }

    # ═══════════════════════════════════════════════════
    # FUNDING COLLECTION — Track payments
    # ═══════════════════════════════════════════════════

    def collect_funding(self, current_prices: dict[str, float]):
        """
        Check and record funding payments.
        MEXC pays funding at 00:00, 08:00, 16:00 UTC.

        In paper trading, we accumulate funding proportionally
        to the check interval to simulate realistic earnings.
        """
        now = datetime.now(timezone.utc)

        for symbol, position in list(self.positions.items()):
            try:
                rate = self.get_funding_rate(position.perp_symbol)
                if rate is None:
                    continue

                position.last_funding_rate = rate

                # Position value at current price
                price = current_prices.get(symbol, position.spot_entry_price)
                position_value = position.perp_quantity * price

                if self.paper_trading:
                    # Scale payment by check interval / 8h period
                    check_hours = config.FUNDING_ARB_CHECK_INTERVAL / 3600
                    scale = check_hours / 8.0
                    funding_payment = position_value * rate * scale
                else:
                    # Live: only collect near actual funding times
                    hour = now.hour
                    minute = now.minute
                    is_funding_time = (hour in (0, 8, 16) and minute < 6)
                    if not is_funding_time:
                        continue
                    funding_payment = position_value * rate

                if abs(funding_payment) > 0.000001:
                    position.total_funding_earned += funding_payment
                    position.funding_payments += 1
                    self.total_funding_earned += funding_payment

                    if position.funding_payments % 10 == 0 or abs(funding_payment) > 0.01:
                        logger.info(
                            f"💸 FUNDING {symbol}: rate={rate:.6f} | "
                            f"+${funding_payment:.4f} | "
                            f"Total: ${position.total_funding_earned:.4f} | "
                            f"Net: ${position.net_pnl:+.4f}"
                        )

            except Exception as e:
                logger.error(f"Erreur collection funding {symbol}: {e}")

    # ═══════════════════════════════════════════════════
    # MAIN MONITORING LOOP
    # ═══════════════════════════════════════════════════

    def run_cycle(self, available_balance: float, current_prices: dict[str, float]):
        """
        Main monitoring and management cycle.
        Called every TRADING_INTERVAL_SECONDS from the main bot.

        1. Collect funding on open positions
        2. Close positions where funding has dropped
        3. Scan for new opportunities
        4. Open new positions on best opportunities
        """
        if not config.FUNDING_ARB_ENABLED:
            return

        logger.debug("── Funding Arbitrage Cycle ──")

        # 1. Collect funding
        self.collect_funding(current_prices)

        # 2. Monitor existing positions — close if unfavorable
        for symbol in list(self.positions.keys()):
            position = self.positions[symbol]
            rate = position.last_funding_rate
            price = current_prices.get(symbol, position.spot_entry_price)

            # Close if funding turned negative (we'd be paying!)
            if rate < -0.00005:  # Small buffer to avoid noise
                self.close_position(symbol, price, "Funding rate négatif")
                continue

            # Close if rate dropped below exit threshold AND we're in profit
            if rate < config.FUNDING_ARB_EXIT_RATE and position.net_pnl > 0:
                self.close_position(
                    symbol, price,
                    f"Rate faible ({rate:.6f}) + profit réalisé (${position.net_pnl:.4f})"
                )
                continue

            # Close if held too long with rate near zero
            if position.hours_held > 168 and rate < config.FUNDING_ARB_MIN_RATE * 0.5:
                self.close_position(
                    symbol, price,
                    f"Position stale ({position.hours_held:.0f}h) + rate faible"
                )
                continue

        # 3. Check if we can open new positions
        can_open, msg = self.can_open_position(available_balance)
        if not can_open:
            return

        # 4. Scan for new opportunities (throttled to every 15 min)
        now = datetime.now(timezone.utc)
        should_scan = (
            self._last_scan_time is None
            or (now - self._last_scan_time).total_seconds() > 900
        )

        if not should_scan:
            return

        opportunities = self.scan_funding_rates()

        # 5. Open positions on best opportunities
        for opp in opportunities:
            can_open, msg = self.can_open_position(available_balance)
            if not can_open:
                break

            spot_symbol = opp["spot_symbol"]
            perp_symbol = opp["perp_symbol"]

            # Skip if already in this position
            if spot_symbol in self.positions:
                continue

            # Check perp volume (need sufficient liquidity)
            volume = self._get_perp_volume(perp_symbol)
            if volume < config.FUNDING_ARB_MIN_VOLUME:
                logger.debug(f"ARB skip {spot_symbol}: volume ${volume:,.0f} < ${config.FUNDING_ARB_MIN_VOLUME:,.0f}")
                continue

            # Get current price
            price = current_prices.get(spot_symbol)
            if not price:
                try:
                    ticker = self.exchange_spot.fetch_ticker(spot_symbol)
                    price = float(ticker.get("last", 0))
                except Exception:
                    continue

            if price <= 0:
                continue

            # Calculate position size
            position_size = self.calculate_position_size(available_balance)
            if position_size < 10:
                break

            # Cost-benefit check: will funding cover costs within MAX_DAYS_TO_BREAKEVEN?
            daily_funding = position_size * opp["daily_rate"]
            total_cost = position_size * self.ROUND_TRIP_COST
            days_to_breakeven = total_cost / daily_funding if daily_funding > 0 else 999

            if days_to_breakeven > config.FUNDING_ARB_MAX_DAYS_BREAKEVEN:
                logger.debug(
                    f"ARB skip {spot_symbol}: breakeven {days_to_breakeven:.1f}j "
                    f"> {config.FUNDING_ARB_MAX_DAYS_BREAKEVEN}j"
                )
                continue

            # Open!
            self.open_position(spot_symbol, perp_symbol, position_size, price)

            logger.info(
                f"📊 ARB: {spot_symbol} | Rate: {opp['funding_rate']:.6f}/8h "
                f"({opp['annualized_pct']:.1f}% APR) | "
                f"Est. daily: ${daily_funding:.4f} | "
                f"Breakeven: {days_to_breakeven:.1f}j"
            )

    # ═══════════════════════════════════════════════════
    # STATISTICS
    # ═══════════════════════════════════════════════════

    def get_stats(self) -> dict:
        """Comprehensive stats for the arbitrage module."""
        open_invested = sum(p.usdt_invested for p in self.positions.values())
        open_funding = sum(p.total_funding_earned for p in self.positions.values())
        open_fees = sum(p.total_fees_paid for p in self.positions.values())
        open_net = open_funding - open_fees

        closed_funding = sum(p.total_funding_earned for p in self.closed_positions)
        closed_fees = sum(p.total_fees_paid for p in self.closed_positions)
        closed_net = closed_funding - closed_fees

        total_net = open_net + closed_net

        return {
            "enabled": config.FUNDING_ARB_ENABLED,
            "open_positions": len(self.positions),
            "open_invested": open_invested,
            "open_funding_earned": open_funding,
            "open_net_pnl": open_net,
            "closed_count": len(self.closed_positions),
            "closed_net_pnl": closed_net,
            "total_net_pnl": total_net,
            "total_funding_earned": self.total_funding_earned,
            "total_fees_paid": self.total_fees_paid,
            "positions": {
                sym: {
                    "invested": p.usdt_invested,
                    "funding_earned": p.total_funding_earned,
                    "fees_paid": p.total_fees_paid,
                    "net_pnl": p.net_pnl,
                    "net_pnl_pct": f"{p.net_pnl_pct:+.2%}",
                    "last_rate": p.last_funding_rate,
                    "annualized": f"{p.annualized_return:.1%}",
                    "hours_held": f"{p.hours_held:.1f}h",
                    "payments": p.funding_payments,
                }
                for sym, p in self.positions.items()
            },
        }

    def get_total_invested(self) -> float:
        """Total USDT currently invested in arb positions."""
        return sum(p.usdt_invested for p in self.positions.values())

    def get_total_pnl(self) -> float:
        """Total net P&L across all open and closed positions."""
        open_pnl = sum(p.net_pnl for p in self.positions.values())
        closed_pnl = sum(
            p.total_funding_earned - p.total_fees_paid
            for p in self.closed_positions
        )
        return open_pnl + closed_pnl
