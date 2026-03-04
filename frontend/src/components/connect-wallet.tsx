"use client";

import { ConnectButton } from "@rainbow-me/rainbowkit";

export function ConnectWallet() {
  return (
    <ConnectButton.Custom>
      {({
        account,
        chain,
        openAccountModal,
        openChainModal,
        openConnectModal,
        mounted,
      }) => {
        const ready = mounted;
        const connected = ready && account && chain;

        return (
          <div
            {...(!ready && {
              "aria-hidden": true,
              style: {
                opacity: 0,
                pointerEvents: "none",
                userSelect: "none",
              },
            })}
          >
            {(() => {
              if (!connected) {
                return (
                  <button
                    onClick={openConnectModal}
                    className="w-full flex items-center gap-2 px-3 py-2 rounded-lg text-sm font-medium text-indigo-400 bg-indigo-600/10 hover:bg-indigo-600/20 border border-indigo-500/20 transition-colors"
                  >
                    <div className="w-2 h-2 rounded-full bg-zinc-500" />
                    Connect Wallet
                  </button>
                );
              }

              if (chain.unsupported) {
                return (
                  <button
                    onClick={openChainModal}
                    className="w-full flex items-center gap-2 px-3 py-2 rounded-lg text-sm font-medium text-red-400 bg-red-600/10 border border-red-500/20"
                  >
                    Wrong network
                  </button>
                );
              }

              return (
                <div className="space-y-2">
                  <button
                    onClick={openChainModal}
                    className="w-full flex items-center gap-2 px-3 py-1.5 rounded-lg text-xs text-zinc-400 hover:text-zinc-200 hover:bg-zinc-800/50 transition-colors"
                  >
                    {chain.hasIcon && chain.iconUrl && (
                      /* eslint-disable-next-line @next/next/no-img-element */
                      <img
                        alt={chain.name ?? "Chain"}
                        src={chain.iconUrl}
                        className="w-3 h-3 rounded-full"
                      />
                    )}
                    {chain.name}
                  </button>
                  <button
                    onClick={openAccountModal}
                    className="w-full flex items-center gap-2 px-3 py-2 rounded-lg text-sm font-medium text-emerald-400 bg-emerald-600/10 border border-emerald-500/20 hover:bg-emerald-600/20 transition-colors"
                  >
                    <div className="w-2 h-2 rounded-full bg-emerald-500" />
                    <span className="truncate">
                      {account.displayName}
                    </span>
                    {account.displayBalance && (
                      <span className="text-xs text-zinc-500 ml-auto">
                        {account.displayBalance}
                      </span>
                    )}
                  </button>
                </div>
              );
            })()}
          </div>
        );
      }}
    </ConnectButton.Custom>
  );
}
