"""Tests for VaultWhitelist."""

import pytest
from yield_pilot.execution.whitelist import VaultWhitelist, get_whitelist


class TestVaultWhitelist:
    def setup_method(self):
        self.wl = VaultWhitelist()

    def test_empty_whitelist_permissive(self):
        """Empty whitelist should allow everything (permissive mode)."""
        assert self.wl.is_allowed("any-vault", "any-protocol", "any-chain")

    def test_load_defaults(self):
        """Loading defaults should populate trusted protocols."""
        self.wl.load_defaults()
        wl_list = self.wl.get_whitelist()
        assert len(wl_list) >= 8  # At least 8 default protocols
        protocols = [e["protocol"] for e in wl_list]
        assert "aave-v3" in protocols
        assert "lido" in protocols
        assert "beefy" in protocols

    def test_whitelist_allows_known_protocol(self):
        """Whitelisted protocol on correct chain should be allowed."""
        self.wl.load_defaults()
        assert self.wl.is_allowed("vault-1", "aave-v3", "ethereum")
        assert self.wl.is_allowed("vault-2", "aave-v3", "arbitrum")

    def test_whitelist_denies_unknown_protocol(self):
        """Non-whitelisted protocol should be denied."""
        self.wl.load_defaults()
        assert not self.wl.is_allowed("vault-1", "scam-protocol", "ethereum")

    def test_whitelist_chain_restriction(self):
        """Protocol whitelisted only for specific chains."""
        self.wl.load_defaults()
        # Lido only on ethereum
        assert self.wl.is_allowed("vault-1", "lido", "ethereum")
        assert not self.wl.is_allowed("vault-1", "lido", "arbitrum")

    def test_blacklist_vault(self):
        """Blacklisted vault should be denied regardless of protocol."""
        self.wl.load_defaults()
        self.wl.blacklist_vault("exploit-vault", "Exploit detected")
        assert not self.wl.is_allowed("exploit-vault", "aave-v3", "ethereum")
        # Other vaults still OK
        assert self.wl.is_allowed("good-vault", "aave-v3", "ethereum")

    def test_blacklist_protocol(self):
        """Blacklisted protocol should deny all vaults."""
        self.wl.load_defaults()
        self.wl.blacklist_protocol("aave-v3", "Security issue")
        assert not self.wl.is_allowed("vault-1", "aave-v3", "ethereum")
        assert not self.wl.is_allowed("vault-2", "aave-v3", "arbitrum")
        # Other protocols still OK
        assert self.wl.is_allowed("vault-3", "lido", "ethereum")

    def test_unblacklist(self):
        """Removing from blacklist should re-allow."""
        self.wl.load_defaults()
        self.wl.blacklist_vault("vault-1", "Testing")
        assert not self.wl.is_allowed("vault-1", "aave-v3", "ethereum")
        self.wl.unblacklist("vault-1")
        assert self.wl.is_allowed("vault-1", "aave-v3", "ethereum")

    def test_add_protocol(self):
        """Adding a custom protocol."""
        self.wl.add_protocol("my-protocol", ["ethereum", "base"], notes="Custom")
        assert self.wl.is_allowed("v1", "my-protocol", "ethereum")
        assert self.wl.is_allowed("v2", "my-protocol", "base")
        assert not self.wl.is_allowed("v3", "my-protocol", "polygon")

    def test_remove_protocol(self):
        """Removing a protocol from whitelist should deny it (if others remain)."""
        self.wl.add_protocol("keep-protocol", ["ethereum"])
        self.wl.add_protocol("temp-protocol", ["ethereum"])
        assert self.wl.is_allowed("v1", "temp-protocol", "ethereum")
        self.wl.remove_protocol("temp-protocol")
        # Whitelist still has keep-protocol, so temp-protocol should be denied
        assert not self.wl.is_allowed("v1", "temp-protocol", "ethereum")
        # keep-protocol still allowed
        assert self.wl.is_allowed("v1", "keep-protocol", "ethereum")

    def test_blacklist_entry_info(self):
        """Blacklist entries should contain reason and metadata."""
        self.wl.blacklist_vault("v1", "Exploit detected", auto=True)
        bl = self.wl.get_blacklist()
        assert len(bl) == 1
        assert bl[0]["identifier"] == "v1"
        assert bl[0]["type"] == "vault"
        assert bl[0]["reason"] == "Exploit detected"
        assert bl[0]["auto_added"] is True

    def test_case_insensitive_protocol(self):
        """Protocol matching should be case-insensitive."""
        self.wl.load_defaults()
        assert self.wl.is_allowed("v1", "Aave-V3", "ethereum")
        assert self.wl.is_allowed("v1", "AAVE-V3", "ethereum")

    def test_max_allocation_override(self):
        """Protocol-specific max allocation override."""
        self.wl.add_protocol("risky-proto", max_allocation_pct=0.30)
        assert self.wl.get_max_allocation("risky-proto") == 0.30
        assert self.wl.get_max_allocation("unknown") is None

    def test_singleton(self):
        """get_whitelist should return same instance with defaults loaded."""
        wl1 = get_whitelist()
        wl2 = get_whitelist()
        assert wl1 is wl2
        assert len(wl1.get_whitelist()) >= 8
