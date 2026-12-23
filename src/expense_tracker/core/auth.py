from fastmcp.server.auth.providers.google import GoogleProvider

from expense_tracker.config import GoogleAuthConfig, ServerConfig

# Runtime flag indicating whether the active server requires Google OAuth verification
_auth_enabled: bool = False


def set_auth_enabled(enabled: bool) -> None:
    global _auth_enabled
    _auth_enabled = enabled


def is_auth_enabled() -> bool:
    return _auth_enabled


def build_google_auth_provider(
    server_config: ServerConfig | None = None,
    auth_config: GoogleAuthConfig | None = None,
) -> GoogleProvider | None:
    """Create a FastMCP GoogleProvider when Google OAuth is configured, or return None."""
    cfg = auth_config or GoogleAuthConfig.from_env(server_config)
    if not cfg.enabled:
        return None

    if not cfg.client_id:
        raise RuntimeError(
            "MCP_AUTH_MODE=google requires GOOGLE_OAUTH_CLIENT_ID to be set."
        )
    if not cfg.client_secret and not cfg.jwt_signing_key:
        raise RuntimeError(
            "Google OAuth requires GOOGLE_OAUTH_CLIENT_SECRET (or OAUTH_JWT_SIGNING_KEY for PKCE public clients)."
        )

    return GoogleProvider(
        client_id=cfg.client_id,
        client_secret=cfg.client_secret,
        base_url=cfg.base_url,
        redirect_path=cfg.redirect_path,
        required_scopes=["openid", "email", "profile"],
        cache_ttl_seconds=cfg.cache_ttl_seconds or None,
        jwt_signing_key=cfg.jwt_signing_key,
    )
