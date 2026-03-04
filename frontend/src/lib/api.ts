/**
 * API client for YieldPilot backend.
 */

const API_BASE = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8001";
const API_V1 = `${API_BASE}/api/v1`;

async function fetchAPI<T>(path: string, options?: RequestInit): Promise<T> {
  const res = await fetch(`${API_V1}${path}`, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  if (!res.ok) {
    throw new Error(`API error: ${res.status} ${res.statusText}`);
  }
  return res.json();
}

// ── Types ─────────────────────────────────────────────

export interface Vault {
  vault_id: string;
  source: string;
  chain: string;
  protocol: string;
  name: string;
  symbol: string;
  apy_total: number;
  apy_base: number;
  apy_reward: number | null;
  tvl_usd: number;
  is_stablecoin: boolean;
  il_risk: string;
  composite_score: number;
  yield_score: number;
  stability_score: number;
  risk_score: number;
  momentum_score: number;
  prediction_score: number;
  prediction_direction?: string;
}

export interface Allocation {
  vault_id: string;
  vault_name: string;
  chain: string;
  protocol: string;
  allocation_pct: number;
  amount_usd: number;
  apy: number;
  composite_score: number;
}

export interface CycleResult {
  vaults_collected: number;
  vaults_scored: number;
  regime?: string;
  allocations: Allocation[];
  weighted_apy: number;
  total_deployed: number;
  profile: string;
}

export interface HealthAlert {
  alert_type: string;
  severity: string;
  vault_id: string;
  message: string;
  action: string;
  triggered_at: string;
  data: Record<string, unknown>;
}

export interface PredictionResult {
  regime: {
    regime: string;
    confidence: number;
    stats: Record<string, number>;
  };
  signals_generated: number;
  fused_predictions: number;
  top_bullish: Array<{ vault_id: string; score: number; direction: string }>;
  top_bearish: Array<{ vault_id: string; score: number; direction: string }>;
}

export interface StackOpportunity {
  vault_id: string;
  vault_name: string;
  chain: string;
  protocol: string;
  deposit_token: string;
  supply_apy: number;
  borrow_rate: number;
  spread: number;
  ltv: number;
  borrow_amount: number;
  total_earning: number;
  net_apy: number;
  base_apy: number;
  boost_pct: number;
  health_factor: number;
  min_health_factor: number;
  is_viable: boolean;
  has_lending_market: boolean;
  risk_notes: string[];
}

export interface ChainInfo {
  chain_id: number;
  native_symbol: string;
  block_explorer: string;
}

export interface ProfileInfo {
  weights: Record<string, number>;
  constraints: Record<string, unknown>;
}

export interface EmergencyStatus {
  stopped: boolean;
  reason: string | null;
  details: string;
  stopped_at: string | null;
  paused_chains: string[];
  paused_vaults: string[];
  recent_events: Array<{
    action: string;
    reason: string;
    details: string;
    timestamp: string;
    triggered_by: string;
  }>;
}

export interface WhitelistEntry {
  protocol: string;
  chains: string[];
  max_allocation_pct: number;
  audit_url: string;
  notes: string;
  added_at: string;
}

export interface BlacklistEntry {
  identifier: string;
  type: string;
  reason: string;
  auto_added: boolean;
  added_at: string;
  expires_at: string | null;
}

export interface VaultHistoryPoint {
  apy_total: number;
  apy_base: number;
  tvl_usd: number;
  timestamp: string;
}

// ── API Functions ─────────────────────────────────────

export const api = {
  // Data collection
  collect: () => fetchAPI<{ vaults_collected: number }>("/collect", { method: "POST" }),

  // Vaults
  getVaults: (profile = "balanced", depositUsd = 10000, limit = 50) =>
    fetchAPI<{ profile: string; count: number; vaults: Vault[] }>(
      `/vaults?profile=${profile}&deposit_usd=${depositUsd}&limit=${limit}`
    ),

  getDegenVaults: (depositUsd = 1000, limit = 30) =>
    fetchAPI<{ count: number; vaults: Vault[] }>(
      `/vaults/degen?deposit_usd=${depositUsd}&limit=${limit}`
    ),

  // Full cycle
  runCycle: (profile = "balanced", depositUsd = 10000) =>
    fetchAPI<CycleResult>(`/cycle?profile=${profile}&deposit_usd=${depositUsd}`, {
      method: "POST",
    }),

  // Allocation
  getAllocation: (profile = "balanced", depositUsd = 10000) =>
    fetchAPI<Record<string, unknown>>(
      `/allocate?profile=${profile}&deposit_usd=${depositUsd}`
    ),

  // Degen scanner
  degenScan: (depositUsd = 1000) =>
    fetchAPI<{ total_scanned: number; enter: number; opportunities: unknown[] }>(
      `/degen/scan?deposit_usd=${depositUsd}`
    ),

  // Predictions
  runPredictions: () =>
    fetchAPI<PredictionResult>("/predict", { method: "POST" }),

  getRegime: () =>
    fetchAPI<{ regime: string; confidence: number; stats: Record<string, number> }>("/regime"),

  getActiveSignals: (limit = 50) =>
    fetchAPI<{ total: number; signals: unknown[] }>(`/signals/active?limit=${limit}`),

  // Health
  getHealth: () =>
    fetchAPI<{ total_alerts: number; critical: number; warnings: number; alerts: HealthAlert[] }>(
      "/health"
    ),

  // Stacking
  getStackingOpportunities: (profile = "aggressive", depositUsd = 10000, limit = 20) =>
    fetchAPI<{ total_opportunities: number; opportunities: StackOpportunity[] }>(
      `/stacking/opportunities?profile=${profile}&deposit_usd=${depositUsd}&limit=${limit}`
    ),

  // Chains
  getChains: () => fetchAPI<Record<string, ChainInfo>>("/chains"),

  // Profiles
  getProfiles: () => fetchAPI<Record<string, ProfileInfo>>("/profiles"),

  // Market stats
  getStats: () => fetchAPI<Record<string, unknown>>("/stats"),

  // Scheduler
  getSchedulerStatus: () => fetchAPI<Record<string, unknown>>("/scheduler/status"),

  // Vault history
  getVaultHistory: (vaultId: string, days = 30) =>
    fetchAPI<{ vault_id: string; data_points: number; history: VaultHistoryPoint[] }>(
      `/vault/${vaultId}/history?days=${days}`
    ),

  // Emergency
  getEmergencyStatus: () => fetchAPI<EmergencyStatus>("/emergency/status"),
  triggerEmergency: (reason = "manual", details = "Manual stop") =>
    fetchAPI<EmergencyStatus>(
      `/emergency/trigger?reason=${reason}&details=${encodeURIComponent(details)}`,
      { method: "POST" }
    ),
  resumeEmergency: (reason = "Manual resume") =>
    fetchAPI<EmergencyStatus>(
      `/emergency/resume?reason=${encodeURIComponent(reason)}`,
      { method: "POST" }
    ),

  // Whitelist
  getWhitelist: () =>
    fetchAPI<{ whitelist: WhitelistEntry[] }>("/whitelist"),
  getBlacklist: () =>
    fetchAPI<{ blacklist: BlacklistEntry[] }>("/blacklist"),
  checkWhitelist: (vaultId: string, protocol: string, chain: string) =>
    fetchAPI<{ allowed: boolean }>(
      `/whitelist/check?vault_id=${vaultId}&protocol=${protocol}&chain=${chain}`
    ),

  // Notifications
  getNotificationHistory: (limit = 50) =>
    fetchAPI<{ notifications: unknown[] }>(`/notifications/history?limit=${limit}`),
  testNotification: () =>
    fetchAPI<{ sent_to: Record<string, boolean> }>("/notifications/test", { method: "POST" }),

  // Cache
  getCacheStatus: () =>
    fetchAPI<{ backend: string; redis_url: string }>("/cache/status"),
  clearCache: (namespace = "") =>
    fetchAPI<{ cleared: string }>(`/cache/clear?namespace=${namespace}`, { method: "POST" }),
};

// ── SWR Fetcher ───────────────────────────────────────

export const swrFetcher = (path: string) => fetchAPI(path);
