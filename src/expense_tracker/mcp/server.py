import argparse
import asyncio
import os

from fastmcp import FastMCP
from fastmcp.server.auth import AuthProvider

from expense_tracker.config import GoogleAuthConfig, ServerConfig
from expense_tracker.core.auth import build_google_auth_provider, set_auth_enabled
from expense_tracker.db import init_db
from expense_tracker.mcp.prompts import register_prompts
from expense_tracker.mcp.resources import register_resources
from expense_tracker.mcp.tools import register_tools

SERVER_INSTRUCTIONS = (
    "Async, multi-user personal expense, income, budget, recurring subscription, "
    "and financial analytics tracker with Google OAuth support. Always check "
    "expense://categories when categorizing new expenses, and format dates as YYYY-MM-DD."
)


def create_server(
    *,
    auth: AuthProvider | None = None,
    server_config: ServerConfig | None = None,
    auth_config: GoogleAuthConfig | None = None,
) -> FastMCP:
    """Create and configure the FastMCP server with optional Google OAuth."""
    srv_cfg = server_config or ServerConfig.from_env()
    effective_auth = auth
    if effective_auth is None:
        oauth_cfg = auth_config or GoogleAuthConfig.from_env(srv_cfg)
        # In auto mode, activate Google OAuth on HTTP transports or cloud deploys (where OAUTH_BASE_URL is set)
        explicit_base_url = bool(os.environ.get("OAUTH_BASE_URL", "").strip())
        should_enable = oauth_cfg.auth_mode == "google" or (
            oauth_cfg.enabled and (srv_cfg.transport != "stdio" or explicit_base_url)
        )
        if should_enable:
            effective_auth = build_google_auth_provider(srv_cfg, oauth_cfg)

    set_auth_enabled(effective_auth is not None)
    server = FastMCP(
        name="ExpenseTracker",
        instructions=SERVER_INSTRUCTIONS,
        auth=effective_auth,
    )
    register_tools(server)
    register_resources(server)
    register_prompts(server)
    return server


mcp = create_server()


def main() -> None:
    defaults = ServerConfig.from_env()
    parser = argparse.ArgumentParser(description="Async Multi-User Expense Tracker MCP Server")
    parser.add_argument(
        "--transport",
        default=defaults.transport,
        choices=["stdio", "http", "streamable-http", "sse"],
        help="MCP transport (stdio for Claude Desktop, http/streamable-http/sse for multi-user remote)",
    )
    parser.add_argument(
        "--host",
        default=defaults.host,
        help="Bind host for HTTP/SSE transports",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=defaults.port,
        help="Bind port for HTTP/SSE transports",
    )
    args = parser.parse_args()

    runtime_cfg = ServerConfig(transport=args.transport, host=args.host, port=args.port)
    server = create_server(server_config=runtime_cfg)

    asyncio.run(init_db())

    if args.transport == "stdio":
        server.run(transport="stdio")
    else:
        server.run(transport=args.transport, host=args.host, port=args.port)
