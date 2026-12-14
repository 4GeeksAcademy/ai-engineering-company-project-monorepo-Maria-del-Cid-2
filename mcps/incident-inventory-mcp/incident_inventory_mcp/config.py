"""Environment-based configuration; no deployment endpoints are assumed."""

from __future__ import annotations

import os
from dataclasses import dataclass
from urllib.parse import urlparse


class ConfigurationError(RuntimeError):
    pass


@dataclass(frozen=True)
class Settings:
    keycloak_issuer: str
    mcp_audience: str
    mcp_public_url: str
    api_base_url: str
    api_username: str
    api_password: str
    api_writer_username: str = ""
    api_writer_password: str = ""
    api_timeout_seconds: float = 3.0

    @classmethod
    def from_env(cls) -> "Settings":
        names = {
            "KEYCLOAK_ISSUER": "keycloak_issuer",
            "MCP_AUDIENCE": "mcp_audience",
            "MCP_PUBLIC_URL": "mcp_public_url",
            "NEXOVA_API_BASE_URL": "api_base_url",
            "NEXOVA_API_USERNAME": "api_username",
            "NEXOVA_API_PASSWORD": "api_password",
            "NEXOVA_API_WRITER_USERNAME": "api_writer_username",
            "NEXOVA_API_WRITER_PASSWORD": "api_writer_password",
        }
        values = {field: os.environ.get(env_name, "").strip() for env_name, field in names.items()}
        missing = [env_name for env_name, field in names.items() if not values[field]]
        if missing:
            raise ConfigurationError(
                "Missing required MCP configuration: " + ", ".join(missing)
            )
        issuer = values["keycloak_issuer"].rstrip("/")
        public_url = values["mcp_public_url"].rstrip("/")
        api_base_url = values["api_base_url"].rstrip("/")
        for label, value in (
            ("KEYCLOAK_ISSUER", issuer),
            ("MCP_PUBLIC_URL", public_url),
            ("NEXOVA_API_BASE_URL", api_base_url),
        ):
            if not value.startswith(("https://", "http://")):
                raise ConfigurationError(f"{label} must be an absolute HTTP(S) URL")
        if not issuer.startswith("https://") and os.environ.get("ALLOW_INSECURE_LOCAL_OIDC") != "true":
            raise ConfigurationError("KEYCLOAK_ISSUER must use HTTPS outside explicit local development")
        public = urlparse(public_url)
        if public.path.rstrip("/") != "/mcp":
            raise ConfigurationError("MCP_PUBLIC_URL must identify the /mcp endpoint")
        if public.scheme != "https" and not (
            public.hostname in {"localhost", "127.0.0.1"}
            and os.environ.get("ALLOW_INSECURE_LOCAL_OIDC") == "true"
        ):
            raise ConfigurationError("MCP_PUBLIC_URL must use HTTPS except in explicit local development")
        values["keycloak_issuer"] = issuer
        values["mcp_public_url"] = public_url
        values["api_base_url"] = api_base_url
        return cls(**values, api_timeout_seconds=float(os.environ.get("MCP_API_TIMEOUT_SECONDS", "3")))
