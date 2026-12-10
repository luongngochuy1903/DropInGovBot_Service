"""Gateway settings. Everything comes from environment variables so the same package runs anywhere."""
import logging
import os
import secrets
from dataclasses import dataclass

log = logging.getLogger("govbot.gateway")


def load_env() -> None:
    """Read the .env file (GOVBOT_ENV_FILE, else the nearest .env in the current folder or a parent). Variables already set in the
    environment win over the file. A relative GOVBOT_DB written in the file is taken relative to the FILE's folder, not to the
    folder the command happens to be run from, so `tenant add` and `serve` always use the same database."""
    try:
        from dotenv import find_dotenv, load_dotenv
    except ImportError:
        return
    path = os.environ.get("GOVBOT_ENV_FILE") or find_dotenv(".env", usecwd=True)
    if not path:
        return
    had_db = "GOVBOT_DB" in os.environ                 # set by the shell: leave it alone (a relative one then means the current folder)
    load_dotenv(path, override=False)
    db = os.environ.get("GOVBOT_DB")
    if db and not had_db and not os.path.isabs(db):
        os.environ["GOVBOT_DB"] = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(path)), db))


@dataclass(frozen=True)
class Settings:
    db_path: str = "data/gateway.db"
    signing_key: str = ""                 # signs the short-lived tokens; >= 32 chars; keep it secret
    token_ttl: int = 1800                 # seconds a token stays valid (the widget asks the host for a new one when it expires)
    session_ttl: int = 8 * 3600           # seconds a chat session stays valid
    max_body: int = 64 * 1024             # bytes accepted by /v1/chat
    max_session_body: int = 256 * 1024    # bytes accepted by /v1/session (carries the form description)
    session_rate_per_min: int = 30        # chat turns per minute for one chat session
    max_upload: int = 5 * 1024 * 1024     # bytes accepted for ONE uploaded file (/v1/upload)
    session_upload_bytes: int = 20 * 1024 * 1024   # total bytes of uploads one chat session may hold
    session_upload_files: int = 10        # files one chat session may hold
    upload_rate_per_min: int = 10         # uploads per minute for one chat session
    llm_timeout: float = 60.0             # seconds to wait for the LLM app before answering with a retryable error
    llm_url: str | None = None            # base URL of the LLM app, e.g. http://127.0.0.1:8010. Unset = built-in stub with canned replies.
    llm_service_key: str | None = None    # the LLM app's GOVBOT_SERVICE_KEY (sent as "Authorization: Bearer ..."); needed when llm_url is set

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
            max_upload=int(env("GOVBOT_MAX_UPLOAD", cls.max_upload)),
            upload_rate_per_min=int(env("GOVBOT_UPLOAD_RATE", cls.upload_rate_per_min)),
            llm_timeout=float(env("GOVBOT_LLM_TIMEOUT", cls.llm_timeout)),
            llm_url=env("GOVBOT_LLM_URL") or None,
            llm_service_key=env("GOVBOT_LLM_SERVICE_KEY") or None,
        )
