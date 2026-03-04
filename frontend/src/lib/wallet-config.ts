/**
 * Wagmi + RainbowKit wallet configuration for YieldPilot.
 *
 * Supports 8 chains matching the backend:
 * Ethereum, Arbitrum, Base, Optimism, Polygon, BNB Chain, Avalanche, Sonic (Fantom)
 */

import { getDefaultConfig } from "@rainbow-me/rainbowkit";
import {
  mainnet,
  arbitrum,
  base,
  optimism,
  polygon,
  bsc,
  avalanche,
  fantom,
} from "wagmi/chains";

// WalletConnect project ID — replace with your own in production
const WALLETCONNECT_PROJECT_ID =
  process.env.NEXT_PUBLIC_WALLETCONNECT_PROJECT_ID || "yieldpilot-dev";

export const config = getDefaultConfig({
  appName: "YieldPilot",
  projectId: WALLETCONNECT_PROJECT_ID,
  chains: [mainnet, arbitrum, base, optimism, polygon, bsc, avalanche, fantom],
  ssr: true,
});

// Chain ID → name mapping (matches backend networks.py)
export const CHAIN_NAMES: Record<number, string> = {
  1: "ethereum",
  42161: "arbitrum",
  8453: "base",
  10: "optimism",
  137: "polygon",
  56: "binance",
  43114: "avalanche",
  250: "sonic",
};
