"""
Dashboard V2 — Génération d'un dashboard HTML avec régime, sentiment, shorts, discovery.
"""
from datetime import datetime, timezone
from jinja2 import Template
import config
from database import Database
from risk_manager import RiskManager
from utils import logger

DASHBOARD_TEMPLATE = """<!DOCTYPE html>
<html lang="fr">
<head>
    <meta charset="UTF-8">
    <meta http-equiv="refresh" content="{{ refresh }}">
    <title>Crypto Bot V2 — Dashboard</title>
    <style>
        * { margin: 0; padding: 0; box-sizing: border-box; }
        body { font-family: 'SF Mono', 'Fira Code', monospace; background: #0a0a0f; color: #e0e0e0; padding: 20px; }
        .header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 20px; border-bottom: 1px solid #222; padding-bottom: 15px; }
        .header h1 { font-size: 1.4em; color: #fff; }
        .badges { display: flex; gap: 8px; }
        .badge { padding: 3px 10px; border-radius: 4px; font-size: 0.7em; font-weight: bold; }
        .mode-paper { background: #1a3a2a; color: #4ade80; border: 1px solid #166534; }
        .mode-live { background: #3a1a1a; color: #f87171; border: 1px solid #991b1b; }
        .badge-futures { background: #2a1a3a; color: #c084fc; border: 1px solid #6b21a8; }
        .badge-regime { background: #1a2a3a; color: #60a5fa; border: 1px solid #1d4ed8; }
        .badge-sentiment { border: 1px solid #555; }
        .sentiment-fear { background: #3a2a1a; color: #fb923c; }
        .sentiment-greed { background: #1a3a1a; color: #4ade80; }
        .sentiment-neutral { background: #1a1a2e; color: #888; }
        .stats-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 12px; margin-bottom: 20px; }
        .stat-card { background: #111118; border: 1px solid #1e1e2e; border-radius: 8px; padding: 14px; }
        .stat-label { font-size: 0.7em; color: #888; text-transform: uppercase; letter-spacing: 1px; }
        .stat-value { font-size: 1.4em; font-weight: bold; margin-top: 4px; }
        .positive { color: #4ade80; }
        .negative { color: #f87171; }
        .neutral { color: #fbbf24; }
        .short-tag { color: #c084fc; font-size: 0.7em; font-weight: bold; }
        .long-tag { color: #4ade80; font-size: 0.7em; font-weight: bold; }
        h2 { font-size: 1em; margin: 20px 0 10px; color: #ccc; }
        table { width: 100%; border-collapse: collapse; background: #111118; border-radius: 8px; overflow: hidden; margin-bottom: 15px; }
        th { background: #1a1a2e; color: #888; text-transform: uppercase; font-size: 0.65em; letter-spacing: 1px; padding: 8px 10px; text-align: left; }
        td { padding: 7px 10px; border-top: 1px solid #1e1e2e; font-size: 0.8em; }
        tr:hover { background: #16162a; }
        .halted { background: #3a1a1a; border: 2px solid #991b1b; border-radius: 8px; padding: 12px; margin-bottom: 15px; text-align: center; color: #f87171; font-weight: bold; }
        .regime-section { display: flex; gap: 12px; flex-wrap: wrap; margin-bottom: 15px; }
        .regime-card { background: #111118; border: 1px solid #1e1e2e; border-radius: 8px; padding: 10px 14px; min-width: 140px; }
        .regime-label { font-size: 0.65em; color: #888; text-transform: uppercase; }
        .regime-value { font-size: 1.1em; font-weight: bold; margin-top: 2px; }
        .regime-bull { color: #4ade80; }
        .regime-bear { color: #f87171; }
        .regime-range { color: #fbbf24; }
        .regime-high_vol { color: #c084fc; }
        .strategy-bar { display: flex; align-items: center; gap: 6px; }
        .strategy-weight { height: 5px; background: #3b82f6; border-radius: 3px; }
        .footer { margin-top: 20px; padding-top: 12px; border-top: 1px solid #222; font-size: 0.7em; color: #555; text-align: center; }
    </style>
</head>
<body>
    <div class="header">
        <h1>Crypto Bot V2</h1>
        <div class="badges">
            <span class="badge {{ 'mode-paper' if paper_trading else 'mode-live' }}">
                {{ 'PAPER' if paper_trading else 'LIVE' }}
            </span>
            {% if futures_enabled %}
            <span class="badge badge-futures">FUTURES</span>
            {% endif %}
            {% if dominant_regime %}
            <span class="badge badge-regime">{{ dominant_regime|upper }}</span>
            {% endif %}
            {% if sentiment_label %}
            <span class="badge badge-sentiment {{ sentiment_class }}">F&amp;G: {{ sentiment_value }} ({{ sentiment_label }})</span>
            {% endif %}
        </div>
    </div>

    {% if is_halted %}
    <div class="halted">BOT EN PAUSE &mdash; Perte journali&egrave;re maximum atteinte</div>
    {% endif %}

    <div class="stats-grid">
        <div class="stat-card">
            <div class="stat-label">Portfolio</div>
            <div class="stat-value">${{ "%.2f"|format(portfolio_value) }}</div>
        </div>
        <div class="stat-card">
            <div class="stat-label">P&amp;L Total</div>
            <div class="stat-value {{ 'positive' if total_pnl >= 0 else 'negative' }}">
                {{ "%+.2f"|format(total_pnl) }}$ ({{ "%+.1f"|format(total_pnl_pct * 100) }}%)
            </div>
        </div>
        <div class="stat-card">
            <div class="stat-label">P&amp;L Jour</div>
            <div class="stat-value {{ 'positive' if daily_pnl >= 0 else 'negative' }}">
                {{ "%+.2f"|format(daily_pnl) }}$
            </div>
        </div>
        <div class="stat-card">
            <div class="stat-label">Win Rate</div>
            <div class="stat-value {{ 'positive' if win_rate >= 0.5 else 'negative' }}">
                {{ "%.1f"|format(win_rate * 100) }}%
            </div>
        </div>
        <div class="stat-card">
            <div class="stat-label">Trades</div>
            <div class="stat-value">{{ total_trades }}</div>
        </div>
        <div class="stat-card">
            <div class="stat-label">Positions</div>
            <div class="stat-value">{{ open_positions }} <span class="short-tag">{% if short_positions %}({{ short_positions }}S){% endif %}</span></div>
        </div>
        <div class="stat-card">
            <div class="stat-label">Paires actives</div>
            <div class="stat-value">{{ active_pairs }}</div>
        </div>
    </div>

    {% if regimes %}
    <h2>R&eacute;gimes de march&eacute;</h2>
    <div class="regime-section">
        {% for symbol, regime in regimes.items() %}
        <div class="regime-card">
            <div class="regime-label">{{ symbol }}</div>
            <div class="regime-value regime-{{ regime }}">{{ regime|upper }}</div>
        </div>
        {% endfor %}
    </div>
    {% endif %}

    {% if positions %}
    <h2>Positions ouvertes</h2>
    <table>
        <thead>
            <tr><th>Symbole</th><th>Side</th><th>Entr&eacute;e</th><th>Actuel</th><th>P&amp;L</th><th>SL</th><th>TP</th><th>Strat&eacute;gie</th></tr>
        </thead>
        <tbody>
            {% for p in positions %}
            <tr>
                <td><strong>{{ p.symbol }}</strong></td>
                <td><span class="{{ 'long-tag' if p.side == 'long' else 'short-tag' }}">{{ p.side|upper }}{% if p.leverage > 1 %} x{{ p.leverage }}{% endif %}</span></td>
                <td>${{ "%.4f"|format(p.entry_price) }}</td>
                <td>${{ "%.4f"|format(p.current_price) }}</td>
                <td class="{{ 'positive' if p.pnl >= 0 else 'negative' }}">{{ "%+.2f"|format(p.pnl) }}$ ({{ "%+.1f"|format(p.pnl_pct * 100) }}%)</td>
                <td>${{ "%.4f"|format(p.stop_loss) }}</td>
                <td>${{ "%.4f"|format(p.take_profit) }}</td>
                <td>{{ p.strategy_name }}</td>
            </tr>
            {% endfor %}
        </tbody>
    </table>
    {% endif %}

    <h2>Performance par strat&eacute;gie</h2>
    <table>
        <thead>
            <tr><th>Strat&eacute;gie</th><th>Trades</th><th>Win Rate</th><th>P&amp;L</th><th>PF</th><th>Poids</th></tr>
        </thead>
        <tbody>
            {% for name, s in strategy_stats.items() %}
            <tr>
                <td><strong>{{ name }}</strong></td>
                <td>{{ s.total_trades }}</td>
                <td class="{{ 'positive' if s.win_rate >= 0.5 else 'negative' }}">{{ "%.1f"|format(s.win_rate * 100) }}%</td>
                <td class="{{ 'positive' if s.total_pnl >= 0 else 'negative' }}">{{ "%+.2f"|format(s.total_pnl) }}$</td>
                <td>{{ "%.2f"|format(s.profit_factor) }}</td>
                <td>
                    <div class="strategy-bar">
                        <div class="strategy-weight" style="width: {{ (s.weight / max_weight * 80)|int }}px"></div>
                        {{ "%.2f"|format(s.weight) }}
                    </div>
                </td>
            </tr>
            {% endfor %}
        </tbody>
    </table>

    <h2>Trades r&eacute;cents</h2>
    <table>
        <thead>
            <tr><th>ID</th><th>Symbole</th><th>Side</th><th>Entr&eacute;e</th><th>Sortie</th><th>P&amp;L</th><th>Strat&eacute;gie</th><th>Raison</th></tr>
        </thead>
        <tbody>
            {% for t in recent_trades %}
            <tr>
                <td>{{ t.trade_id[:10] }}</td>
                <td><strong>{{ t.symbol }}</strong></td>
                <td><span class="{{ 'long-tag' if t.side == 'long' else 'short-tag' }}">{{ t.side|upper }}</span></td>
                <td>${{ "%.4f"|format(t.entry_price) }}</td>
                <td>{{ ("$%.4f"|format(t.exit_price)) if t.exit_price else '...' }}</td>
                <td class="{{ 'positive' if (t.pnl or 0) >= 0 else 'negative' }}">
                    {{ ("%+.2f"|format(t.pnl)) if t.pnl is not none else '...' }}$
                </td>
                <td>{{ t.strategy_name }}</td>
                <td>{{ t.reason or 'En cours' }}</td>
            </tr>
            {% endfor %}
        </tbody>
    </table>

    <div class="footer">
        Derni&egrave;re mise &agrave; jour : {{ last_update }} &bull; Refresh : {{ refresh }}s &bull; V2
    </div>
</body>
</html>"""


