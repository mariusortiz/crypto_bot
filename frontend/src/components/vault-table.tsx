"use client";

import { cn, formatAPY, formatUSD, chainColor } from "@/lib/utils";
import type { Vault } from "@/lib/api";

interface VaultTableProps {
  vaults: Vault[];
  showScore?: boolean;
  compact?: boolean;
}

export function VaultTable({ vaults, showScore = true, compact = false }: VaultTableProps) {
  if (!vaults.length) {
    return (
      <div className="text-center py-12 text-zinc-500">
        No vaults found. Run a collection cycle first.
      </div>
    );
  }

  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead>
          <tr className="text-left text-xs text-zinc-500 border-b border-zinc-800">
            <th className="pb-3 pl-4">Vault</th>
            <th className="pb-3">Chain</th>
            <th className="pb-3 text-right">APY</th>
            <th className="pb-3 text-right">TVL</th>
            {showScore && <th className="pb-3 text-right">Score</th>}
            {!compact && <th className="pb-3 text-right">Prediction</th>}
            <th className="pb-3 text-right pr-4">Type</th>
          </tr>
        </thead>
        <tbody>
          {vaults.map((vault) => (
            <tr
              key={vault.vault_id}
              className="border-b border-zinc-800/50 hover:bg-zinc-800/30 transition-colors"
            >
              <td className="py-3 pl-4">
                <div>
                  <p className="font-medium text-zinc-200 truncate max-w-[200px]">
                    {vault.name}
                  </p>
                  <p className="text-xs text-zinc-500">{vault.protocol}</p>
                </div>
              </td>
              <td className="py-3">
                <span
                  className={cn(
                    "text-xs px-2 py-0.5 rounded-full",
                    chainColor(vault.chain)
                  )}
                >
                  {vault.chain}
                </span>
              </td>
              <td className="py-3 text-right">
                <span
                  className={cn(
                    "font-mono font-medium",
                    vault.apy_total >= 20
                      ? "text-emerald-400"
                      : vault.apy_total >= 5
                      ? "text-blue-400"
                      : "text-zinc-400"
                  )}
                >
                  {formatAPY(vault.apy_total)}
                </span>
                {vault.apy_reward && vault.apy_reward > 0 && (
                  <p className="text-xs text-zinc-500">
                    {formatAPY(vault.apy_base)} + {formatAPY(vault.apy_reward)}
                  </p>
                )}
              </td>
              <td className="py-3 text-right font-mono text-zinc-400">
                {formatUSD(vault.tvl_usd)}
              </td>
              {showScore && (
                <td className="py-3 text-right">
                  <ScoreBar score={vault.composite_score} />
                </td>
              )}
              {!compact && (
                <td className="py-3 text-right">
                  {vault.prediction_direction && (
                    <span
                      className={cn(
                        "text-xs px-2 py-0.5 rounded-full",
                        vault.prediction_direction === "bullish"
                          ? "bg-emerald-500/15 text-emerald-400"
                          : vault.prediction_direction === "bearish"
                          ? "bg-red-500/15 text-red-400"
                          : "bg-zinc-700/50 text-zinc-500"
                      )}
                    >
                      {vault.prediction_direction}
                    </span>
                  )}
                </td>
              )}
              <td className="py-3 text-right pr-4">
                <div className="flex items-center justify-end gap-1.5">
                  {vault.is_stablecoin && (
                    <span className="text-xs px-1.5 py-0.5 rounded bg-blue-500/10 text-blue-400">
                      Stable
                    </span>
                  )}
                  {vault.il_risk === "yes" && (
                    <span className="text-xs px-1.5 py-0.5 rounded bg-yellow-500/10 text-yellow-400">
                      IL
                    </span>
                  )}
                </div>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function ScoreBar({ score }: { score: number }) {
  const width = Math.min(100, Math.max(0, score));
  const color =
    score >= 70
      ? "bg-emerald-500"
      : score >= 40
      ? "bg-blue-500"
      : "bg-orange-500";
  return (
    <div className="flex items-center gap-2 justify-end">
      <span className="text-xs font-mono text-zinc-400">{score?.toFixed(0)}</span>
      <div className="w-16 h-1.5 bg-zinc-800 rounded-full overflow-hidden">
        <div
          className={cn("h-full rounded-full", color)}
          style={{ width: `${width}%` }}
        />
      </div>
    </div>
  );
}
