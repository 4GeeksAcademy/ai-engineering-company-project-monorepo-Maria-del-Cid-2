"""Keycloak protected-resource metadata and mcpauth bearer validation."""

from __future__ import annotations

from mcpauth import MCPAuth
from mcpauth.config import (
    AuthServerConfig,
    AuthServerType,
    AuthorizationServerMetadata,
)
from mcpauth.types import ResourceServerConfig, ResourceServerMetadata

from .config import Settings


def create_mcp_auth(settings: Settings, scopes: list[str]) -> MCPAuth:
    """Configure an external Keycloak OIDC issuer as the authorization server."""
    issuer = settings.keycloak_issuer
    auth_server = AuthServerConfig(
        type=AuthServerType.OIDC,
        metadata=AuthorizationServerMetadata(
            issuer=issuer,
            authorization_endpoint=f"{issuer}/protocol/openid-connect/auth",
            token_endpoint=f"{issuer}/protocol/openid-connect/token",
            jwks_uri=f"{issuer}/protocol/openid-connect/certs",
            response_types_supported=["code"],
            scopes_supported=scopes,
        ),
    )
    resource = ResourceServerConfig(
        metadata=ResourceServerMetadata(
            resource=settings.mcp_public_url,
            resource_name="Nexova Incident and Inventory MCP",
            authorization_servers=[auth_server],
            scopes_supported=scopes,
            bearer_methods_supported=["header"],
        )
    )
    return MCPAuth(protected_resources=resource)
