import os
import secrets
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Dict, Optional, Tuple

import bcrypt
import jwt
from jwt.exceptions import InvalidTokenError

SECRET_KEY = os.getenv("SECRET_KEY")
if not SECRET_KEY:
    if os.getenv("ENVIRONMENT") == "production":
        raise RuntimeError("SECRET_KEY environment variable is required in production!")
    # Ephemeral per-process random key for local development/testing (never a hardcoded secret)
    SECRET_KEY = secrets.token_urlsafe(32)

ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 30
REFRESH_TOKEN_EXPIRE_DAYS = 7

# In-memory token revocation list (jti -> exp unix timestamp)
_REVOKED_JTIS: Dict[str, float] = {}
# Single-use short-lived WebSocket tickets (ticket -> (user_id, email, role, expires_at))
_WS_TICKETS: Dict[str, Tuple[int, str, str, float]] = {}


def _prune_revoked() -> None:
    now = time.time()
    expired = [jti for jti, exp in _REVOKED_JTIS.items() if exp <= now]
    for jti in expired:
        _REVOKED_JTIS.pop(jti, None)


def verify_password(plain_password, hashed_password):
    try:
        return bcrypt.checkpw(plain_password.encode("utf-8"), hashed_password.encode("utf-8"))
    except Exception as e:
        print(f"Bcrypt verification error: {e}")
        return False


def get_password_hash(password):
    salt = bcrypt.gensalt(rounds=12)
    hashed = bcrypt.hashpw(password.encode("utf-8"), salt)
    return hashed.decode("utf-8")


def create_access_token(data: dict, expires_delta: Optional[timedelta] = None):
    to_encode = data.copy()
    expire = datetime.now(timezone.utc) + (expires_delta or timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES))
    to_encode.update({"exp": expire, "type": "access", "jti": uuid.uuid4().hex})
    return jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)


def create_refresh_token(data: dict):
    to_encode = data.copy()
    expire = datetime.now(timezone.utc) + timedelta(days=REFRESH_TOKEN_EXPIRE_DAYS)
    to_encode.update({"exp": expire, "type": "refresh", "jti": uuid.uuid4().hex})
    return jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)


def revoke_token(token: str) -> bool:
    """Revoke a JWT (access or refresh) by its jti until its natural expiration."""
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
    except InvalidTokenError:
        return False
    jti = payload.get("jti")
    exp = payload.get("exp")
    if jti:
        _prune_revoked()
        _REVOKED_JTIS[jti] = float(exp) if exp else (time.time() + ACCESS_TOKEN_EXPIRE_MINUTES * 60)
        return True
    return False


def is_token_revoked(payload: dict) -> bool:
    jti = payload.get("jti")
    if not jti:
        return False
    _prune_revoked()
    return jti in _REVOKED_JTIS


def decode_access_token(token: str):
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        if payload.get("type") != "access":
            return None
        if is_token_revoked(payload):
            return None
        return payload
    except InvalidTokenError:
        return None


def decode_refresh_token(token: str):
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        if payload.get("type") != "refresh":
            return None
        if is_token_revoked(payload):
            return None
        return payload
    except InvalidTokenError:
        return None


def create_ws_ticket(user_id: int, email: str, role: str, ttl_seconds: int = 30) -> str:
    """Issue a single-use short-lived WebSocket authentication ticket."""
    now = time.time()
    stale = [k for k, v in _WS_TICKETS.items() if v[3] <= now]
    for k in stale:
        _WS_TICKETS.pop(k, None)
    ticket = secrets.token_urlsafe(32)
    _WS_TICKETS[ticket] = (user_id, email, role, now + ttl_seconds)
    return ticket


def consume_ws_ticket(ticket: str) -> Optional[Tuple[int, str, str]]:
    """Consume a single-use WebSocket ticket if valid and unexpired."""
    if not ticket:
        return None
    entry = _WS_TICKETS.pop(ticket, None)
    if not entry:
        return None
    user_id, email, role, expires_at = entry
    if time.time() > expires_at:
        return None
    return (user_id, email, role)
