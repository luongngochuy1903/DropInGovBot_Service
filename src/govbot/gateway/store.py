"""SQLite storage: tenants, their allowed origins, API keys (hashed), chat sessions and the audit log."""
import json
import re
import secrets
import sqlite3
import threading
import time
from contextlib import closing
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from ..schema import BLOCK_TYPES, INPUT_TYPES, LLM_BLOCKS

_ORIGIN = re.compile(r"^https?://[A-Za-z0-9.\-]+(:\d{1,5})?$")


def normalize_origin(origin: str) -> str:
    """'HTTP://Localhost:8000/' -> 'http://localhost:8000'. Raises ValueError for anything that is not a bare origin."""
    o = (origin or "").strip().rstrip("/").lower()
    if not _ORIGIN.match(o):
        raise ValueError(f"not a valid origin (expected scheme://host[:port]): {origin!r}")
    return o


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass
class Tenant:
    id: str
    name: str
    allowed_blocks: list[str]
    rate_per_min: int
    daily_quota: int
    active: bool
    form_schema: dict = field(default_factory=dict)   # what the tenant registered about its app for the LLM (may be empty)
    allowed_inputs: list[str] = field(default_factory=lambda: ["text"])   # input tags the tenant may send; files/images are opt-in


def known_blocks(blocks: list[str]) -> list[str]:
    """Drop block names this version no longer has (a database from an older version may list them); 'text' always stays."""
    kept = [b for b in dict.fromkeys(blocks) if b in BLOCK_TYPES]
    return kept if "text" in kept else ["text", *kept]


def known_inputs(inputs: list[str]) -> list[str]:
    kept = [i for i in dict.fromkeys(inputs) if i in INPUT_TYPES]
    return kept if "text" in kept else ["text", *kept]


@dataclass
class Upload:
    id: str
    tenant_id: str
    session_id: str
    kind: str          # "image" | "file"
    mime: str
    name: str
    size: int
    data: bytes = b""


@dataclass
class Session:
    id: str
    tenant_id: str
    user_ref: str
    origin: str
    llm_session_id: str
    catalogue: list[str]
    form_hash: str
    expires_at: int
    init_json: str = "{}"          # the InitRequest sent to the LLM app, kept so a lost LLM session can be re-created


SCHEMA = """
CREATE TABLE IF NOT EXISTS tenants (
  id TEXT PRIMARY KEY, name TEXT NOT NULL, allowed_blocks TEXT NOT NULL,
  rate_per_min INTEGER NOT NULL DEFAULT 120, daily_quota INTEGER NOT NULL DEFAULT 5000,
  active INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL, form_schema TEXT NOT NULL DEFAULT '{}', allowed_inputs TEXT NOT NULL DEFAULT '["text"]');
CREATE TABLE IF NOT EXISTS tenant_origins (
  tenant_id TEXT NOT NULL REFERENCES tenants(id), origin TEXT NOT NULL, PRIMARY KEY (tenant_id, origin));
CREATE INDEX IF NOT EXISTS ix_origin ON tenant_origins(origin);
CREATE TABLE IF NOT EXISTS api_keys (
  id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL REFERENCES tenants(id), hint TEXT NOT NULL,
  key_hash TEXT NOT NULL UNIQUE, active INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL, last_used_at TEXT);
CREATE TABLE IF NOT EXISTS sessions (
  id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, user_ref TEXT NOT NULL, origin TEXT NOT NULL,
  llm_session_id TEXT NOT NULL, catalogue TEXT NOT NULL, form_hash TEXT NOT NULL, created_at TEXT NOT NULL, expires_at INTEGER NOT NULL,
  init_json TEXT NOT NULL DEFAULT '{}');
CREATE TABLE IF NOT EXISTS uploads (
  id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, session_id TEXT NOT NULL, kind TEXT NOT NULL, mime TEXT NOT NULL, name TEXT NOT NULL,
  size INTEGER NOT NULL, data BLOB NOT NULL, created_at TEXT NOT NULL, expires_at INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS ix_uploads_session ON uploads(session_id);
CREATE TABLE IF NOT EXISTS audit (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, tenant_id TEXT, session_id TEXT,
  event TEXT NOT NULL, status TEXT NOT NULL, detail TEXT NOT NULL DEFAULT '{}');
CREATE INDEX IF NOT EXISTS ix_audit_usage ON audit(tenant_id, event, ts);
"""


