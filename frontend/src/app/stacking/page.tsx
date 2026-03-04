"use client";

import { useState } from "react";
import {
  Layers,
  RefreshCw,
  Shield,
  TrendingUp,
  AlertTriangle,
  ArrowRight,
} from "lucide-react";
import { StatCard } from "@/components/stat-card";
import { api, type StackOpportunity } from "@/lib/api";
import { cn, formatAPY, formatUSD, chainColor } from "@/lib/utils";

type Profile = "balanced" | "aggressive" | "degen";

export default function StackingPage() {
  const [opportunities, setOpportunities] = useState<StackOpportunity[]>([]);
  const [profile, setProfile] = useState<Profile>("aggressive");
  const [depositUsd, setDepositUsd] = useState(10000);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [expandedId, setExpandedId] = useState<string | null>(null);

  const loadOpportunities = async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await api.getStackingOpportunities(profile, depositUsd, 30);
      setOpportunities(data.opportunities);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to load");
    }
    setLoading(false);
  };

  const avgBoost =
    opportunities.length > 0
      ? opportunities.reduce((sum, o) => sum + o.boost_pct, 0) / opportunities.length
      : 0;

  const avgHf =
    opportunities.length > 0
      ? opportunities.reduce((sum, o) => sum + o.health_factor, 0) / opportunities.length
      : 0;

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold text-white">Yield Stacking</h1>
          <p className="text-sm text-zinc-500 mt-1">
            Recursive lending opportunities — deposit, borrow, re-deposit
          </p>
        </div>
        <div className="flex items-center gap-3">
          <div className="flex bg-zinc-800/50 rounded-lg p-0.5">
            {(["balanced", "aggressive", "degen"] as Profile[]).map((p) => (
              <button
                key={p}
                onClick={() => setProfile(p)}
                className={cn(
                  "px-3 py-1.5 rounded-md text-xs font-medium capitalize",
                  profile === p
                    ? "bg-zinc-700 text-white"
                    : "text-zinc-500 hover:text-zinc-300"
                )}
              >
                {p}
              </button>
            ))}
          </div>
          <div className="flex items-center gap-1.5 bg-zinc-800/50 rounded-lg px-3 py-1.5">
            <span className="text-xs text-zinc-500">$</span>
            <input
              type="number"
              value={depositUsd}
              onChange={(e) => setDepositUsd(Number(e.target.value))}
              className="w-20 bg-transparent text-sm text-white outline-none"
            />
          </div>
          <button
            onClick={loadOpportunities}
            disabled={loading}
            className={cn(
              "flex items-center gap-2 px-4 py-2 rounded-lg text-sm font-medium",
              loading
                ? "bg-zinc-700 text-zinc-400"
                : "bg-indigo-600 text-white hover:bg-indigo-500"
            )}
          >
            <RefreshCw className={cn("w-4 h-4", loading && "animate-spin")} />
            Scan
          </button>
        </div>
      </div>

      {error && (
        <div className="rounded-lg border border-red-500/30 bg-red-500/10 px-4 py-3 text-sm text-red-400">
          {error}
        </div>
      )}

      {opportunities.length > 0 && (
        <>
          <div className="grid grid-cols-4 gap-4">
            <StatCard
              title="Opportunities"
              value={opportunities.length.toString()}
              subtitle="Viable stacking positions"
              icon={Layers}
            />
            <StatCard
              title="Avg. APY Boost"
              value={`+${avgBoost.toFixed(0)}%`}
              subtitle="Over base yield"
              icon={TrendingUp}
            />
            <StatCard
              title="Avg. Health Factor"
              value={avgHf.toFixed(2)}
              subtitle={`Min: ${profile === "degen" ? "1.15" : profile === "aggressive" ? "1.20" : "1.30"}`}
              icon={Shield}
            />
            <StatCard
              title="Best Net APY"
              value={formatAPY(opportunities[0]?.net_apy || 0)}
              subtitle={opportunities[0]?.vault_name.slice(0, 25) || ""}
              icon={TrendingUp}
            />
          </div>

          {/* Opportunities list */}
          <div className="space-y-3">
            {opportunities.map((opp) => (
              <div
                key={opp.vault_id}
                className="rounded-xl border border-zinc-800 bg-zinc-900/80 overflow-hidden"
              >
                <button
                  onClick={() =>
                    setExpandedId(expandedId === opp.vault_id ? null : opp.vault_id)
                  }
                  className="w-full px-5 py-4 flex items-center gap-4 hover:bg-zinc-800/30 transition-colors"
                >
                  <div className="flex-1 text-left">
                    <div className="flex items-center gap-2">
                      <span className="text-sm font-medium text-zinc-200">
                        {opp.vault_name}
                      </span>
                      <span
                        className={cn(
                          "text-xs px-2 py-0.5 rounded-full",
                          chainColor(opp.chain)
                        )}
                      >
                        {opp.chain}
                      </span>
                    </div>
                    <p className="text-xs text-zinc-500 mt-0.5">
                      {opp.protocol} / {opp.deposit_token}
                    </p>
                  </div>

                  {/* APY flow */}
                  <div className="flex items-center gap-3">
                    <div className="text-right">
                      <p className="text-xs text-zinc-500">Base</p>
                      <p className="text-sm font-mono text-zinc-400">
                        {formatAPY(opp.base_apy)}
                      </p>
                    </div>
                    <ArrowRight className="w-4 h-4 text-zinc-600" />
                    <div className="text-right">
                      <p className="text-xs text-zinc-500">Stacked</p>
                      <p className="text-sm font-mono text-emerald-400 font-bold">
                        {formatAPY(opp.net_apy)}
                      </p>
                    </div>
                    <span className="text-xs px-2 py-0.5 rounded-full bg-emerald-500/15 text-emerald-400">
                      +{opp.boost_pct.toFixed(0)}%
                    </span>
                  </div>

                  <div className="text-right w-20">
                    <p className="text-xs text-zinc-500">HF</p>
                    <p
                      className={cn(
                        "text-sm font-mono",
                        opp.health_factor >= 1.3
                          ? "text-emerald-400"
                          : opp.health_factor >= 1.2
                          ? "text-yellow-400"
                          : "text-red-400"
                      )}
                    >
                      {opp.health_factor.toFixed(2)}
                    </p>
                  </div>
                </button>

                {/* Expanded details */}
                {expandedId === opp.vault_id && (
                  <div className="px-5 pb-4 border-t border-zinc-800/50">
                    <div className="grid grid-cols-4 gap-4 mt-4 text-sm">
                      <div>
                        <p className="text-zinc-500 text-xs">Borrow Amount</p>
                        <p className="text-white font-mono">{formatUSD(opp.borrow_amount)}</p>
                      </div>
                      <div>
                        <p className="text-zinc-500 text-xs">Borrow Rate</p>
                        <p className="text-red-400 font-mono">{formatAPY(opp.borrow_rate)}</p>
                      </div>
                      <div>
                        <p className="text-zinc-500 text-xs">Spread</p>
                        <p className="text-blue-400 font-mono">{opp.spread.toFixed(1)}%</p>
                      </div>
                      <div>
                        <p className="text-zinc-500 text-xs">LTV</p>
                        <p className="text-white font-mono">{(opp.ltv * 100).toFixed(1)}%</p>
                      </div>
                    </div>
                    {opp.risk_notes.length > 0 && (
                      <div className="mt-4 space-y-1.5">
                        {opp.risk_notes.map((note, i) => (
                          <div key={i} className="flex items-start gap-2">
                            <AlertTriangle className="w-3.5 h-3.5 text-yellow-500 mt-0.5 shrink-0" />
                            <span className="text-xs text-zinc-400">{note}</span>
                          </div>
                        ))}
                      </div>
                    )}
                    {!opp.has_lending_market && (
                      <div className="mt-3 px-3 py-2 rounded-lg bg-yellow-500/10 border border-yellow-500/20">
                        <p className="text-xs text-yellow-400">
                          No lending market available on {opp.chain}. Would need alternative protocol.
                        </p>
                      </div>
                    )}
                  </div>
                )}
              </div>
            ))}
          </div>
        </>
      )}

      {!opportunities.length && !loading && (
        <div className="text-center py-20">
          <div className="w-16 h-16 rounded-2xl bg-zinc-800 flex items-center justify-center mx-auto mb-4">
            <Layers className="w-8 h-8 text-zinc-600" />
          </div>
          <h3 className="text-lg font-medium text-zinc-400">
            Yield Stacking Scanner
          </h3>
          <p className="text-sm text-zinc-600 mt-2 max-w-md mx-auto">
            Scan for recursive lending opportunities. Deposit into a yield vault,
            use receipt tokens as collateral, borrow and re-deposit for amplified returns.
          </p>
        </div>
      )}
    </div>
  );
}
