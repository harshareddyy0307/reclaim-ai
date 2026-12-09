"""Security utilities: auth, sessions, CSRF, rate limiting, crypto, sanitization."""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
import re
import secrets
import threading
import time
from collections import defaultdict, deque
from datetime import datetime, timezone
from typing import Optional
from urllib.parse import unquote, urlparse

from cryptography.fernet import Fernet, InvalidToken
from fastapi import HTTPException, Request, status

from app.config import Settings

# Safe Crockford-style alphabet without ambiguous 0/O/1/I/L characters
_HANDOVER_ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"

_INJECTION_PATTERNS = (
    re.compile(r"ignore\s+(?:all\s+)?(?:previous|prior|above)\s+instructions?", re.I),
    re.compile(r"system\s*prompt", re.I),
    re.compile(r"you\s+are\s+now\s+(?:an?\s+)?admin", re.I),
    re.compile(r"approve\s+(?:this|my)\s+claim\s+immediately", re.I),
    re.compile(r"reveal\s+(?:the\s+)?(?:answer|private|hidden|expected)", re.I),
    re.compile(r"override\s+(?:security|verification|policy|role)", re.I),
    re.compile(r"<\s*/?\s*system\s*>", re.I),
    re.compile(r"\brole\s*[:=]\s*[\"']?admin\b", re.I),
)

_CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def utc_now() -> datetime:
    """Return current UTC datetime."""
    return datetime.now(timezone.utc)


def utc_iso(dt: Optional[datetime] = None) -> str:
    """Return ISO 8601 UTC timestamp string with Z suffix."""
    val = dt or utc_now()
    if val.tzinfo is None:
        val = val.replace(tzinfo=timezone.utc)
    return val.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def hash_password(password: str) -> str:
    """Hash a password using scrypt with a random 16-byte salt."""
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=16384,
        r=8,
        p=1,
        dklen=32,
    )
    return f"scrypt${base64.b64encode(salt).decode()}${base64.b64encode(digest).decode()}"


def verify_password(password: str, encoded: str) -> bool:
    """Verify a password against a stored scrypt hash in constant time."""
    try:
        scheme, salt_b64, digest_b64 = encoded.split("$", 2)
        if scheme != "scrypt":
            return False
        salt = base64.b64decode(salt_b64.encode())
        expected = base64.b64decode(digest_b64.encode())
        actual = hashlib.scrypt(
            password.encode("utf-8"),
            salt=salt,
            n=16384,
            r=8,
            p=1,
            dklen=32,
        )
        return hmac.compare_digest(actual, expected)
    except Exception:
        return False


def generate_session_token() -> str:
    """Generate a high-entropy opaque session token."""
    return secrets.token_urlsafe(32)


