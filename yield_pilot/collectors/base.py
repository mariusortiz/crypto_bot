"""Base collector interface."""

from __future__ import annotations

import abc
from typing import AsyncIterator

import httpx
import structlog

from yield_pilot.models import VaultSnapshot

logger = structlog.get_logger()


class BaseCollector(abc.ABC):
    """Abstract base for all vault data collectors."""

    source_name: str = "unknown"

    def __init__(self, client: httpx.AsyncClient | None = None):
        self._client = client or httpx.AsyncClient(timeout=30.0)
        self._owns_client = client is None

    async def close(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    @abc.abstractmethod
    async def collect(self) -> list[VaultSnapshot]:
        """Fetch and normalize all vaults from this source."""
        ...

    async def _get_json(self, url: str, params: dict | None = None) -> dict | list:
        """HTTP GET with retry-friendly error handling."""
        logger.debug("collector.fetch", source=self.source_name, url=url)
        resp = await self._client.get(url, params=params)
        resp.raise_for_status()
        return resp.json()
