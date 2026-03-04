"use client";

import { useState } from "react";
import {
  BrainCircuit,
  TrendingUp,
  TrendingDown,
  Activity,
  RefreshCw,
  Zap,
  BarChart3,
} from "lucide-react";
import { StatCard } from "@/components/stat-card";
import { api, type PredictionResult } from "@/lib/api";
import { cn, directionColor } from "@/lib/utils";

export default function PredictionsPage() {
  const [result, setResult] = useState<PredictionResult | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const runPredictions = async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await api.runPredictions();
      setResult(data);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to run predictions");
    }
    setLoading(false);
  };

  const regime = result?.regime;

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold text-white">Predictions & Regime</h1>
          <p className="text-sm text-zinc-500 mt-1">
            AI-powered yield forecasts and market regime detection
          </p>
        </div>
        <button
          onClick={runPredictions}
          disabled={loading}
          className={cn(
            "flex items-center gap-2 px-4 py-2 rounded-lg text-sm font-medium",
            loading
              ? "bg-zinc-700 text-zinc-400"
              : "bg-indigo-600 text-white hover:bg-indigo-500"
          )}
        >
          <RefreshCw className={cn("w-4 h-4", loading && "animate-spin")} />
          {loading ? "Analyzing..." : "Run Predictions"}
        </button>
      </div>

      {error && (
        <div className="rounded-lg border border-red-500/30 bg-red-500/10 px-4 py-3 text-sm text-red-400">
          {error}
        </div>
      )}

      {result && (
        <>
          {/* Stats */}
          <div className="grid grid-cols-4 gap-4">
            <StatCard
              title="Market Regime"
              value={regime?.regime?.replace("_", " ").toUpperCase() || "Unknown"}
              subtitle={`Confidence: ${((regime?.confidence || 0) * 100).toFixed(0)}%`}
              icon={Activity}
            />
            <StatCard
              title="Signals Generated"
              value={result.signals_generated.toLocaleString()}
              subtitle="Quantitative + AI"
              icon={BrainCircuit}
            />
            <StatCard
              title="Fused Predictions"
              value={result.fused_predictions.toLocaleString()}
              subtitle="Per-vault consensus"
              icon={Zap}
            />
            <StatCard
              title="Median APY"
              value={`${regime?.stats?.median_apy?.toFixed(1) || "--"}%`}
              subtitle={`${regime?.stats?.total_vaults || 0} vaults analyzed`}
              icon={BarChart3}
            />
          </div>

          {/* Regime detail */}
          {regime && regime.stats && (
            <div className="rounded-xl border border-zinc-800 bg-zinc-900/80 p-5">
              <h3 className="font-semibold text-white mb-4 flex items-center gap-2">
                <Activity className="w-4 h-4 text-indigo-400" />
                Regime Analysis
              </h3>
              <div className="grid grid-cols-5 gap-4">
                {Object.entries(regime.stats).map(([key, value]) => (
                  <div key={key} className="text-center">
                    <p className="text-lg font-bold text-white font-mono">
                      {typeof value === "number" ? value.toFixed(2) : value}
                    </p>
                    <p className="text-xs text-zinc-500 mt-1">
                      {key.replace(/_/g, " ")}
                    </p>
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* Top Bullish / Bearish */}
          <div className="grid grid-cols-2 gap-4">
            {/* Bullish */}
            <div className="rounded-xl border border-zinc-800 bg-zinc-900/80">
              <div className="px-5 py-4 border-b border-zinc-800 flex items-center gap-2">
                <TrendingUp className="w-4 h-4 text-emerald-400" />
                <h3 className="font-semibold text-white">Top Bullish Signals</h3>
              </div>
              <div className="p-4 space-y-2">
                {result.top_bullish && result.top_bullish.length > 0 ? (
                  result.top_bullish.slice(0, 10).map((s, i) => (
                    <div
                      key={i}
                      className="flex items-center justify-between py-2 px-3 rounded-lg hover:bg-zinc-800/50"
                    >
                      <span className="text-sm text-zinc-300 font-mono truncate max-w-[180px]">
                        {s.vault_id.slice(0, 8)}...
                      </span>
                      <div className="flex items-center gap-2">
                        <span className={cn("text-sm font-mono", directionColor(s.direction))}>
                          +{(s.score * 100).toFixed(0)}%
                        </span>
                      </div>
                    </div>
                  ))
                ) : (
                  <p className="text-sm text-zinc-500 text-center py-4">
                    No bullish signals
                  </p>
                )}
              </div>
            </div>

            {/* Bearish */}
            <div className="rounded-xl border border-zinc-800 bg-zinc-900/80">
              <div className="px-5 py-4 border-b border-zinc-800 flex items-center gap-2">
                <TrendingDown className="w-4 h-4 text-red-400" />
                <h3 className="font-semibold text-white">Top Bearish Signals</h3>
              </div>
              <div className="p-4 space-y-2">
                {result.top_bearish && result.top_bearish.length > 0 ? (
                  result.top_bearish.slice(0, 10).map((s, i) => (
                    <div
                      key={i}
                      className="flex items-center justify-between py-2 px-3 rounded-lg hover:bg-zinc-800/50"
                    >
                      <span className="text-sm text-zinc-300 font-mono truncate max-w-[180px]">
                        {s.vault_id.slice(0, 8)}...
                      </span>
                      <div className="flex items-center gap-2">
                        <span className={cn("text-sm font-mono", directionColor(s.direction))}>
                          {(s.score * 100).toFixed(0)}%
                        </span>
                      </div>
                    </div>
                  ))
                ) : (
                  <p className="text-sm text-zinc-500 text-center py-4">
                    No bearish signals
                  </p>
                )}
              </div>
            </div>
          </div>
        </>
      )}

      {/* Empty state */}
      {!result && !loading && (
        <div className="text-center py-20">
          <div className="w-16 h-16 rounded-2xl bg-zinc-800 flex items-center justify-center mx-auto mb-4">
            <BrainCircuit className="w-8 h-8 text-zinc-600" />
          </div>
          <h3 className="text-lg font-medium text-zinc-400">
            Prediction Engine
          </h3>
          <p className="text-sm text-zinc-600 mt-2 max-w-md mx-auto">
            Run the prediction engine to analyze yield trends using
            Ornstein-Uhlenbeck mean-reversion, TVL-APY modeling, and
            Claude AI governance analysis.
          </p>
        </div>
      )}
    </div>
  );
}
