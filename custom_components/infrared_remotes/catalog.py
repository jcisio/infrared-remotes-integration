"""Async client for the Infrared remotes catalog."""

import asyncio
import json
from typing import Any
from urllib.parse import urlsplit

from aiohttp import ClientError, ClientSession, ClientTimeout

SCHEMA_VERSION = 2


class CatalogError(Exception):
    """The catalog did not return usable data."""


class CatalogAuthError(CatalogError):
    """The catalog rejected authentication."""


def catalog_url(url: str) -> str:
    """Require HTTPS and an origin without credentials or URL parameters."""
    origin = url.strip().rstrip("/")
    parts = urlsplit(origin)
    if (
        parts.scheme != "https"
        or not parts.hostname
        or parts.username is not None
        or parts.path
        or parts.query
        or parts.fragment
    ):
        raise ValueError("Invalid catalog URL")
    return origin


class CatalogClient:
    """Query the service; the saved profile is independent of this client."""

    def __init__(self, session: ClientSession, url: str, token: str) -> None:
        self._session = session
        self._url = url
        self._headers = {"Authorization": f"Bearer {token}"}

    async def _request(self, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        try:
            async with self._session.request(
                method,
                f"{self._url}/v1/{path}",
                headers=self._headers,
                timeout=ClientTimeout(total=10),
                allow_redirects=False,
                **kwargs,
            ) as response:
                if response.status in (401, 403):
                    raise CatalogAuthError
                if response.status != 200:
                    raise CatalogError
                data = await response.json()
        except (ClientError, asyncio.TimeoutError, json.JSONDecodeError, UnicodeError) as err:
            raise CatalogError from err
        if not isinstance(data, dict):
            raise CatalogError
        return data

    async def metadata(self) -> dict:
        data = await self._request("GET", "catalog")
        if data.get("schema_version") != SCHEMA_VERSION or not data.get("archive_revision"):
            raise CatalogError
        return data

    async def search(self, query: str, offset: int) -> dict:
        data = await self._request("GET", "devices", params={"q": query, "offset": offset})
        if not isinstance(data.get("devices"), list):
            raise CatalogError
        return data

    async def match(self, captures: list[dict]) -> dict:
        data = await self._request("POST", "matches", json={"captures": captures})
        if data.get("status") not in {"matched", "ambiguous", "no_match", "insufficient_evidence"}:
            raise CatalogError
        return data

    async def profile(self, device_id: int) -> dict:
        data = await self._request("GET", f"devices/{device_id}/profile")
        try:
            if data["catalog"]["schema_version"] != SCHEMA_VERSION or data["device"]["id"] != device_id:
                raise CatalogError
            if not isinstance(data["device"]["commands"], list):
                raise CatalogError
        except (KeyError, TypeError) as err:
            raise CatalogError from err
        return data
