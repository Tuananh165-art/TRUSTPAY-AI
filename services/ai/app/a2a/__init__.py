"""A2A authentication, SSRF allowlist, and Sales Agent executor exports."""

from app.a2a.auth import (
    A2AServiceClaims,
    UntrustedPeerError,
    extract_bearer_token,
    mint_a2a_service_token,
    validate_trusted_peer_url,
    verify_a2a_service_token,
)
from app.a2a.sales_executor import (
    SALES_SKILL_ID,
    SalesAgentExecutor,
    create_sales_agent_card,
)

__all__ = [
    "A2AServiceClaims",
    "SALES_SKILL_ID",
    "SalesAgentExecutor",
    "UntrustedPeerError",
    "create_sales_agent_card",
    "extract_bearer_token",
    "mint_a2a_service_token",
    "validate_trusted_peer_url",
    "verify_a2a_service_token",
]
