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
  PieChart,
  OctagonX,
} from "lucide-react";
import { useAccount } from "wagmi";
import { StatCard } from "@/components/stat-card";
import { VaultTable } from "@/components/vault-table";
import { AllocationPie } from "@/components/allocation-pie";
import { APYChart } from "@/components/apy-chart";
import { api, type CycleResult, type Vault, type VaultHistoryPoint, type EmergencyStatus } from "@/lib/api";
import { formatUSD, formatAPY, cn, profileColor } from "@/lib/utils";

type Profile = "conservative" | "balanced" | "aggressive" | "degen";

export default function Dashboard() {
  const { address, isConnected } = useAccount();
  const [profile, setProfile] = useState<Profile>("balanced");
  const [depositUsd, setDepositUsd] = useState(10000);
  const [loading, setLoading] = useState(false);
  const [cycleResult, setCycleResult] = useState<CycleResult | null>(null);
  const [vaults, setVaults] = useState<Vault[]>([]);
  const [regime, setRegime] = useState<string>("unknown");
  const [healthAlerts, setHealthAlerts] = useState(0);
  const [emergencyStatus, setEmergencyStatus] = useState<EmergencyStatus | null>(null);
  const [topVaultHistory, setTopVaultHistory] = useState<VaultHistoryPoint[]>([]);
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

      try {
        const estatus = await api.getEmergencyStatus();
        setEmergencyStatus(estatus);
      } catch {
        // Emergency status not available
      }

      // Fetch history for top allocation
      if (result.allocations.length > 0) {
        try {
          const hist = await api.getVaultHistory(result.allocations[0].vault_id, 30);
          setTopVaultHistory(hist.history);
        } catch {
          // History not available
        }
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

      {/* Emergency banner */}
      {emergencyStatus?.stopped && (
        <div className="rounded-lg border border-red-500/40 bg-red-500/10 px-4 py-3 flex items-center gap-3">
          <OctagonX className="w-5 h-5 text-red-400 flex-shrink-0" />
          <div className="flex-1">
            <p className="text-sm font-medium text-red-400">Emergency Stop Active</p>
            <p className="text-xs text-red-400/70 mt-0.5">
              {emergencyStatus.details || emergencyStatus.reason || "All execution halted"}
            </p>
          </div>
        </div>
      )}

      {/* Wallet connected banner */}
      {isConnected && address && (
        <div className="rounded-lg border border-indigo-500/20 bg-indigo-500/5 px-4 py-2 flex items-center gap-2">
          <Wallet className="w-4 h-4 text-indigo-400" />
          <span className="text-xs text-indigo-300 font-mono">
            {address.slice(0, 6)}...{address.slice(-4)}
          </span>
          <span className="text-xs text-zinc-500 ml-2">Connected — ready for execution</span>
        </div>
      )}

      {/* Allocations + Pie chart */}
      {cycleResult && cycleResult.allocations.length > 0 && (
        <div className="grid grid-cols-3 gap-4">
          {/* Allocation bars */}
          <div className="col-span-2 rounded-xl border border-zinc-800 bg-zinc-900/80">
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

          {/* Pie chart */}
          <div className="rounded-xl border border-zinc-800 bg-zinc-900/80">
            <div className="px-5 py-4 border-b border-zinc-800 flex items-center gap-2">
              <PieChart className="w-4 h-4 text-indigo-400" />
              <h2 className="font-semibold text-white">Distribution</h2>
            </div>
            <div className="p-5 flex items-center justify-center">
              <AllocationPie allocations={cycleResult.allocations} size={180} />
            </div>
          </div>
        </div>
      )}

      {/* APY History Chart */}
      {topVaultHistory.length > 0 && cycleResult && (
        <div className="rounded-xl border border-zinc-800 bg-zinc-900/80">
          <div className="px-5 py-4 border-b border-zinc-800 flex items-center gap-2">
            <TrendingUp className="w-4 h-4 text-indigo-400" />
            <h2 className="font-semibold text-white">
              APY History — {cycleResult.allocations[0]?.vault_name || "Top Vault"}
            </h2>
            <span className="text-xs text-zinc-500 ml-2">30 days</span>
          </div>
          <div className="p-5">
            <APYChart data={topVaultHistory} height={220} />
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
