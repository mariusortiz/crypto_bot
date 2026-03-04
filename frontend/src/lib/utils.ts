import { clsx, type ClassValue } from "clsx";

export function cn(...inputs: ClassValue[]) {
  return clsx(inputs);
}

export function formatUSD(value: number): string {
  if (value >= 1_000_000_000) return `$${(value / 1_000_000_000).toFixed(1)}B`;
  if (value >= 1_000_000) return `$${(value / 1_000_000).toFixed(1)}M`;
  if (value >= 1_000) return `$${(value / 1_000).toFixed(1)}K`;
  return `$${value.toFixed(2)}`;
}

export function formatAPY(value: number): string {
  if (value >= 1000) return `${value.toFixed(0)}%`;
  if (value >= 100) return `${value.toFixed(1)}%`;
  return `${value.toFixed(2)}%`;
}

export function formatNumber(value: number): string {
  return new Intl.NumberFormat("en-US").format(value);
}

export function shortenAddress(address: string): string {
  return `${address.slice(0, 6)}...${address.slice(-4)}`;
}

export function severityColor(severity: string): string {
  switch (severity) {
    case "critical": return "text-red-400";
    case "warning": return "text-yellow-400";
    case "info": return "text-blue-400";
    default: return "text-gray-400";
  }
}

export function directionColor(direction: string): string {
  switch (direction) {
    case "bullish": return "text-emerald-400";
    case "bearish": return "text-red-400";
    default: return "text-gray-400";
  }
}

export function chainColor(chain: string): string {
  const colors: Record<string, string> = {
    Ethereum: "bg-blue-500/20 text-blue-400",
    Arbitrum: "bg-sky-500/20 text-sky-400",
    Base: "bg-blue-600/20 text-blue-300",
    Optimism: "bg-red-500/20 text-red-400",
    Polygon: "bg-purple-500/20 text-purple-400",
    Binance: "bg-yellow-500/20 text-yellow-400",
    Avalanche: "bg-red-600/20 text-red-300",
    Sonic: "bg-cyan-500/20 text-cyan-400",
  };
  return colors[chain] || "bg-gray-500/20 text-gray-400";
}

export function profileColor(profile: string): string {
  switch (profile) {
    case "conservative": return "text-emerald-400";
    case "balanced": return "text-blue-400";
    case "aggressive": return "text-orange-400";
    case "degen": return "text-red-400";
    default: return "text-gray-400";
  }
}
