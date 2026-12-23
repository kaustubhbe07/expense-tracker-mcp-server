from dataclasses import dataclass
import os

# Project root is two levels up from src/expense_tracker/config.py
PACKAGE_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.abspath(os.path.join(PACKAGE_DIR, "..", ".."))

DEFAULT_DB_PATH = os.path.join(PROJECT_ROOT, "expenses.db")
DEFAULT_CATEGORIES_PATH = os.path.join(PROJECT_ROOT, "categories.json")


def get_database_url() -> str:
    return os.environ.get("DATABASE_URL", "").strip()


def is_postgres_configured() -> bool:
    url = get_database_url().lower()
    return url.startswith("postgres://") or url.startswith("postgresql://")


def get_db_path() -> str:
    return os.path.abspath(os.environ.get("EXPENSE_DB_PATH", DEFAULT_DB_PATH))


def get_categories_path() -> str:
    return os.path.abspath(os.environ.get("EXPENSE_CATEGORIES_PATH", DEFAULT_CATEGORIES_PATH))


def get_default_user_id() -> str:
    return os.environ.get("EXPENSE_DEFAULT_USER_ID", "default")


@dataclass(frozen=True)
class PostgresConfig:
    dsn: str
    min_size: int = 1
    max_size: int = 10
    statement_cache_size: int = 100

    @classmethod
    def from_env(cls) -> "PostgresConfig":
        dsn = get_database_url()
        default_cache = "0" if "pgbouncer=true" in dsn.lower() else "100"
        return cls(
            dsn=dsn,
            min_size=max(1, int(os.environ.get("PG_POOL_MIN_SIZE", "1"))),
            max_size=max(1, int(os.environ.get("PG_POOL_MAX_SIZE", "10"))),
            statement_cache_size=max(
                0, int(os.environ.get("PG_STATEMENT_CACHE_SIZE", default_cache))
            ),
        )


@dataclass(frozen=True)
class ServerConfig:
    transport: str = "stdio"
    host: str = "127.0.0.1"
    port: int = 8000

    @classmethod
    def from_env(cls) -> "ServerConfig":
        return cls(
            transport=os.environ.get("MCP_TRANSPORT", "stdio"),
            host=os.environ.get("MCP_HOST", "127.0.0.1"),
            port=int(os.environ.get("MCP_PORT", "8000")),
        )


@dataclass(frozen=True)
class GoogleAuthConfig:
    client_id: str = ""
    client_secret: str | None = None
    base_url: str = ""
    redirect_path: str = "/auth/callback"
    jwt_signing_key: str | None = None
    cache_ttl_seconds: int = 300
    allowed_emails: frozenset[str] = frozenset()
    auth_mode: str = "auto"

    @classmethod
    def from_env(cls, server_config: ServerConfig | None = None) -> "GoogleAuthConfig":
        srv = server_config or ServerConfig.from_env()
        raw_emails = os.environ.get("ALLOWED_USER_EMAILS", "")
        allowed = frozenset(
            e.strip().lower() for e in raw_emails.split(",") if e.strip()
        )
        default_base = (
            f"http://{srv.host}:{srv.port}" if srv.transport != "stdio" else "http://127.0.0.1:8000"
        )
        raw_secret = os.environ.get("GOOGLE_OAUTH_CLIENT_SECRET", "").strip() or None
        raw_jwt_key = os.environ.get("OAUTH_JWT_SIGNING_KEY", "").strip() or None
        raw_ttl = os.environ.get("GOOGLE_TOKEN_CACHE_TTL", "300").strip()
        return cls(
            client_id=os.environ.get("GOOGLE_OAUTH_CLIENT_ID", "").strip(),
            client_secret=raw_secret,
            base_url=os.environ.get("OAUTH_BASE_URL", default_base).strip().rstrip("/"),
            redirect_path=os.environ.get("GOOGLE_OAUTH_REDIRECT_PATH", "/auth/callback").strip()
            or "/auth/callback",
            jwt_signing_key=raw_jwt_key,
            cache_ttl_seconds=max(0, int(raw_ttl)) if raw_ttl else 300,
            allowed_emails=allowed,
            auth_mode=os.environ.get("MCP_AUTH_MODE", "auto").strip().lower(),
        )

    @property
    def enabled(self) -> bool:
        if self.auth_mode in ("none", "off", "disabled"):
            return False
        if self.auth_mode == "google":
            return True
        return bool(self.client_id)
