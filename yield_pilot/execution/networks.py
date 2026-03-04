"""Network configuration — RPC providers for each supported chain."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

from web3 import AsyncWeb3
from web3.providers import AsyncHTTPProvider

from yield_pilot.config import settings


@dataclass
class ChainConfig:
    """Configuration for a blockchain network."""
    chain_id: int
    name: str
    rpc_url: str
    native_symbol: str
    block_explorer: str
    avg_block_time: float  # seconds
    eip1559: bool = True


# Default public RPCs — replace with paid providers for production
CHAIN_CONFIGS: dict[str, ChainConfig] = {
    "Ethereum": ChainConfig(
        chain_id=1,
        name="Ethereum",
        rpc_url="https://eth.llamarpc.com",
        native_symbol="ETH",
        block_explorer="https://etherscan.io",
        avg_block_time=12.0,
    ),
    "Arbitrum": ChainConfig(
        chain_id=42161,
        name="Arbitrum",
        rpc_url="https://arb1.arbitrum.io/rpc",
        native_symbol="ETH",
        block_explorer="https://arbiscan.io",
        avg_block_time=0.25,
    ),
    "Base": ChainConfig(
        chain_id=8453,
        name="Base",
        rpc_url="https://mainnet.base.org",
        native_symbol="ETH",
        block_explorer="https://basescan.org",
        avg_block_time=2.0,
    ),
    "Optimism": ChainConfig(
        chain_id=10,
        name="Optimism",
        rpc_url="https://mainnet.optimism.io",
        native_symbol="ETH",
        block_explorer="https://optimistic.etherscan.io",
        avg_block_time=2.0,
    ),
    "Polygon": ChainConfig(
        chain_id=137,
        name="Polygon",
        rpc_url="https://polygon-rpc.com",
        native_symbol="MATIC",
        block_explorer="https://polygonscan.com",
        avg_block_time=2.0,
    ),
    "Binance": ChainConfig(
        chain_id=56,
        name="Binance",
        rpc_url="https://bsc-dataseed.binance.org",
        native_symbol="BNB",
        block_explorer="https://bscscan.com",
        avg_block_time=3.0,
    ),
    "Avalanche": ChainConfig(
        chain_id=43114,
        name="Avalanche",
        rpc_url="https://api.avax.network/ext/bc/C/rpc",
        native_symbol="AVAX",
        block_explorer="https://snowtrace.io",
        avg_block_time=2.0,
    ),
    "Sonic": ChainConfig(
        chain_id=146,
        name="Sonic",
        rpc_url="https://rpc.soniclabs.com",
        native_symbol="S",
        block_explorer="https://sonicscan.org",
        avg_block_time=1.0,
    ),
}

# Cache Web3 instances per chain
_web3_cache: dict[str, AsyncWeb3] = {}


def get_web3(chain: str) -> AsyncWeb3:
    """Get or create an AsyncWeb3 instance for a chain."""
    if chain not in _web3_cache:
        config = get_chain_config(chain)
        provider = AsyncHTTPProvider(config.rpc_url)
        _web3_cache[chain] = AsyncWeb3(provider)
    return _web3_cache[chain]


def get_chain_config(chain: str) -> ChainConfig:
    """Get chain configuration by name."""
    config = CHAIN_CONFIGS.get(chain)
    if not config:
        raise ValueError(f"Unsupported chain: {chain}. Supported: {list(CHAIN_CONFIGS.keys())}")
    return config


def get_supported_chains() -> list[str]:
    """List all supported chain names."""
    return list(CHAIN_CONFIGS.keys())
