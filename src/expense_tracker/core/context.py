from dataclasses import dataclass

from fastmcp.server.dependencies import get_access_token, get_http_headers

from expense_tracker.config import GoogleAuthConfig, get_default_user_id
from expense_tracker.core.auth import is_auth_enabled
from expense_tracker.core.validators import validate_user_id


@dataclass(frozen=True)
class AuthenticatedUser:
    user_id: str
    email: str = ""
    name: str = ""
    picture: str = ""
    authenticated: bool = False
    auth_mode: str = "local"


def _extract_token_user() -> AuthenticatedUser | None:
    try:
        token = get_access_token()
    except Exception:
        return None

    if token is None:
        return None

    claims = getattr(token, "claims", None) or {}
    sub = getattr(token, "subject", None) or claims.get("sub") or getattr(token, "client_id", None)
    if not sub:
        raise PermissionError("Access token is missing a subject ('sub') claim.")

    email = str(claims.get("email") or "").strip().lower()
    name = str(claims.get("name") or "").strip()
    picture = str(claims.get("picture") or "").strip()
    email_verified = claims.get("email_verified")

    allowed_emails = GoogleAuthConfig.from_env().allowed_emails
    if allowed_emails:
        if not email or email not in allowed_emails:
            raise PermissionError(f"Email '{email or 'unknown'}' is not authorized for this server.")
        if email_verified is False or str(email_verified).lower() == "false":
            raise PermissionError("Verified Google email is required.")

    raw_sub = str(sub).strip()
    canonical_uid = raw_sub if raw_sub.startswith("google:") else f"google:{raw_sub}"
    return AuthenticatedUser(
        user_id=validate_user_id(canonical_uid),
        email=email,
        name=name,
        picture=picture,
        authenticated=True,
        auth_mode="google_oauth",
    )


def get_current_user(user_id: str | None = None) -> AuthenticatedUser:
    """Resolve full user context. When auth is enabled, only verified token identity is accepted."""
    token_user = _extract_token_user()
    if token_user is not None:
        if user_id is not None and user_id.strip():
            requested = validate_user_id(user_id)
            if requested != token_user.user_id:
                raise PermissionError(
                    f"Authenticated user '{token_user.user_id}' cannot act as '{requested}'."
                )
        return token_user

    if is_auth_enabled():
        raise PermissionError("Authentication required. Please sign in with Google OAuth.")

    if user_id is not None and user_id.strip():
        return AuthenticatedUser(user_id=validate_user_id(user_id), auth_mode="local")

    try:
        headers = get_http_headers(include={"x-user-id"})
        header_uid = headers.get("x-user-id")
        if header_uid and header_uid.strip():
            return AuthenticatedUser(user_id=validate_user_id(header_uid), auth_mode="header")
    except Exception:
        pass

    return AuthenticatedUser(
        user_id=validate_user_id(get_default_user_id()),
        auth_mode="local",
    )


def resolve_user_id(user_id: str | None = None) -> str:
    """Resolve the effective user_id for the current request."""
    return get_current_user(user_id).user_id