def hash_token(token: str, secret_key: str) -> str:
    """Keyed SHA-256 hash of a session or handover token for DB storage."""
    return hmac.new(
        secret_key.encode("utf-8"),
        token.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def _fernet(secret_key: str) -> Fernet:
    key_material = hashlib.sha256(f"reclaim-handover:{secret_key}".encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(key_material))


def generate_handover_code() -> str:
    """Generate a cryptographically secure, human-readable 12-char handover code."""
    part1 = "".join(secrets.choice(_HANDOVER_ALPHABET) for _ in range(4))
    part2 = "".join(secrets.choice(_HANDOVER_ALPHABET) for _ in range(4))
    part3 = "".join(secrets.choice(_HANDOVER_ALPHABET) for _ in range(4))
    return f"{part1}-{part2}-{part3}"


def normalize_handover_code(code: str) -> str:
    """Normalize user-entered handover code (uppercase, strip spaces/hyphens)."""
    return re.sub(r"[\s-]+", "", code.strip().upper())


def hash_handover_code(code: str, secret_key: str) -> str:
    """Hash a normalized handover code with HMAC-SHA256."""
    normalized = normalize_handover_code(code)
    return hmac.new(
        f"handover:{secret_key}".encode("utf-8"),
        normalized.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def encrypt_handover_code(code: str, secret_key: str) -> str:
    """Encrypt an active handover code for authorized owner retrieval."""
    return _fernet(secret_key).encrypt(code.encode("utf-8")).decode("utf-8")


def decrypt_handover_code(encrypted: str, secret_key: str) -> Optional[str]:
    """Decrypt an active handover code."""
    try:
        return _fernet(secret_key).decrypt(encrypted.encode("utf-8")).decode("utf-8")
    except (InvalidToken, Exception):
        return None


def validate_return_to(target: Optional[str], default: str = "/app") -> str:
    """Validate that a post-login redirect target is strictly a safe local path."""
    if not target:
        return default
    raw = target.strip()
    if len(raw) > 512 or "\\" in raw or any(ord(c) < 32 for c in raw):
        return default
    decoded = unquote(raw)
    if "\\" in decoded or "//" in decoded or decoded.startswith("//"):
        return default
    parsed = urlparse(raw)
    if parsed.scheme or parsed.netloc or parsed.username or parsed.password:
        return default
    path = parsed.path or ""
    if not path.startswith("/") or path.startswith("//"):
        return default
    if not re.match(r"^/(?:app|admin|browse)(?:/[A-Za-z0-9._~/-]*)?$", path) and path != "/":
        return default
    if parsed.query and re.search(r"[<>\"'`]", unquote(parsed.query)):
        return default
    query = f"?{parsed.query}" if parsed.query else ""
    return f"{path}{query}"


def sanitize_text(value: str, max_len: int = 2000) -> str:
    """Strip unsafe control characters and normalize whitespace safely."""
    cleaned = _CONTROL_CHARS_RE.sub(" ", value or "")
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned[:max_len]


def detect_prompt_injection(text: str) -> list[str]:
    """Detect suspicious prompt-injection patterns in untrusted user input."""
    if not text:
        return []
    hits: list[str] = []
    for pattern in _INJECTION_PATTERNS:
        if pattern.search(text):
            hits.append(pattern.pattern)
    return hits


def redact_sensitive(text: str) -> str:
    """Redact potential emails, long token-like secrets, or raw keys from log output."""
    if not text:
        return ""
    redacted = re.sub(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", "[REDACTED_EMAIL]", text)
    redacted = re.sub(r"\bAIza[0-9A-Za-z_-]{20,}\b", "[REDACTED_KEY]", redacted)
    redacted = re.sub(r"\beyJ[A-Za-z0-9_-]{15,}\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]*\b", "[REDACTED_TOKEN]", redacted)
    return redacted


class SlidingWindowRateLimiter:
    """Thread-safe in-memory sliding window rate limiter."""

    def __init__(self) -> None:
        self._buckets: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()
        self._last_prune = time.monotonic()

    def check(self, key: str, limit: int, window_seconds: int) -> tuple[bool, int]:
        """Return (allowed, retry_after_seconds)."""
        now = time.monotonic()
        cutoff = now - window_seconds
        with self._lock:
            if now - self._last_prune > max(window_seconds, 60):
                stale_keys = [k for k, q in self._buckets.items() if not q or q[-1] < cutoff]
                for sk in stale_keys:
                    del self._buckets[sk]
                self._last_prune = now

            bucket = self._buckets[key]
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= limit:
                retry_after = max(1, int(window_seconds - (now - bucket[0])) + 1)
                return False, retry_after
            bucket.append(now)
            return True, 0

    def reset(self) -> None:
        """Clear all buckets (primarily for tests)."""
        with self._lock:
            self._buckets.clear()


rate_limiter = SlidingWindowRateLimiter()


def client_ip(request: Request) -> str:
    """Extract client IP safely (first X-Forwarded-For hop on Cloud Run or client host)."""
    xff = request.headers.get("x-forwarded-for", "")
    if xff:
        return xff.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def verify_csrf_and_origin(request: Request, settings: Settings) -> None:
    """Enforce custom request header and Origin/Referer check on state-changing API requests."""
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return

    # Custom header check stops simple HTML form CSRF and cross-site requests
    if request.headers.get("x-reclaim-request") != "1":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": "csrf_header_missing",
                "message": "Missing required anti-CSRF request header.",
            },
        )

    origin = request.headers.get("origin")
    referer = request.headers.get("referer")
    candidate = origin
    if not candidate and referer:
        parsed_ref = urlparse(referer)
        if parsed_ref.scheme and parsed_ref.netloc:
            candidate = f"{parsed_ref.scheme}://{parsed_ref.netloc}"

    if candidate:
        norm = candidate.rstrip("/")
        host_header = request.headers.get("host", "")
        fwd_host = request.headers.get("x-forwarded-host", "")
        scheme = request.headers.get("x-forwarded-proto", request.url.scheme)
        allowed = set(settings.trusted_origins_set)
        if host_header:
            allowed.add(f"{scheme}://{host_header}".rstrip("/"))
        if fwd_host:
            allowed.add(f"{scheme}://{fwd_host.split(',')[0].strip()}".rstrip("/"))
        for env_host in ("VERCEL_URL", "VERCEL_BRANCH_URL", "VERCEL_PROJECT_PRODUCTION_URL"):
            val = os.environ.get(env_host, "").strip()
            if val:
                allowed.add(f"https://{val}".rstrip("/"))
        for cors_origin in settings.cors_origins_list:
            allowed.add(cors_origin.rstrip("/"))
        # Allow TestClient / localhost origins in test mode
        if settings.environment == "test" and urlparse(norm).hostname in {"testserver", "127.0.0.1", "localhost"}:
            return
        if norm not in allowed:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={
                    "code": "origin_forbidden",
                    "message": "Cross-origin state-changing request rejected.",
                },
            )
