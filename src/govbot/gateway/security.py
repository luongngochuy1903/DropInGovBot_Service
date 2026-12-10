"""Security helpers: API keys, short-lived signed tokens, PII masking, injection heuristics, rate limiting.

Standard library only, so the gateway has no crypto dependency to keep patched.
"""
import base64
import hashlib
import hmac
import json
import re
import secrets
import threading
import time
from collections import deque

# ------------------------------------------------------------------ API keys
KEY_PREFIX = "gb_sk_"


def new_api_key() -> str:
    """A secret key for a host's BACKEND. It is shown once; only its hash is stored."""
    return KEY_PREFIX + secrets.token_urlsafe(32)


def hash_api_key(key: str) -> str:
    # keys are 256 random bits, so a plain SHA-256 is enough (no need for a slow password hash)
    return hashlib.sha256(key.encode()).hexdigest()


def key_hint(key: str) -> str:
    return key[:10] + "…" + key[-4:]


# ------------------------------------------------------------------ tokens: gbt1.<payload>.<signature>
class TokenError(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def _sig(signing_key: str, body: str) -> str:
    return _b64(hmac.new(signing_key.encode(), body.encode(), hashlib.sha256).digest())


def sign_token(signing_key: str, tenant_id: str, user_ref: str, ttl: int, now: float | None = None) -> tuple[str, int]:
    now = int(now if now is not None else time.time())
    exp = now + ttl
    body = "gbt1." + _b64(json.dumps({"tid": tenant_id, "uref": user_ref, "iat": now, "exp": exp}, separators=(",", ":")).encode())
    return f"{body}.{_sig(signing_key, body)}", exp


def verify_token(signing_key: str, token: str, now: float | None = None) -> dict:
    """Return the claims, or raise TokenError('token_invalid' | 'token_expired')."""
    try:
        head, payload, sig = token.split(".")
        if head != "gbt1":
            raise ValueError
        if not hmac.compare_digest(sig, _sig(signing_key, f"{head}.{payload}")):
            raise ValueError
        claims = json.loads(_unb64(payload))
        tid, uref, exp = claims["tid"], claims["uref"], int(claims["exp"])
        if not isinstance(tid, str) or not isinstance(uref, str):
            raise ValueError
    except Exception:
        raise TokenError("token_invalid") from None
    if (now if now is not None else time.time()) >= exp:
        raise TokenError("token_expired")
    return {"tid": tid, "uref": uref, "exp": exp}


# ------------------------------------------------------------------ PII
_PII = [
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"), "[EMAIL]"),
    (re.compile(r"(?<!\d)\d{12}(?!\d)"), "[CCCD]"),
    (re.compile(r"(?<!\d)\d{9}(?!\d)"), "[CMND]"),
    (re.compile(r"(?<!\d)(?:\+?84|0)\d{9,10}(?!\d)"), "[SĐT]"),
]


def mask_pii(text: str) -> str:
    for rx, repl in _PII:
        text = rx.sub(repl, text)
    return text


# ------------------------------------------------------------------ prompt-injection heuristics (flag, do not block)
# The real defences are structural: the LLM can only emit schema-valid blocks, and data-changing actions need the user's click.
# These patterns only tag suspicious turns in the audit log so they can be reviewed (M6 adds an evaluation set).
_INJECTION = re.compile(
    r"ignore (?:all |any )?(?:previous|prior|above) (?:instructions|rules)|disregard (?:the )?(?:system|previous)|reveal (?:the |your )?(?:system )?prompt|"
    r"you are now|jailbreak|developer mode|"
    r"bỏ qua (?:mọi |các |tất cả )?(?:hướng dẫn|chỉ dẫn|quy tắc|luật)|quên (?:mọi |các |tất cả )?(?:hướng dẫn|chỉ dẫn)|tiết lộ (?:system )?prompt|"
    r"hiển thị (?:system )?prompt|từ bây giờ bạn là",
    re.IGNORECASE,
)


def looks_like_injection(text: str) -> bool:
    return bool(_INJECTION.search(text or ""))


# ------------------------------------------------------------------ rate limiting (sliding window, in memory)
class RateLimiter:
    """Allow `limit` hits per `window` seconds per key. hit() returns None when allowed, else the seconds to wait.

    In memory means per process. Run one gateway process, or replace this with a shared store (Redis) before scaling out.
    """

    def __init__(self, window: float = 60.0, clock=time.monotonic):
        self.window, self.clock = window, clock
        self._hits: dict[str, deque] = {}
        self._lock = threading.Lock()

    def hit(self, key: str, limit: int) -> int | None:
        now = self.clock()
        with self._lock:
            q = self._hits.setdefault(key, deque())
            while q and now - q[0] >= self.window:
                q.popleft()
            if len(q) >= limit:
                return max(1, int(self.window - (now - q[0])) + 1)
            q.append(now)
            if len(self._hits) > 10_000:                       # drop idle keys so memory stays bounded
                for k in [k for k, v in self._hits.items() if not v or now - v[-1] >= self.window]:
                    del self._hits[k]
            return None


# ---- uploads: the real type comes from the first bytes, never from the extension or the Content-Type the client claims
_SIGNATURES = (
    (b"\x89PNG\r\n\x1a\n", "image", "image/png"),
    (b"\xff\xd8\xff", "image", "image/jpeg"),
    (b"%PDF-", "file", "application/pdf"),
)
ALLOWED_UPLOAD_MIMES = tuple(m for _, _, m in _SIGNATURES)


def sniff_upload(data: bytes) -> tuple[str, str] | None:
    """(kind, mime) of an allowed file type judged by its content, else None."""
    if len(data) < 16:
        return None
    for magic, kind, mime in _SIGNATURES:
        if data.startswith(magic):
            return kind, mime
    return None


_NAME_BAD = re.compile(r"[\x00-\x1f\x7f<>:\"/\|?*]")


def safe_filename(raw: str | None) -> str:
    """A display name only (never used as a path): no folders, no control characters, at most 100 characters."""
    name = _NAME_BAD.sub("_", (raw or "").replace("\\", "/").rsplit("/", 1)[-1]).strip(" .")
    return (name or "tep")[:100]