class Dashboard:
    """Génère le dashboard HTML V2."""

    def __init__(self, database: Database):
        self.db = database
        self.template = Template(DASHBOARD_TEMPLATE)

    def generate(self, risk_manager: RiskManager, strategy_weights: dict[str, float],
                 current_prices: dict[str, float] = None,
                 current_regimes: dict[str, str] = None,
                 current_sentiment: dict = None) -> str:
        """Génère et sauvegarde le dashboard HTML V2."""
        stats = risk_manager.get_stats()
        strategy_stats = self.db.get_strategy_stats()
        recent_trades = self.db.get_recent_trades(limit=20)
        current_prices = current_prices or {}
        current_regimes = current_regimes or {}
        current_sentiment = current_sentiment or {}

        # Ajouter les poids aux stats des stratégies
        for name in strategy_weights:
            if name not in strategy_stats:
                strategy_stats[name] = {
                    "total_trades": 0, "winning_trades": 0, "total_pnl": 0,
                    "avg_pnl": 0, "win_rate": 0, "profit_factor": 0,
                }
            strategy_stats[name]["weight"] = strategy_weights.get(name, 1.0)

        for name in list(strategy_stats.keys()):
            if "weight" not in strategy_stats[name]:
                strategy_stats[name]["weight"] = strategy_weights.get(name, 1.0)

        max_weight = max((s.get("weight", 1) for s in strategy_stats.values()), default=1)

        # Positions ouvertes — long ET short
        positions = []
        for symbol, pos in risk_manager.positions.items():
            price = current_prices.get(symbol, pos.entry_price)
            if pos.side == "long":
                pnl = (price - pos.entry_price) * pos.quantity
                pnl_pct = (price - pos.entry_price) / pos.entry_price
            else:
                pnl = (pos.entry_price - price) * pos.quantity * pos.leverage
                pnl_pct = (pos.entry_price - price) / pos.entry_price
            positions.append({
                "symbol": symbol,
                "side": pos.side,
                "leverage": pos.leverage,
                "entry_price": pos.entry_price,
                "current_price": price,
                "pnl": pnl,
                "pnl_pct": pnl_pct,
                "stop_loss": pos.stop_loss,
                "take_profit": pos.take_profit,
                "strategy_name": pos.strategy_name,
            })

        # Sentiment
        fng_value = current_sentiment.get("value", 0)
        fng_label = current_sentiment.get("label", "")
        if fng_value < 35:
            sentiment_class = "sentiment-fear"
        elif fng_value > 65:
            sentiment_class = "sentiment-greed"
        else:
            sentiment_class = "sentiment-neutral"

        # Régime dominant
        regimes_list = list(current_regimes.values())
        dominant_regime = max(set(regimes_list), key=regimes_list.count) if regimes_list else ""

        html = self.template.render(
            paper_trading=config.PAPER_TRADING,
            futures_enabled=config.ENABLE_FUTURES,
            portfolio_value=stats["portfolio_value"],
            total_pnl=stats["total_pnl"],
            total_pnl_pct=stats["total_pnl_pct"],
            daily_pnl=stats["daily_pnl"],
            win_rate=stats["win_rate"],
            total_trades=stats["total_trades"],
            open_positions=stats["open_positions"],
            short_positions=stats["short_positions"],
            is_halted=stats["is_halted"],
            active_pairs=len(config.TRADING_PAIRS),
            positions=positions,
            strategy_stats=strategy_stats,
            max_weight=max_weight,
            recent_trades=recent_trades,
            regimes=current_regimes,
            dominant_regime=dominant_regime,
            sentiment_value=fng_value,
            sentiment_label=fng_label,
            sentiment_class=sentiment_class,
            last_update=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
            refresh=config.DASHBOARD_REFRESH_SECONDS,
        )

        with open(config.DASHBOARD_PATH, "w") as f:
            f.write(html)

        return html
