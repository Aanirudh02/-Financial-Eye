"""Password hashing and access tokens."""

from datetime import UTC, datetime, timedelta

import jwt
from pwdlib import PasswordHash

from app.core.config import get_settings

ALGORITHM = "HS256"
MIN_SECRET_LENGTH = 32

password_hash = PasswordHash.recommended()  # Argon2id

# Checked against when the email is unknown, so a wrong email takes as long as a wrong password.
_DUMMY_HASH = password_hash.hash("not-a-real-password")


def signing_key() -> str:
    secret = get_settings().jwt_secret
    if len(secret) < MIN_SECRET_LENGTH:
        raise RuntimeError(
            f"JWT_SECRET must be set to at least {MIN_SECRET_LENGTH} characters. "
            'Generate one with: python -c "import secrets; print(secrets.token_urlsafe(48))"'
        )
    return secret


def hash_password(password: str) -> str:
    return password_hash.hash(password)


def verify_password(password: str, hashed: str | None) -> bool:
    if hashed is None:
        password_hash.verify(password, _DUMMY_HASH)
        return False
    return password_hash.verify(password, hashed)


def create_access_token(user_id: int) -> tuple[str, int]:
    """Returns the token and its lifetime in seconds."""
    lifetime = timedelta(hours=get_settings().jwt_expire_hours)
    now = datetime.now(UTC)
    claims = {"sub": str(user_id), "iat": now, "exp": now + lifetime}
    return jwt.encode(claims, signing_key(), algorithm=ALGORITHM), int(lifetime.total_seconds())


def read_access_token(token: str) -> int | None:
    """The user id in a valid token, or None if the token is invalid or expired."""
    try:
        claims = jwt.decode(
            token, signing_key(), algorithms=[ALGORITHM], options={"require": ["exp", "sub"]}
        )
        return int(claims["sub"])
    except (jwt.InvalidTokenError, ValueError):
        return None