class Store:
    def __init__(self, path: str):
        self.path = path
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._mem = sqlite3.connect(":memory:", check_same_thread=False) if path == ":memory:" else None
        self._lock = threading.Lock()
        with self._conn() as c:
            c.executescript(SCHEMA)
            for ddl in ("ALTER TABLE sessions ADD COLUMN init_json TEXT NOT NULL DEFAULT '{}'",          # databases from older versions
                        "ALTER TABLE tenants ADD COLUMN form_schema TEXT NOT NULL DEFAULT '{}'",
                        "ALTER TABLE tenants ADD COLUMN allowed_inputs TEXT NOT NULL DEFAULT '[\"text\"]'"):   # lack these columns
                try:
                    c.execute(ddl)
                except sqlite3.OperationalError:
                    pass

    def _conn(self):
        if self._mem is not None:
            return _Shared(self._mem, self._lock)
        c = sqlite3.connect(self.path, timeout=10)
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("PRAGMA foreign_keys=ON")
        return _Closing(c)

    # ---- tenants and keys (used by the CLI and the tests)
    def create_tenant(self, name: str, origins: list[str], blocks: list[str] | None = None,
                      rate_per_min: int = 120, daily_quota: int = 5000, inputs: list[str] | None = None) -> Tenant:
        blocks = list(dict.fromkeys(blocks or LLM_BLOCKS))
        bad = [b for b in blocks if b not in BLOCK_TYPES]
        if bad:
            raise ValueError(f"unknown block types: {bad}")
        norm = [normalize_origin(o) for o in origins]
        tid = "ten_" + secrets.token_hex(6)
        with self._conn() as c:
            c.execute("INSERT INTO tenants(id,name,allowed_blocks,rate_per_min,daily_quota,created_at) VALUES(?,?,?,?,?,?)",
                      (tid, name, json.dumps(blocks), rate_per_min, daily_quota, _now()))
            c.executemany("INSERT OR IGNORE INTO tenant_origins VALUES(?,?)", [(tid, o) for o in norm])
        if inputs:
            self.set_inputs(tid, inputs)
        return self.get_tenant(tid)

    def add_origin(self, tenant_id: str, origin: str) -> None:
        with self._conn() as c:
            c.execute("INSERT OR IGNORE INTO tenant_origins VALUES(?,?)", (tenant_id, normalize_origin(origin)))

    def set_active(self, tenant_id: str, active: bool) -> None:
        with self._conn() as c:
            c.execute("UPDATE tenants SET active=? WHERE id=?", (int(active), tenant_id))

    def set_blocks(self, tenant_id: str, blocks: list[str]) -> None:
        blocks = list(dict.fromkeys(blocks))
        bad = [b for b in blocks if b not in BLOCK_TYPES]
        if bad or not blocks:
            raise ValueError(f"unknown or empty block types: {bad or blocks}")
        with self._conn() as c:
            c.execute("UPDATE tenants SET allowed_blocks=? WHERE id=?", (json.dumps(blocks), tenant_id))

    def set_inputs(self, tenant_id: str, inputs: list[str]) -> None:
        inputs = list(dict.fromkeys(inputs))
        bad = [i for i in inputs if i not in INPUT_TYPES]
        if bad or not inputs:
            raise ValueError(f"unknown or empty input types: {bad or inputs} (known: {', '.join(INPUT_TYPES)})")
        with self._conn() as c:
            c.execute("UPDATE tenants SET allowed_inputs=? WHERE id=?", (json.dumps(known_inputs(inputs)), tenant_id))

    def set_form_schema(self, tenant_id: str, schema: dict) -> None:
        """Register what the LLM should know about this tenant's app (the field list its init call needs). Set by an admin, never by the widget."""
        if not isinstance(schema, dict):
            raise ValueError("the form schema must be a JSON object")
        with self._conn() as c:
            c.execute("UPDATE tenants SET form_schema=? WHERE id=?", (json.dumps(schema, ensure_ascii=False), tenant_id))

    def get_tenant(self, tenant_id: str) -> Tenant | None:
        with self._conn() as c:
            r = c.execute("SELECT id,name,allowed_blocks,rate_per_min,daily_quota,active,form_schema,allowed_inputs FROM tenants WHERE id=?", (tenant_id,)).fetchone()
        return Tenant(r[0], r[1], known_blocks(json.loads(r[2])), r[3], r[4], bool(r[5]), json.loads(r[6] or "{}"),
                                                                                                  known_inputs(json.loads(r[7] or '["text"]'))) if r else None

    def list_tenants(self) -> list[Tenant]:
        with self._conn() as c:
            ids = [r[0] for r in c.execute("SELECT id FROM tenants ORDER BY created_at")]
        return [self.get_tenant(i) for i in ids]

    def origins_of(self, tenant_id: str) -> list[str]:
        with self._conn() as c:
            return [r[0] for r in c.execute("SELECT origin FROM tenant_origins WHERE tenant_id=? ORDER BY origin", (tenant_id,))]

    def origin_allowed(self, tenant_id: str, origin: str) -> bool:
        with self._conn() as c:
            return c.execute("SELECT 1 FROM tenant_origins WHERE tenant_id=? AND origin=?", (tenant_id, origin)).fetchone() is not None

    def origin_known(self, origin: str) -> bool:
        """Is this origin allowed for ANY tenant? Used only to answer CORS preflight; real checks are per tenant."""
        with self._conn() as c:
            return c.execute("SELECT 1 FROM tenant_origins WHERE origin=? LIMIT 1", (origin,)).fetchone() is not None

    def add_key(self, tenant_id: str, key_hash: str, hint: str) -> str:
        kid = "key_" + secrets.token_hex(6)
        with self._conn() as c:
            c.execute("INSERT INTO api_keys(id,tenant_id,hint,key_hash,created_at) VALUES(?,?,?,?,?)", (kid, tenant_id, hint, key_hash, _now()))
        return kid

    def find_tenant_by_key(self, key_hash: str) -> Tenant | None:
        """The tenant owning an ACTIVE key (also stamps last_used_at)."""
        with self._conn() as c:
            r = c.execute("SELECT id, tenant_id FROM api_keys WHERE key_hash=? AND active=1", (key_hash,)).fetchone()
            if r:
                c.execute("UPDATE api_keys SET last_used_at=? WHERE id=?", (_now(), r[0]))
        return self.get_tenant(r[1]) if r else None

    def revoke_key(self, key_id: str) -> bool:
        with self._conn() as c:
            return c.execute("UPDATE api_keys SET active=0 WHERE id=?", (key_id,)).rowcount > 0

    def list_keys(self, tenant_id: str) -> list[dict]:
        with self._conn() as c:
            rows = c.execute("SELECT id,hint,active,created_at,last_used_at FROM api_keys WHERE tenant_id=? ORDER BY created_at", (tenant_id,)).fetchall()
        return [dict(id=r[0], hint=r[1], active=bool(r[2]), created_at=r[3], last_used_at=r[4]) for r in rows]

    # ---- chat sessions
    def create_session(self, s: Session) -> None:
        with self._conn() as c:
            c.execute("INSERT INTO sessions(id,tenant_id,user_ref,origin,llm_session_id,catalogue,form_hash,created_at,expires_at,init_json) VALUES(?,?,?,?,?,?,?,?,?,?)",
                      (s.id, s.tenant_id, s.user_ref, s.origin, s.llm_session_id, json.dumps(s.catalogue), s.form_hash, _now(), s.expires_at, s.init_json))

    def get_session(self, session_id: str) -> Session | None:
        with self._conn() as c:
            r = c.execute("SELECT id,tenant_id,user_ref,origin,llm_session_id,catalogue,form_hash,expires_at,init_json FROM sessions WHERE id=?", (session_id,)).fetchone()
        return Session(r[0], r[1], r[2], r[3], r[4], known_blocks(json.loads(r[5])), r[6], r[7], r[8]) if r else None

    def set_llm_session(self, session_id: str, llm_session_id: str) -> None:
        with self._conn() as c:
            c.execute("UPDATE sessions SET llm_session_id=? WHERE id=?", (llm_session_id, session_id))

    def purge_expired_sessions(self) -> int:
        with self._conn() as c:
            c.execute("DELETE FROM uploads WHERE expires_at<?", (int(time.time()),))
            return c.execute("DELETE FROM sessions WHERE expires_at<?", (int(time.time()),)).rowcount

    # ---- uploads (files and images the user attached; kept only while the chat session lives)
    def add_upload(self, u: Upload, expires_at: int) -> None:
        with self._conn() as c:
            c.execute("INSERT INTO uploads(id,tenant_id,session_id,kind,mime,name,size,data,created_at,expires_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
                      (u.id, u.tenant_id, u.session_id, u.kind, u.mime, u.name, u.size, u.data, _now(), expires_at))

    def get_upload(self, upload_id: str, session_id: str, tenant_id: str, with_data: bool = False) -> Upload | None:
        """Only the owner session (and tenant) can see an upload; anything else looks like 'not found'."""
        with self._conn() as c:
            r = c.execute(f"SELECT id,tenant_id,session_id,kind,mime,name,size{',data' if with_data else ''} FROM uploads "
                          "WHERE id=? AND session_id=? AND tenant_id=? AND expires_at>=?", (upload_id, session_id, tenant_id, int(time.time()))).fetchone()
        return Upload(*r) if r else None

    def upload_usage(self, session_id: str) -> tuple[int, int]:
        """(number of files, total bytes) the session already holds."""
        with self._conn() as c:
            n, total = c.execute("SELECT COUNT(*), COALESCE(SUM(size),0) FROM uploads WHERE session_id=?", (session_id,)).fetchone()
        return n, total

    # ---- audit
    def audit(self, event: str, status: str, tenant_id: str | None = None, session_id: str | None = None, detail: dict | None = None) -> None:
        with self._conn() as c:
            c.execute("INSERT INTO audit(ts,tenant_id,session_id,event,status,detail) VALUES(?,?,?,?,?,?)",
                      (_now(), tenant_id, session_id, event, status, json.dumps(detail or {}, ensure_ascii=False)))

    def audit_rows(self, tenant_id: str | None = None, event: str | None = None, limit: int = 100) -> list[dict]:
        q, args = "SELECT ts,tenant_id,session_id,event,status,detail FROM audit WHERE 1=1", []
        if tenant_id:
            q += " AND tenant_id=?"; args.append(tenant_id)
        if event:
            q += " AND event=?"; args.append(event)
        q += " ORDER BY id DESC LIMIT ?"; args.append(limit)
        with self._conn() as c:
            rows = c.execute(q, args).fetchall()
        return [dict(ts=r[0], tenant_id=r[1], session_id=r[2], event=r[3], status=r[4], detail=json.loads(r[5])) for r in rows]

    def chats_today(self, tenant_id: str) -> int:
        """Chat turns accepted today (UTC): the daily quota is measured on the audit log, so it survives restarts."""
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        with self._conn() as c:
            return c.execute("SELECT COUNT(*) FROM audit WHERE tenant_id=? AND event='chat' AND ts>=?", (tenant_id, today)).fetchone()[0]


class _Closing:
    """sqlite3 connection that commits on success, rolls back on error and always closes."""

    def __init__(self, c):
        self.c = c

    def __enter__(self):
        return self.c

    def __exit__(self, et, ev, tb):
        with closing(self.c):
            (self.c.rollback if et else self.c.commit)()


class _Shared:
    """The single in-memory connection (tests): serialised with a lock."""

    def __init__(self, c, lock):
        self.c, self.lock = c, lock

    def __enter__(self):
        self.lock.acquire()
        return self.c

    def __exit__(self, et, ev, tb):
        try:
            (self.c.rollback if et else self.c.commit)()
        finally:
            self.lock.release()
