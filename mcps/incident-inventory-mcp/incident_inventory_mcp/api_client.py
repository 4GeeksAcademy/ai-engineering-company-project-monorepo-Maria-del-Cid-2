"""Private API client using a dedicated least-privilege Nexova user account."""

from __future__ import annotations

import asyncio
import time
from typing import Any

import httpx

from .config import Settings


class APIError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


class NexovaAPI:
    def __init__(
        self, settings: Settings, *, client: httpx.AsyncClient | None = None,
        username: str | None = None, password: str | None = None,
    ):
        self.settings = settings
        self.username = username or settings.api_username
        self.password = password or settings.api_password
        self._client = client
        self._token: str | None = None
        self._token_expires_at = 0.0
        self._token_lock = asyncio.Lock()

    async def close(self) -> None:
        if self._client:
            await self._client.aclose()

    async def _http(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                base_url=self.settings.api_base_url,
                timeout=self.settings.api_timeout_seconds,
                follow_redirects=False,
                trust_env=False,
            )
        return self._client

    async def _access_token(self) -> str:
        if self._token and time.time() < self._token_expires_at - 30:
            return self._token
        async with self._token_lock:
            if self._token and time.time() < self._token_expires_at - 30:
                return self._token
            client = await self._http()
            try:
                response = await client.post(
                    "/api/auth/login",
                    data={"username": self.username, "password": self.password},
                )
            except (httpx.TimeoutException, httpx.RequestError) as exc:
                raise APIError("TIMEOUT", "Nexova API authentication is unavailable") from exc
            if response.status_code != 200:
                raise APIError("UPSTREAM_AUTH_FAILED", "Nexova API service identity was rejected")
            payload = response.json()
            token = payload.get("access_token") if isinstance(payload, dict) else None
            if not isinstance(token, str) or not token:
                raise APIError("UPSTREAM_AUTH_FAILED", "Nexova API returned an invalid token response")
            self._token = token
            self._token_expires_at = _unverified_exp(token)
            return token

    async def request(self, method: str, path: str, *, params=None, json=None) -> Any:
        token = await self._access_token()
        client = await self._http()
        try:
            async with asyncio.timeout(self.settings.api_timeout_seconds):
                response = await client.request(
                    method, path, params=params, json=json,
                    headers={"Authorization": f"Bearer {token}", "Cache-Control": "no-cache, no-store"},
                )
        except (TimeoutError, httpx.TimeoutException) as exc:
            raise APIError("TIMEOUT", "Nexova API request timed out") from exc
        except httpx.RequestError as exc:
            raise APIError("UPSTREAM_UNAVAILABLE", "Nexova API is unavailable") from exc
        if response.status_code == 404:
            raise APIError("NOT_FOUND", "Requested record was not found")
        if response.status_code == 401:
            self._token = None
            raise APIError("UPSTREAM_AUTH_FAILED", "Nexova API rejected the service identity")
        if response.status_code == 403:
            raise APIError("UPSTREAM_FORBIDDEN", "Nexova API denied the configured service identity")
        if response.status_code == 422:
            detail = response.json().get("detail", "Invalid API request")
            raise APIError("INVALID_ARGUMENTS", str(detail))
        if response.status_code == 400:
            detail = response.json().get("detail", "Invalid status transition")
            message = response.json().get("message", detail)
            raise APIError("INVALID_STATUS_TRANSITION", str(message))
        if response.status_code not in (200, 201):
            raise APIError("UPSTREAM_ERROR", f"Nexova API returned HTTP {response.status_code}")
        try:
            return response.json()
        except ValueError as exc:
            raise APIError("INVALID_UPSTREAM_RESPONSE", "Nexova API response was not valid JSON") from exc


class NexovaIncidentWriter(NexovaAPI):
    """API client whose Nexova account can only create/update incidents."""

    def __init__(self, settings: Settings, *, client: httpx.AsyncClient | None = None):
        super().__init__(
            settings, client=client,
            username=settings.api_writer_username,
            password=settings.api_writer_password,
        )


def _unverified_exp(token: str) -> float:
    """Use exp only to decide when to refresh; API signature validation remains authoritative."""
    import base64
    import json

    try:
        payload = token.split(".")[1]
        payload += "=" * (-len(payload) % 4)
        claims = json.loads(base64.urlsafe_b64decode(payload))
        return float(claims["exp"])
    except (IndexError, KeyError, TypeError, ValueError, json.JSONDecodeError):
        return time.time()
