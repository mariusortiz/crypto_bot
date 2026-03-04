"use client";

import { useState } from "react";
import {
  Activity,
  TrendingUp,
  Shield,
  Wallet,
  RefreshCw,
  Layers,
  AlertTriangle,
  BarChart3,
} from "lucide-react";
import { StatCard } from "@/components/stat-card";
import { VaultTable } from "@/components/vault-table";
import { api, type CycleResult, type Vault } from "@/lib/api";
import { formatUSD, formatAPY, cn, profileColor } from "@/lib/utils";

type Profile = "conservative" | "balanced" | "aggressive" | "degen";

export default function Dashboard() {
  const [profile, setProfile] = useState<Profile>("balanced");
  const [depositUsd, setDepositUsd] = useState(10000);
  const [loading, setLoading] = useState(false);
  const [cycleResult, setCycleResult] = useState<CycleResult | null>(null);
  const [vaults, setVaults] = useState<Vault[]>([]);
  const [regime, setRegime] = useState<string>("unknown");
  const [healthAlerts, setHealthAlerts] = useState(0);
  const [error, setError] = useState<string | null>(null);

  const runCycle = async () => {
    setLoading(true);
    setError(null);
    try {
      const result = await api.runCycle(profile, depositUsd);
      setCycleResult(result);

      const vaultData = await api.getVaults(profile, depositUsd, 20);
      setVaults(vaultData.vaults);

      try {
        const regimeData = await api.getRegime();
        setRegime(regimeData.regime);
      } catch {
        // Regime not available yet
      }

      try {
        const healthData = await api.getHealth();
        setHealthAlerts(healthData.critical);
      } catch {
        // Health not available
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to connect to API");
    }
    setLoading(false);
  };

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold text-white">Dashboard</h1>
          <p className="text-sm text-zinc-500 mt-1">
            AI-driven yield optimization across 8 chains
          </p>
        </div>
        <div className="flex items-center gap-3">
          {/* Profile selector */}
          <div className="flex bg-zinc-800/50 rounded-lg p-0.5">
            {(["conservative", "balanced", "aggressive", "degen"] as Profile[]).map(
              (p) => (
                <button
                  key={p}
                  onClick={() => setProfile(p)}
                  className={cn(
                    "px-3 py-1.5 rounded-md text-xs font-medium transition-colors capitalize",
                    profile === p
                      ? "bg-zinc-700 text-white"
                      : "text-zinc-500 hover:text-zinc-300"
                  )}
                >
                  {p}
                </button>
              )
            )}
          </div>

          {/* Deposit input */}
          <div className="flex items-center gap-1.5 bg-zinc-800/50 rounded-lg px-3 py-1.5">
            <span className="text-xs text-zinc-500">$</span>
            <input
              type="number"
              value={depositUsd}
              onChange={(e) => setDepositUsd(Number(e.target.value))}
              className="w-20 bg-transparent text-sm text-white outline-none"
            />
          </div>

          {/* Run button */}
          <button
            onClick={runCycle}
            disabled={loading}
            className={cn(
              "flex items-center gap-2 px-4 py-2 rounded-lg text-sm font-medium transition-colors",
              loading
                ? "bg-zinc-700 text-zinc-400 cursor-wait"
                : "bg-indigo-600 text-white hover:bg-indigo-500"
            )}
          >
            <RefreshCw className={cn("w-4 h-4", loading && "animate-spin")} />
            {loading ? "Running..." : "Run Cycle"}
          </button>
        </div>
      </div>

      {error && (
        <div className="rounded-lg border border-red-500/30 bg-red-500/10 px-4 py-3 text-sm text-red-400">
          {error}
        </div>
      )}

      {/* Stats grid */}
      <div className="grid grid-cols-4 gap-4">
        <StatCard
          title="Profile"
          value={profile.charAt(0).toUpperCase() + profile.slice(1)}
          subtitle={`Target: ${formatUSD(depositUsd)}`}
          icon={Wallet}
        />
        <StatCard
          title="Weighted APY"
          value={cycleResult ? formatAPY(cycleResult.weighted_apy) : "--"}
          subtitle={cycleResult ? `${cycleResult.allocations.length} positions` : "Run cycle first"}
          icon={TrendingUp}
          trend={cycleResult && cycleResult.weighted_apy > 10 ? "up" : "neutral"}
          trendValue={cycleResult ? `${cycleResult.vaults_scored} vaults scored` : undefined}
        />
        <StatCard
          title="Market Regime"
          value={regime.replace("_", " ").toUpperCase()}
          subtitle="AI-detected market state"
          icon={Activity}
        />
        <StatCard
          title="Health Alerts"
          value={healthAlerts > 0 ? `${healthAlerts} critical` : "All clear"}
          subtitle="Active monitoring"
          icon={healthAlerts > 0 ? AlertTriangle : Shield}
          trend={healthAlerts > 0 ? "down" : "up"}
          trendValue={healthAlerts > 0 ? "Action needed" : "No issues"}
        />
      </div>

      {/* Allocations */}
      {cycleResult && cycleResult.allocations.length > 0 && (
        <div className="rounded-xl border border-zinc-800 bg-zinc-900/80">
          <div className="px-5 py-4 border-b border-zinc-800 flex items-center justify-between">
            <div className="flex items-center gap-2">
              <BarChart3 className="w-4 h-4 text-indigo-400" />
              <h2 className="font-semibold text-white">
                Optimal Allocation
              </h2>
            </div>
            <span className={cn("text-sm font-medium", profileColor(profile))}>
              {profile} profile
            </span>
          </div>
          <div className="p-5">
            <div className="space-y-3">
              {cycleResult.allocations.map((alloc, i) => (
                <div
                  key={alloc.vault_id}
                  className="flex items-center gap-4"
                >
                  <div className="w-8 text-xs text-zinc-500 text-right font-mono">
                    #{i + 1}
                  </div>
                  <div className="flex-1">
                    <div className="flex items-center justify-between mb-1">
                      <div className="flex items-center gap-2">
                        <span className="text-sm font-medium text-zinc-200 truncate max-w-[250px]">
                          {alloc.vault_name}
                        </span>
                        <span className="text-xs text-zinc-500">
                          {alloc.chain} / {alloc.protocol}
                        </span>
                      </div>
                      <div className="flex items-center gap-4 text-sm">
                        <span className="text-emerald-400 font-mono">
                          {formatAPY(alloc.apy)}
                        </span>
                        <span className="text-white font-medium">
                          {formatUSD(alloc.amount_usd)}
                        </span>
                      </div>
                    </div>
                    <div className="w-full h-1.5 bg-zinc-800 rounded-full overflow-hidden">
                      <div
                        className="h-full bg-indigo-500 rounded-full"
                        style={{
                          width: `${(alloc.allocation_pct * 100).toFixed(0)}%`,
                        }}
                      />
                    </div>
                  </div>
                  <div className="w-12 text-right text-xs text-zinc-500 font-mono">
                    {(alloc.allocation_pct * 100).toFixed(0)}%
                  </div>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}

      {/* Top Vaults */}
      {vaults.length > 0 && (
        <div className="rounded-xl border border-zinc-800 bg-zinc-900/80">
          <div className="px-5 py-4 border-b border-zinc-800 flex items-center gap-2">
            <Layers className="w-4 h-4 text-indigo-400" />
            <h2 className="font-semibold text-white">Top Scored Vaults</h2>
            <span className="text-xs text-zinc-500 ml-2">
              {vaults.length} shown
            </span>
          </div>
          <VaultTable vaults={vaults} />
        </div>
      )}

      {/* Empty state */}
      {!cycleResult && !loading && (
        <div className="text-center py-20">
          <div className="w-16 h-16 rounded-2xl bg-zinc-800 flex items-center justify-center mx-auto mb-4">
            <Activity className="w-8 h-8 text-zinc-600" />
          </div>
          <h3 className="text-lg font-medium text-zinc-400">
            Ready to optimize
          </h3>
          <p className="text-sm text-zinc-600 mt-2 max-w-md mx-auto">
            Select your risk profile, set deposit amount, and click Run Cycle
            to collect vault data, score opportunities, and generate optimal
            allocation.
          </p>
        </div>
      )}
    </div>
  );
}
