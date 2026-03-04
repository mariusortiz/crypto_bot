"""
╔══════════════════════════════════════════════════════════════╗
║  OPTUNA HYPERPARAMETER OPTIMIZER                             ║
║                                                              ║
║  Optimise automatiquement tous les paramètres du bot         ║
║  en maximisant le Sharpe ratio sur les backtests.            ║
║                                                              ║
║  Usage:                                                      ║
║    python optimizer.py                                       ║
║    python optimizer.py --trials 200 --period bull             ║
║    python optimizer.py --period crash --metric sortino        ║
╚══════════════════════════════════════════════════════════════╝
"""
import sys
import json
import copy
import argparse
from datetime import datetime, timezone, timedelta
from typing import Optional

try:
    import optuna
    from optuna.samplers import TPESampler
    OPTUNA_AVAILABLE = True
except ImportError:
    OPTUNA_AVAILABLE = False

import config
from utils import logger


# ═══════════════════════════════════════════════════════
# PARAMETER SEARCH SPACE
# ═══════════════════════════════════════════════════════

def suggest_params(trial) -> dict:
    """
    Define the hyperparameter search space.
    Each parameter has a reasonable range based on domain knowledge.
    """
    params = {}

    # ── Risk Management ──
    params["STOP_LOSS_PCT"] = trial.suggest_float("STOP_LOSS_PCT", 0.01, 0.05, step=0.005)
    params["TAKE_PROFIT_PCT"] = trial.suggest_float("TAKE_PROFIT_PCT", 0.03, 0.15, step=0.01)
    params["TRAILING_STOP_ACTIVATION"] = trial.suggest_float("TRAILING_STOP_ACTIVATION", 0.015, 0.06, step=0.005)
    params["TRAILING_STOP_PCT"] = trial.suggest_float("TRAILING_STOP_PCT", 0.005, 0.025, step=0.005)
    params["MAX_POSITION_PCT"] = trial.suggest_float("MAX_POSITION_PCT", 0.05, 0.20, step=0.01)
    params["MAX_CONCURRENT_POSITIONS"] = trial.suggest_int("MAX_CONCURRENT_POSITIONS", 3, 8)

    # ── Signal Thresholds ──
    params["MIN_CONFIDENCE"] = trial.suggest_float("MIN_CONFIDENCE", 0.45, 0.75, step=0.05)

    # ── Anti-churning ──
    params["COOLDOWN_CANDLES"] = trial.suggest_int("COOLDOWN_CANDLES", 4, 24)
    params["MIN_HOLDING_CANDLES"] = trial.suggest_int("MIN_HOLDING_CANDLES", 2, 12)

    # ── Strategy Weights ──
    params["W_ichimoku"] = trial.suggest_float("W_ichimoku", 0.5, 2.0, step=0.1)
    params["W_sr_breakout"] = trial.suggest_float("W_sr_breakout", 0.5, 2.0, step=0.1)
    params["W_relative_strength"] = trial.suggest_float("W_relative_strength", 0.3, 1.5, step=0.1)
    params["W_trend_ema50_200"] = trial.suggest_float("W_trend_ema50_200", 0.3, 1.5, step=0.1)
    params["W_volume_momentum"] = trial.suggest_float("W_volume_momentum", 0.3, 1.5, step=0.1)
    params["W_macd_cross"] = trial.suggest_float("W_macd_cross", 0.3, 1.5, step=0.1)

    # ── Multi-Timeframe ──
    params["MTF_CONFIRMATION_BOOST"] = trial.suggest_float("MTF_CONFIRMATION_BOOST", 1.0, 1.5, step=0.05)
    params["MTF_CONTRADICTION_PENALTY"] = trial.suggest_float("MTF_CONTRADICTION_PENALTY", 0.4, 0.8, step=0.05)

    # ── Trailing Stages ──
    stage1_act = params["TRAILING_STOP_ACTIVATION"]
    stage1_trail = params["TRAILING_STOP_PCT"]
    stage2_act = trial.suggest_float("TRAIL_STAGE2_ACT", stage1_act + 0.01, 0.08, step=0.005)
    stage2_trail = trial.suggest_float("TRAIL_STAGE2_TRAIL", 0.004, stage1_trail, step=0.002)
    stage3_act = trial.suggest_float("TRAIL_STAGE3_ACT", stage2_act + 0.01, 0.12, step=0.005)
    stage3_trail = trial.suggest_float("TRAIL_STAGE3_TRAIL", 0.002, stage2_trail, step=0.002)
    params["TRAILING_STAGES"] = [
        (stage1_act, stage1_trail),
        (stage2_act, stage2_trail),
        (stage3_act, stage3_trail),
    ]

    return params


