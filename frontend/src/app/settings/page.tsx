"use client";

import { useState, useEffect } from "react";
import { Globe, Info, Zap } from "lucide-react";
import { api, type ChainInfo, type ProfileInfo } from "@/lib/api";

export default function SettingsPage() {
  const [chains, setChains] = useState<Record<string, ChainInfo>>({});
  const [profiles, setProfiles] = useState<Record<string, ProfileInfo>>({});
  const [schedulerStatus, setSchedulerStatus] = useState<string>("unknown");

  useEffect(() => {
    const load = async () => {
      try {
        const [chainData, profileData, scheduler] = await Promise.all([
          api.getChains(),
          api.getProfiles(),
          api.getSchedulerStatus(),
        ]);
        setChains(chainData);
        setProfiles(profileData);
        setSchedulerStatus((scheduler as Record<string, string>).message || "unknown");
      } catch {
        // API may not be running
      }
    };
    load();
  }, []);

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-white">Settings</h1>
        <p className="text-sm text-zinc-500 mt-1">
          Configuration, supported chains, and profile parameters
        </p>
      </div>

      {/* API Status */}
      <div className="rounded-xl border border-zinc-800 bg-zinc-900/80 p-5">
        <h3 className="font-semibold text-white mb-4 flex items-center gap-2">
          <Info className="w-4 h-4 text-indigo-400" />
          API Status
        </h3>
        <div className="grid grid-cols-2 gap-4">
          <div>
            <p className="text-xs text-zinc-500">Backend URL</p>
            <p className="text-sm text-zinc-300 font-mono mt-1">
              {process.env.NEXT_PUBLIC_API_URL || "http://localhost:8001"}
            </p>
          </div>
          <div>
            <p className="text-xs text-zinc-500">Scheduler</p>
            <p className="text-sm text-zinc-300 mt-1">{schedulerStatus}</p>
          </div>
        </div>
      </div>

      {/* Chains */}
      <div className="rounded-xl border border-zinc-800 bg-zinc-900/80 p-5">
        <h3 className="font-semibold text-white mb-4 flex items-center gap-2">
          <Globe className="w-4 h-4 text-indigo-400" />
          Supported Chains ({Object.keys(chains).length})
        </h3>
        <div className="grid grid-cols-4 gap-3">
          {Object.entries(chains).map(([name, info]) => (
            <div
              key={name}
              className="rounded-lg border border-zinc-800 p-3 hover:bg-zinc-800/30 transition-colors"
            >
              <p className="text-sm font-medium text-zinc-200">{name}</p>
              <div className="mt-1 space-y-0.5">
                <p className="text-xs text-zinc-500">
                  Chain ID: {info.chain_id}
                </p>
                <p className="text-xs text-zinc-500">
                  Native: {info.native_symbol}
                </p>
              </div>
            </div>
          ))}
        </div>
      </div>

      {/* Profiles */}
      <div className="rounded-xl border border-zinc-800 bg-zinc-900/80 p-5">
        <h3 className="font-semibold text-white mb-4 flex items-center gap-2">
          <Zap className="w-4 h-4 text-indigo-400" />
          Risk Profiles
        </h3>
        <div className="grid grid-cols-2 gap-4">
          {Object.entries(profiles).map(([name, profile]) => (
            <div
              key={name}
              className="rounded-lg border border-zinc-800 p-4"
            >
              <p className="text-sm font-semibold text-white capitalize mb-3">
                {name}
              </p>
              <div className="space-y-2">
                <p className="text-xs text-zinc-500 font-semibold">Scoring Weights</p>
                {Object.entries(profile.weights).map(([key, val]) => (
                  <div key={key} className="flex items-center gap-2">
                    <span className="text-xs text-zinc-400 w-20 capitalize">
                      {key}
                    </span>
                    <div className="flex-1 h-1.5 bg-zinc-800 rounded-full overflow-hidden">
                      <div
                        className="h-full bg-indigo-500 rounded-full"
                        style={{ width: `${val * 100}%` }}
                      />
                    </div>
                    <span className="text-xs text-zinc-500 w-8 text-right font-mono">
                      {(val * 100).toFixed(0)}%
                    </span>
                  </div>
                ))}
              </div>
              <div className="mt-3 pt-3 border-t border-zinc-800 space-y-1">
                <p className="text-xs text-zinc-500 font-semibold">Constraints</p>
                {Object.entries(profile.constraints)
                  .filter(([k]) => !k.includes("aversion"))
                  .slice(0, 5)
                  .map(([key, val]) => (
                    <div key={key} className="flex justify-between text-xs">
                      <span className="text-zinc-500 capitalize">
                        {key.replace(/_/g, " ")}
                      </span>
                      <span className="text-zinc-300 font-mono">
                        {String(val)}
                      </span>
                    </div>
                  ))}
              </div>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
