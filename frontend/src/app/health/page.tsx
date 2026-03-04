"use client";

import { useState } from "react";
import {
  ShieldAlert,
  RefreshCw,
  AlertTriangle,
  AlertOctagon,
  Shield,
  Activity,
} from "lucide-react";
import { StatCard } from "@/components/stat-card";
import { api, type HealthAlert } from "@/lib/api";
import { cn, severityColor } from "@/lib/utils";

const alertTypeIcons: Record<string, typeof AlertTriangle> = {
  tvl_crash: AlertOctagon,
  apy_collapse: AlertTriangle,
  anomaly: AlertOctagon,
  depeg: AlertTriangle,
  health_factor: ShieldAlert,
};

const actionColors: Record<string, string> = {
  emergency_exit: "bg-red-500/15 text-red-400",
  emergency_deleverage: "bg-red-500/15 text-red-400",
  flag_rebalance: "bg-yellow-500/15 text-yellow-400",
  watch: "bg-zinc-700/50 text-zinc-400",
};

export default function HealthPage() {
  const [alerts, setAlerts] = useState<HealthAlert[]>([]);
  const [totalAlerts, setTotalAlerts] = useState(0);
  const [criticalCount, setCriticalCount] = useState(0);
  const [warningCount, setWarningCount] = useState(0);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const runHealth = async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await api.getHealth();
      setAlerts(data.alerts);
      setTotalAlerts(data.total_alerts);
      setCriticalCount(data.critical);
      setWarningCount(data.warnings);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to run health check");
    }
    setLoading(false);
  };

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold text-white">Health Monitor</h1>
          <p className="text-sm text-zinc-500 mt-1">
            Real-time risk monitoring — TVL crashes, APY collapse, exploits, depeg
          </p>
        </div>
        <button
          onClick={runHealth}
          disabled={loading}
          className={cn(
            "flex items-center gap-2 px-4 py-2 rounded-lg text-sm font-medium",
            loading
              ? "bg-zinc-700 text-zinc-400"
              : "bg-indigo-600 text-white hover:bg-indigo-500"
          )}
        >
          <RefreshCw className={cn("w-4 h-4", loading && "animate-spin")} />
          Run Health Check
        </button>
      </div>

      {error && (
        <div className="rounded-lg border border-red-500/30 bg-red-500/10 px-4 py-3 text-sm text-red-400">
          {error}
        </div>
      )}

      {totalAlerts > 0 && (
        <div className="grid grid-cols-4 gap-4">
          <StatCard
            title="Total Alerts"
            value={totalAlerts.toString()}
            icon={Activity}
          />
          <StatCard
            title="Critical"
            value={criticalCount.toString()}
            icon={AlertOctagon}
            className={criticalCount > 0 ? "border-red-500/30" : ""}
          />
          <StatCard
            title="Warnings"
            value={warningCount.toString()}
            icon={AlertTriangle}
            className={warningCount > 0 ? "border-yellow-500/30" : ""}
          />
          <StatCard
            title="Status"
            value={criticalCount === 0 ? "Healthy" : "Action Required"}
            icon={Shield}
            trend={criticalCount === 0 ? "up" : "down"}
            trendValue={criticalCount === 0 ? "No critical issues" : `${criticalCount} critical`}
          />
        </div>
      )}

      {/* Alerts list */}
      {alerts.length > 0 && (
        <div className="space-y-2">
          {alerts.map((alert, i) => {
            const Icon = alertTypeIcons[alert.alert_type] || AlertTriangle;
            return (
              <div
                key={i}
                className={cn(
                  "rounded-xl border bg-zinc-900/80 px-5 py-4 flex items-start gap-4",
                  alert.severity === "critical"
                    ? "border-red-500/30"
                    : alert.severity === "warning"
                    ? "border-yellow-500/20"
                    : "border-zinc-800"
                )}
              >
                <div
                  className={cn(
                    "w-8 h-8 rounded-lg flex items-center justify-center shrink-0 mt-0.5",
                    alert.severity === "critical"
                      ? "bg-red-500/15"
                      : alert.severity === "warning"
                      ? "bg-yellow-500/15"
                      : "bg-zinc-800"
                  )}
                >
                  <Icon
                    className={cn(
                      "w-4 h-4",
                      severityColor(alert.severity)
                    )}
                  />
                </div>
                <div className="flex-1 min-w-0">
                  <div className="flex items-center gap-2 flex-wrap">
                    <span
                      className={cn(
                        "text-xs font-medium uppercase",
                        severityColor(alert.severity)
                      )}
                    >
                      {alert.severity}
                    </span>
                    <span className="text-xs text-zinc-600">
                      {alert.alert_type.replace("_", " ")}
                    </span>
                    <span className="text-xs text-zinc-700 font-mono">
                      {alert.vault_id.slice(0, 8)}...
                    </span>
                  </div>
                  <p className="text-sm text-zinc-300 mt-1">
                    {alert.message}
                  </p>
                  <div className="mt-2">
                    <span
                      className={cn(
                        "text-xs px-2 py-0.5 rounded-full",
                        actionColors[alert.action] || "bg-zinc-700/50 text-zinc-400"
                      )}
                    >
                      {alert.action.replace("_", " ")}
                    </span>
                  </div>
                </div>
                <span className="text-xs text-zinc-600 shrink-0">
                  {new Date(alert.triggered_at).toLocaleTimeString()}
                </span>
              </div>
            );
          })}
        </div>
      )}

      {totalAlerts === 0 && alerts.length === 0 && !loading && (
        <div className="text-center py-20">
          <div className="w-16 h-16 rounded-2xl bg-zinc-800 flex items-center justify-center mx-auto mb-4">
            <Shield className="w-8 h-8 text-zinc-600" />
          </div>
          <h3 className="text-lg font-medium text-zinc-400">
            Health Monitor
          </h3>
          <p className="text-sm text-zinc-600 mt-2 max-w-md mx-auto">
            Run a health check to scan all tracked vaults for risk signals:
            TVL crashes, APY collapses, exploit patterns, and stablecoin depeg risks.
          </p>
        </div>
      )}
    </div>
  );
}