def apply_params(params: dict):
    """Apply a parameter set to the config module."""
    # Risk management
    config.STOP_LOSS_PCT = params.get("STOP_LOSS_PCT", config.STOP_LOSS_PCT)
    config.TAKE_PROFIT_PCT = params.get("TAKE_PROFIT_PCT", config.TAKE_PROFIT_PCT)
    config.TRAILING_STOP_ACTIVATION = params.get("TRAILING_STOP_ACTIVATION", config.TRAILING_STOP_ACTIVATION)
    config.TRAILING_STOP_PCT = params.get("TRAILING_STOP_PCT", config.TRAILING_STOP_PCT)
    config.MAX_POSITION_PCT = params.get("MAX_POSITION_PCT", config.MAX_POSITION_PCT)
    config.MAX_CONCURRENT_POSITIONS = params.get("MAX_CONCURRENT_POSITIONS", config.MAX_CONCURRENT_POSITIONS)

    # Signal thresholds
    config.MIN_CONFIDENCE = params.get("MIN_CONFIDENCE", config.MIN_CONFIDENCE)

    # Anti-churning
    config.COOLDOWN_CANDLES = params.get("COOLDOWN_CANDLES", config.COOLDOWN_CANDLES)
    config.MIN_HOLDING_CANDLES = params.get("MIN_HOLDING_CANDLES", config.MIN_HOLDING_CANDLES)

    # Strategy weights
    config.STRATEGY_WEIGHTS = {
        "ichimoku": params.get("W_ichimoku", 1.3),
        "sr_breakout": params.get("W_sr_breakout", 1.2),
        "relative_strength": params.get("W_relative_strength", 1.1),
        "trend_ema50_200": params.get("W_trend_ema50_200", 1.0),
        "volume_momentum": params.get("W_volume_momentum", 0.9),
        "macd_cross": params.get("W_macd_cross", 0.8),
    }

    # Multi-timeframe
    config.MTF_CONFIRMATION_BOOST = params.get("MTF_CONFIRMATION_BOOST", config.MTF_CONFIRMATION_BOOST)
    config.MTF_CONTRADICTION_PENALTY = params.get("MTF_CONTRADICTION_PENALTY", config.MTF_CONTRADICTION_PENALTY)

    # Trailing stages
    if "TRAILING_STAGES" in params:
        config.TRAILING_STAGES = params["TRAILING_STAGES"]


# ═══════════════════════════════════════════════════════
# OBJECTIVE FUNCTION
# ═══════════════════════════════════════════════════════

def create_objective(start_date: str, end_date: str, metric: str = "sharpe"):
    """
    Create an Optuna objective function that runs a backtest
    and returns the optimization metric.
    """
    def objective(trial):
        # Suggest parameters
        params = suggest_params(trial)

        # Apply to config
        apply_params(params)

        # Run backtest (import here to get fresh config each time)
        try:
            from backtest import Backtester
            bt = Backtester()
            results = bt.run(
                start_date=start_date,
                end_date=end_date,
                silent=True,  # Suppress output
            )

            if results is None:
                return -999  # Failed backtest

            # Extract metric
            if metric == "sharpe":
                score = results.get("sharpe_ratio", -999)
            elif metric == "sortino":
                score = results.get("sortino_ratio", -999)
            elif metric == "profit":
                score = results.get("total_pnl_pct", -999)
            elif metric == "calmar":
                # Calmar = annualized return / max drawdown
                pnl_pct = results.get("total_pnl_pct", 0)
                max_dd = results.get("max_drawdown", 1)
                score = (pnl_pct * 12) / max(abs(max_dd), 0.001)  # Annualize monthly
            elif metric == "combined":
                # Combined score: Sharpe + profit factor - drawdown penalty
                sharpe = results.get("sharpe_ratio", 0)
                pf = results.get("profit_factor", 0)
                dd = results.get("max_drawdown", 0)
                wr = results.get("win_rate", 0)
                score = sharpe * 0.4 + min(pf, 3) * 0.3 + wr * 0.1 - abs(dd) * 10 * 0.2
            else:
                score = results.get("sharpe_ratio", -999)

            # Prune clearly bad trials
            if results.get("total_trades", 0) < 5:
                return -999  # Too few trades

            # Log progress
            pnl = results.get("total_pnl", 0)
            trades = results.get("total_trades", 0)
            wr = results.get("win_rate", 0)

            logger.info(
                f"Trial #{trial.number}: {metric}={score:.3f} | "
                f"P&L=${pnl:+.2f} | Trades={trades} | WR={wr:.0%} | "
                f"SL={params['STOP_LOSS_PCT']:.3f} TP={params['TAKE_PROFIT_PCT']:.3f} "
                f"Conf={params['MIN_CONFIDENCE']:.2f}"
            )

            return score

        except Exception as e:
            logger.error(f"Trial #{trial.number} failed: {e}")
            return -999

    return objective


