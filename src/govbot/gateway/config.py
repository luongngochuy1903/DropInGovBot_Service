"""Gateway settings. Everything comes from environment variables so the same package runs anywhere."""
import logging
import os
import secrets
from dataclasses import dataclass

log = logging.getLogger("govbot.gateway")


@dataclass(frozen=True)
class Settings:
    db_path: str = "data/gateway.db"
    signing_key: str = ""                 # signs the short-lived tokens; >= 32 chars; keep it secret
    token_ttl: int = 1800                 # seconds a token stays valid (the widget asks the host for a new one when it expires)
    session_ttl: int = 8 * 3600           # seconds a chat session stays valid
    max_body: int = 64 * 1024             # bytes accepted by /v1/chat
    max_session_body: int = 256 * 1024    # bytes accepted by /v1/session (carries the form description)
    session_rate_per_min: int = 30        # chat turns per minute for one chat session
    llm_timeout: float = 30.0             # seconds to wait for the LLM app before answering with a retryable error
    llm_url: str | None = None            # base URL of the LLM app (M3). Unset = built-in stub that returns canned replies.

    def __post_init__(self):
        if len(self.signing_key) < 32:
            raise ValueError("signing_key must be at least 32 characters (set GOVBOT_SIGNING_KEY)")

    @classmethod
    def from_env(cls) -> "Settings":
        key = os.environ.get("GOVBOT_SIGNING_KEY", "")
        if not key:
            key = secrets.token_urlsafe(48)
            log.warning("GOVBOT_SIGNING_KEY is not set: using a random key, so every token becomes invalid when the gateway restarts")
        env = os.environ.get
        return cls(
            db_path=env("GOVBOT_DB", cls.db_path),
            signing_key=key,
            token_ttl=int(env("GOVBOT_TOKEN_TTL", cls.token_ttl)),
            session_ttl=int(env("GOVBOT_SESSION_TTL", cls.session_ttl)),
            session_rate_per_min=int(env("GOVBOT_SESSION_RATE", cls.session_rate_per_min)),
            llm_url=env("GOVBOT_LLM_URL") or None,
        )
