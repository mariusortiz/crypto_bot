"use client";

import { useState } from "react";
import { Search, Filter, RefreshCw, Vault } from "lucide-react";
import { VaultTable } from "@/components/vault-table";
import { api, type Vault as VaultType } from "@/lib/api";
import { cn } from "@/lib/utils";

type Profile = "conservative" | "balanced" | "aggressive" | "degen";

export default function VaultsPage() {
  const [vaults, setVaults] = useState<VaultType[]>([]);
  const [profile, setProfile] = useState<Profile>("balanced");
  const [loading, setLoading] = useState(false);
  const [searchQuery, setSearchQuery] = useState("");
  const [chainFilter, setChainFilter] = useState<string>("all");
  const [stableOnly, setStableOnly] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const loadVaults = async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await api.getVaults(profile, 10000, 100);
      setVaults(data.vaults);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to load vaults");
    }
    setLoading(false);
  };

  const chains = ["all", ...Array.from(new Set(vaults.map((v) => v.chain)))];

  const filteredVaults = vaults.filter((v) => {
    if (searchQuery) {
      const q = searchQuery.toLowerCase();
      if (
        !v.name.toLowerCase().includes(q) &&
        !v.protocol.toLowerCase().includes(q) &&
        !v.symbol.toLowerCase().includes(q)
      )
        return false;
    }
    if (chainFilter !== "all" && v.chain !== chainFilter) return false;
    if (stableOnly && !v.is_stablecoin) return false;
    return true;
  });

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold text-white">Vault Explorer</h1>
          <p className="text-sm text-zinc-500 mt-1">
            Browse and filter scored vaults across all chains
          </p>
        </div>
        <button
          onClick={loadVaults}
          disabled={loading}
          className={cn(
            "flex items-center gap-2 px-4 py-2 rounded-lg text-sm font-medium",
            loading
              ? "bg-zinc-700 text-zinc-400"
              : "bg-indigo-600 text-white hover:bg-indigo-500"
          )}
        >
          <RefreshCw className={cn("w-4 h-4", loading && "animate-spin")} />
          Load Vaults
        </button>
      </div>

      {error && (
        <div className="rounded-lg border border-red-500/30 bg-red-500/10 px-4 py-3 text-sm text-red-400">
          {error}
        </div>
      )}

      {/* Filters */}
      <div className="flex items-center gap-3 flex-wrap">
        {/* Search */}
        <div className="flex items-center gap-2 bg-zinc-800/50 rounded-lg px-3 py-2 flex-1 max-w-xs">
          <Search className="w-4 h-4 text-zinc-500" />
          <input
            type="text"
            placeholder="Search vaults..."
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            className="bg-transparent text-sm text-white outline-none w-full"
          />
        </div>

        {/* Profile */}
        <div className="flex bg-zinc-800/50 rounded-lg p-0.5">
          {(["conservative", "balanced", "aggressive", "degen"] as Profile[]).map(
            (p) => (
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
            )
          )}
        </div>

        {/* Chain filter */}
        <select
          value={chainFilter}
          onChange={(e) => setChainFilter(e.target.value)}
          className="bg-zinc-800/50 rounded-lg px-3 py-2 text-sm text-zinc-300 outline-none border-none"
        >
          {chains.map((c) => (
            <option key={c} value={c}>
              {c === "all" ? "All Chains" : c}
            </option>
          ))}
        </select>

        {/* Stablecoin filter */}
        <button
          onClick={() => setStableOnly(!stableOnly)}
          className={cn(
            "flex items-center gap-1.5 px-3 py-2 rounded-lg text-xs font-medium",
            stableOnly
              ? "bg-blue-500/15 text-blue-400"
              : "bg-zinc-800/50 text-zinc-500"
          )}
        >
          <Filter className="w-3.5 h-3.5" />
          Stablecoins only
        </button>

        {vaults.length > 0 && (
          <span className="text-xs text-zinc-500 ml-auto">
            {filteredVaults.length} of {vaults.length} vaults
          </span>
        )}
      </div>

      {/* Table */}
      {vaults.length > 0 ? (
        <div className="rounded-xl border border-zinc-800 bg-zinc-900/80">
          <VaultTable vaults={filteredVaults} />
        </div>
      ) : (
        <div className="text-center py-20">
          <div className="w-16 h-16 rounded-2xl bg-zinc-800 flex items-center justify-center mx-auto mb-4">
            <Vault className="w-8 h-8 text-zinc-600" />
          </div>
          <h3 className="text-lg font-medium text-zinc-400">No vaults loaded</h3>
          <p className="text-sm text-zinc-600 mt-2">
            Click &quot;Load Vaults&quot; to fetch and score vaults from all sources
          </p>
        </div>
      )}
    </div>
  );
}