# ═══════════════════════════════════════════════════════
# MULTI-PERIOD OPTIMIZATION
# ═══════════════════════════════════════════════════════

PERIODS = {
    "bull": ("2025-09-01", "2025-10-31"),     # Marché haussier
    "crash": ("2026-02-01", "2026-03-03"),     # Crash / bear
    "recent": ("2026-01-01", "2026-03-03"),    # Période récente mixte
}


def run_multi_period_optimization(n_trials: int = 100, metric: str = "combined"):
    """
    Optimize across multiple market conditions.
    The objective averages performance across bull and crash periods
    to find robust parameters that work in all conditions.
    """
    if not OPTUNA_AVAILABLE:
        logger.error("Optuna non installé. pip install optuna")
        return None

    def multi_objective(trial):
        params = suggest_params(trial)
        apply_params(params)

        scores = []
        for period_name, (start, end) in PERIODS.items():
            try:
                from backtest import Backtester
                bt = Backtester()
                results = bt.run(start_date=start, end_date=end, silent=True)

                if results and results.get("total_trades", 0) >= 3:
                    sharpe = results.get("sharpe_ratio", -5)
                    pnl_pct = results.get("total_pnl_pct", -0.1)
                    dd = results.get("max_drawdown", -0.1)

                    # Score per period
                    period_score = sharpe * 0.5 + pnl_pct * 100 * 0.3 - abs(dd) * 100 * 0.2
                    scores.append(period_score)

                    logger.debug(
                        f"  {period_name}: Sharpe={sharpe:.2f} P&L={pnl_pct:+.2%} DD={dd:.2%}"
                    )
                else:
                    scores.append(-10)

            except Exception as e:
                logger.error(f"  {period_name} failed: {e}")
                scores.append(-10)

        # Average across periods (robust optimization)
        avg_score = sum(scores) / len(scores) if scores else -999

        logger.info(
            f"Trial #{trial.number}: avg_score={avg_score:.3f} | "
            f"Scores: {[f'{s:.2f}' for s in scores]}"
        )

        return avg_score

    # Create study
    study = optuna.create_study(
        study_name="crypto_bot_multi_period",
        direction="maximize",
        sampler=TPESampler(seed=42, n_startup_trials=20),
    )

    study.optimize(multi_objective, n_trials=n_trials, show_progress_bar=True)

    return study


# ═══════════════════════════════════════════════════════
# RESULTS & EXPORT
# ═══════════════════════════════════════════════════════

def format_results(study) -> str:
    """Format optimization results as readable text."""
    best = study.best_trial
    lines = []
    lines.append("=" * 60)
    lines.append("  OPTUNA OPTIMIZATION RESULTS")
    lines.append("=" * 60)
    lines.append(f"  Best score: {best.value:.4f}")
    lines.append(f"  Trial #: {best.number}")
    lines.append(f"  Total trials: {len(study.trials)}")
    lines.append("")
    lines.append("  Best parameters:")
    lines.append("  " + "-" * 40)

    for key, value in sorted(best.params.items()):
        if isinstance(value, float):
            lines.append(f"    {key}: {value:.4f}")
        else:
            lines.append(f"    {key}: {value}")

    lines.append("=" * 60)
    return "\n".join(lines)


