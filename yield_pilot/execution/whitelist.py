"""Vault Whitelist/Blacklist — curated vault access control.

Manages which vaults and protocols are allowed/denied for execution.
Provides:
  - Protocol-level whitelist (known audited protocols)
  - Vault-level blacklist (compromised or suspicious vaults)
  - Chain-level restrictions
  - Automatic blacklisting from health alerts
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import structlog

logger = structlog.get_logger()


@dataclass
class WhitelistEntry:
    """A whitelisted protocol."""
    protocol: str
    chains: list[str]  # Empty = all chains
    max_allocation_pct: float = 1.0  # Override max allocation for this protocol
    audit_url: str = ""
    added_at: datetime = field(default_factory=datetime.utcnow)
    notes: str = ""


@dataclass
class BlacklistEntry:
    """A blacklisted vault or protocol."""
    identifier: str  # vault_id or protocol name
    identifier_type: str  # "vault" or "protocol"
    reason: str
    added_at: datetime = field(default_factory=datetime.utcnow)
    auto_added: bool = False  # True if added by health monitor
    expires_at: datetime | None = None  # None = permanent


# Default trusted protocols (audited, battle-tested)
DEFAULT_WHITELIST: list[dict] = [
    {
        "protocol": "aave-v3",
        "chains": ["ethereum", "arbitrum", "optimism", "polygon", "base", "avalanche"],
        "audit_url": "https://github.com/aave/aave-v3-core/tree/master/audits",
        "notes": "Top lending protocol, multiple audits",
    },
    {
        "protocol": "compound-v3",
        "chains": ["ethereum", "arbitrum", "base", "polygon"],
        "audit_url": "https://docs.compound.finance/security/",
        "notes": "Battle-tested lending protocol",
    },
    {
        "protocol": "lido",
        "chains": ["ethereum"],
        "audit_url": "https://lido.fi/static/Lido-on-Ethereum-Merged-Audits.pdf",
        "notes": "Largest liquid staking protocol",
    },
    {
        "protocol": "yearn-v3",
        "chains": ["ethereum", "arbitrum", "polygon"],
        "notes": "Yield aggregator with strategy reviews",
    },
    {
        "protocol": "convex",
        "chains": ["ethereum", "arbitrum"],
        "notes": "Curve booster platform",
    },
    {
        "protocol": "beefy",
        "chains": ["ethereum", "arbitrum", "optimism", "polygon", "base", "avalanche", "binance"],
        "notes": "Multi-chain yield optimizer",
    },
    {
        "protocol": "curve",
        "chains": ["ethereum", "arbitrum", "optimism", "polygon", "base", "avalanche"],
        "notes": "DEX for stablecoins and pegged assets",
    },
    {
        "protocol": "pendle",
        "chains": ["ethereum", "arbitrum"],
        "notes": "Yield tokenization protocol",
    },
    {
        "protocol": "morpho",
        "chains": ["ethereum", "base"],
        "notes": "Lending optimizer on top of Aave/Compound",
    },
    {
        "protocol": "stargate",
        "chains": ["ethereum", "arbitrum", "optimism", "polygon", "base", "avalanche", "binance"],
        "notes": "Cross-chain liquidity protocol (LayerZero)",
    },
]


class VaultWhitelist:
    """Manages allowed/blocked protocols and vaults.

    Usage:
        wl = VaultWhitelist()
        wl.load_defaults()

        # Check before execution
        if not wl.is_allowed("some-vault-id", "aave-v3", "ethereum"):
            return  # Skip this vault

        # Blacklist a compromised vault
        wl.blacklist_vault("vuln-vault-123", "Exploit detected on 2024-01-15")
    """

    def __init__(self, persist_path: str | None = None):
        self._whitelist: dict[str, WhitelistEntry] = {}
        self._blacklist: dict[str, BlacklistEntry] = {}
        self._persist_path = Path(persist_path) if persist_path else None

    def load_defaults(self) -> None:
        """Load default trusted protocol whitelist."""
        for entry in DEFAULT_WHITELIST:
            self._whitelist[entry["protocol"]] = WhitelistEntry(
                protocol=entry["protocol"],
                chains=entry.get("chains", []),
                audit_url=entry.get("audit_url", ""),
                notes=entry.get("notes", ""),
            )
        logger.info("whitelist.defaults_loaded", count=len(self._whitelist))

    def is_allowed(
        self,
        vault_id: str,
        protocol: str,
        chain: str,
    ) -> bool:
        """Check if a vault is allowed for execution.

        Logic:
        1. If vault is blacklisted → deny
        2. If protocol is blacklisted → deny
        3. If whitelist is empty → allow all (permissive mode)
        4. If protocol is whitelisted → check chain restriction
        5. If protocol not in whitelist → deny
        """
        # Check expired blacklist entries
        self._cleanup_expired()

        # 1. Vault blacklisted?
        if vault_id in self._blacklist:
            return False

        # 2. Protocol blacklisted?
        protocol_lower = protocol.lower()
        proto_key = f"protocol:{protocol_lower}"
        if proto_key in self._blacklist:
            return False

        # 3. Permissive mode (no whitelist entries)
        if not self._whitelist:
            return True

        # 4. Protocol whitelisted? Check chain
        if protocol_lower in self._whitelist:
            entry = self._whitelist[protocol_lower]
            # Empty chains list = all chains allowed
            if not entry.chains:
                return True
            return chain.lower() in [c.lower() for c in entry.chains]

        # 5. Not whitelisted — deny
        return False

    def get_max_allocation(self, protocol: str) -> float | None:
        """Get protocol-specific max allocation override (if any)."""
        entry = self._whitelist.get(protocol.lower())
        if entry and entry.max_allocation_pct < 1.0:
            return entry.max_allocation_pct
        return None

    # ── Whitelist management ────────────────────────────

    def add_protocol(
        self,
        protocol: str,
        chains: list[str] | None = None,
        max_allocation_pct: float = 1.0,
        audit_url: str = "",
        notes: str = "",
    ) -> None:
        """Add a protocol to the whitelist."""
        self._whitelist[protocol.lower()] = WhitelistEntry(
            protocol=protocol.lower(),
            chains=chains or [],
            max_allocation_pct=max_allocation_pct,
            audit_url=audit_url,
            notes=notes,
        )
        logger.info("whitelist.protocol_added", protocol=protocol)
        self._persist()

    def remove_protocol(self, protocol: str) -> None:
        """Remove a protocol from the whitelist."""
        self._whitelist.pop(protocol.lower(), None)
        logger.info("whitelist.protocol_removed", protocol=protocol)
        self._persist()

    # ── Blacklist management ────────────────────────────

    def blacklist_vault(
        self,
        vault_id: str,
        reason: str,
        auto: bool = False,
        expires_hours: int | None = None,
    ) -> None:
        """Add a vault to the blacklist."""
        expires_at = None
        if expires_hours:
            from datetime import timedelta
            expires_at = datetime.utcnow() + timedelta(hours=expires_hours)

        self._blacklist[vault_id] = BlacklistEntry(
            identifier=vault_id,
            identifier_type="vault",
            reason=reason,
            auto_added=auto,
            expires_at=expires_at,
        )
        logger.warning(
            "whitelist.vault_blacklisted",
            vault_id=vault_id,
            reason=reason,
            auto=auto,
        )
        self._persist()

    def blacklist_protocol(
        self,
        protocol: str,
        reason: str,
        auto: bool = False,
    ) -> None:
        """Blacklist an entire protocol."""
        key = f"protocol:{protocol.lower()}"
        self._blacklist[key] = BlacklistEntry(
            identifier=protocol.lower(),
            identifier_type="protocol",
            reason=reason,
            auto_added=auto,
        )
        logger.warning("whitelist.protocol_blacklisted", protocol=protocol, reason=reason)
        self._persist()

    def unblacklist(self, identifier: str) -> None:
        """Remove from blacklist."""
        self._blacklist.pop(identifier, None)
        self._blacklist.pop(f"protocol:{identifier.lower()}", None)
        self._persist()

    # ── Query ───────────────────────────────────────────

    def get_whitelist(self) -> list[dict]:
        """Get all whitelisted protocols."""
        return [
            {
                "protocol": e.protocol,
                "chains": e.chains,
                "max_allocation_pct": e.max_allocation_pct,
                "audit_url": e.audit_url,
                "notes": e.notes,
                "added_at": e.added_at.isoformat(),
            }
            for e in self._whitelist.values()
        ]

    def get_blacklist(self) -> list[dict]:
        """Get all blacklisted vaults/protocols."""
        self._cleanup_expired()
        return [
            {
                "identifier": e.identifier,
                "type": e.identifier_type,
                "reason": e.reason,
                "auto_added": e.auto_added,
                "added_at": e.added_at.isoformat(),
                "expires_at": e.expires_at.isoformat() if e.expires_at else None,
            }
            for e in self._blacklist.values()
        ]

    # ── Persistence ─────────────────────────────────────

    def _cleanup_expired(self) -> None:
        """Remove expired blacklist entries."""
        now = datetime.utcnow()
        expired = [
            k for k, v in self._blacklist.items()
            if v.expires_at and v.expires_at < now
        ]
        for k in expired:
            del self._blacklist[k]

    def _persist(self) -> None:
        """Persist whitelist/blacklist to disk if path configured."""
        if not self._persist_path:
            return
        try:
            data = {
                "whitelist": self.get_whitelist(),
                "blacklist": self.get_blacklist(),
            }
            self._persist_path.parent.mkdir(parents=True, exist_ok=True)
            self._persist_path.write_text(json.dumps(data, indent=2))
        except Exception as e:
            logger.error("whitelist.persist_error", error=str(e))

    def load_from_file(self) -> None:
        """Load whitelist/blacklist from disk."""
        if not self._persist_path or not self._persist_path.exists():
            return
        try:
            data = json.loads(self._persist_path.read_text())
            for entry in data.get("whitelist", []):
                self._whitelist[entry["protocol"]] = WhitelistEntry(
                    protocol=entry["protocol"],
                    chains=entry.get("chains", []),
                    max_allocation_pct=entry.get("max_allocation_pct", 1.0),
                    audit_url=entry.get("audit_url", ""),
                    notes=entry.get("notes", ""),
                )
            for entry in data.get("blacklist", []):
                key = entry["identifier"] if entry["type"] == "vault" else f"protocol:{entry['identifier']}"
                self._blacklist[key] = BlacklistEntry(
                    identifier=entry["identifier"],
                    identifier_type=entry["type"],
                    reason=entry["reason"],
                    auto_added=entry.get("auto_added", False),
                    expires_at=datetime.fromisoformat(entry["expires_at"]) if entry.get("expires_at") else None,
                )
            logger.info(
                "whitelist.loaded",
                whitelist=len(self._whitelist),
                blacklist=len(self._blacklist),
            )
        except Exception as e:
            logger.error("whitelist.load_error", error=str(e))


# Global singleton
_whitelist: VaultWhitelist | None = None


def get_whitelist() -> VaultWhitelist:
    """Get or create the global whitelist instance."""
    global _whitelist
    if _whitelist is None:
        _whitelist = VaultWhitelist(persist_path="data/whitelist.json")
        _whitelist.load_defaults()
    return _whitelist