def export_best_params(study, output_path: str = "best_params.json"):
    """Export best parameters to JSON file."""
    best = study.best_trial
    params = dict(best.params)
    params["_score"] = best.value
    params["_trial_number"] = best.number
    params["_optimized_at"] = datetime.now(timezone.utc).isoformat()

    # Reconstruct trailing stages
    if "TRAIL_STAGE2_ACT" in params:
        params["TRAILING_STAGES"] = [
            [params["TRAILING_STOP_ACTIVATION"], params["TRAILING_STOP_PCT"]],
            [params["TRAIL_STAGE2_ACT"], params["TRAIL_STAGE2_TRAIL"]],
            [params["TRAIL_STAGE3_ACT"], params["TRAIL_STAGE3_TRAIL"]],
        ]

    with open(output_path, "w") as f:
        json.dump(params, f, indent=2)

    logger.info(f"Best params exported to {output_path}")
    return params


def load_and_apply_best_params(path: str = "best_params.json"):
    """Load best parameters from JSON and apply to config."""
    try:
        with open(path, "r") as f:
            params = json.load(f)

        # Convert trailing stages from lists to tuples
        if "TRAILING_STAGES" in params:
            params["TRAILING_STAGES"] = [tuple(s) for s in params["TRAILING_STAGES"]]

        apply_params(params)
        logger.info(f"Best params chargés depuis {path} (score: {params.get('_score', 'N/A')})")
        return params

    except FileNotFoundError:
        logger.warning(f"Fichier {path} non trouvé")
        return None
    except Exception as e:
        logger.error(f"Erreur chargement params: {e}")
        return None


# ═══════════════════════════════════════════════════════
# CLI ENTRY POINT
# ═══════════════════════════════════════════════════════

def main():
    if not OPTUNA_AVAILABLE:
        print("❌ Optuna non installé. Lancez: pip install optuna")
        sys.exit(1)

    parser = argparse.ArgumentParser(description="Crypto Bot Hyperparameter Optimizer")
    parser.add_argument("--trials", type=int, default=100, help="Number of optimization trials")
    parser.add_argument("--period", type=str, default="multi",
                        choices=["bull", "crash", "recent", "multi"],
                        help="Market period to optimize for")
    parser.add_argument("--metric", type=str, default="combined",
                        choices=["sharpe", "sortino", "profit", "calmar", "combined"],
                        help="Metric to optimize")
    parser.add_argument("--start-date", type=str, help="Custom start date (YYYY-MM-DD)")
    parser.add_argument("--end-date", type=str, help="Custom end date (YYYY-MM-DD)")
    parser.add_argument("--output", type=str, default="best_params.json",
                        help="Output file for best parameters")
    args = parser.parse_args()

    print("=" * 60)
    print("  🔬 OPTUNA HYPERPARAMETER OPTIMIZER")
    print("=" * 60)
    print(f"  Trials: {args.trials}")
    print(f"  Period: {args.period}")
    print(f"  Metric: {args.metric}")
    print()

    # Suppress optuna info logs
    optuna.logging.set_verbosity(optuna.logging.WARNING)

    if args.period == "multi":
        study = run_multi_period_optimization(
            n_trials=args.trials,
            metric=args.metric,
        )
    else:
        if args.start_date and args.end_date:
            start, end = args.start_date, args.end_date
        elif args.period in PERIODS:
            start, end = PERIODS[args.period]
        else:
            print(f"Unknown period: {args.period}")
            sys.exit(1)

        print(f"  Date range: {start} → {end}")
        print()

        objective = create_objective(start, end, metric=args.metric)
        study = optuna.create_study(
            study_name=f"crypto_bot_{args.period}",
            direction="maximize",
            sampler=TPESampler(seed=42, n_startup_trials=15),
        )
        study.optimize(objective, n_trials=args.trials, show_progress_bar=True)

    if study:
        print()
        print(format_results(study))

        best_params = export_best_params(study, args.output)

        # Show top 5 trials
        print("\n  Top 5 trials:")
        trials = sorted(study.trials, key=lambda t: t.value if t.value else -999, reverse=True)
        for t in trials[:5]:
            print(f"    #{t.number}: score={t.value:.4f}")


if __name__ == "__main__":
    main()
