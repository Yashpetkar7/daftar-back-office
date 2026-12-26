"""Public demo mode: limits that let strangers try Daftar without wearing it out or keeping their data.

Off unless DAFTAR_DEMO_MODE=1. Then:
  - every workspace older than DAFTAR_DEMO_RESET_MINUTES is deleted, with all its rows, within about a minute, and
    "Start over" deletes the visitor's own workspace after making a fresh one (these are the only places anything
    deletes audit rows, and only whole demo workspaces);
  - at most DAFTAR_DEMO_MAX_WORKSPACES live workspaces and DAFTAR_DEMO_MAX_DOCUMENTS documents per workspace;
  - requests are rate-limited per visitor: all requests, writes, and heavy calls (rule search, pack drafts, processing);
  - saving a drafted pack (which writes a file on the server) is off; downloading it still works.
"""
from __future__ import annotations

import time
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone

from sqlalchemy import and_, delete, func, select
from sqlalchemy.engine import Connection

from daftar import config
from daftar import db as dbm

HEAVY = ("/learning/suggest", "/packbuilder/draft", "/process", "/demo-inbox/load")


def info() -> dict:
    return {"demo_mode": config.DEMO_MODE, "reset_minutes": config.DEMO_RESET_MINUTES if config.DEMO_MODE else None,
            "max_documents": config.DEMO_MAX_DOCUMENTS if config.DEMO_MODE else None,
            "pack_saving": not config.DEMO_MODE}


def delete_workspace(conn: Connection, ws_id: str) -> None:
    """Every row of one workspace, children first, then the workspace itself."""
    for t in reversed(dbm.metadata.sorted_tables):
        if t.name == "workspaces":
            continue
        if "workspace_id" in t.c:
            conn.execute(delete(t).where(t.c.workspace_id == ws_id))
    conn.execute(delete(dbm.workspaces).where(dbm.workspaces.c.id == ws_id))


def purge_expired(conn: Connection, now: datetime | None = None) -> list[str]:
    if not config.DEMO_MODE:
        return []
    now = now or datetime.now(timezone.utc)
    cutoff = (now - timedelta(minutes=config.DEMO_RESET_MINUTES)).isoformat(timespec="seconds").replace("+00:00", "Z")
    old = [r[0] for r in conn.execute(select(dbm.workspaces.c.id).where(dbm.workspaces.c.created_at < cutoff))]
    for ws in old:
        delete_workspace(conn, ws)
    return old


def check_new_workspace(conn: Connection) -> None:
    """Called before a workspace is made: purge expired ones, then refuse if the demo is full."""
    if not config.DEMO_MODE:
        return
    purge_expired(conn)
    n = conn.execute(select(func.count()).select_from(dbm.workspaces)).scalar() or 0
    if n >= config.DEMO_MAX_WORKSPACES:
        raise DemoLimit(f"the public demo is full right now ({n} workspaces); please try again in a few minutes")


def check_new_document(conn: Connection, ws_id: str, adding: int = 1) -> None:
    if not config.DEMO_MODE:
        return
    n = conn.execute(select(func.count()).select_from(dbm.documents).where(dbm.documents.c.workspace_id == ws_id)).scalar() or 0
    if n + adding > config.DEMO_MAX_DOCUMENTS:
        raise DemoLimit(f"the public demo keeps at most {config.DEMO_MAX_DOCUMENTS} documents per workspace; start a new workspace")


def visitor_of(forwarded_for: str | None, peer: str | None, hops: int | None = None) -> str:
    """The address the limits count. Only the entries that trusted proxies appended (from the right) are believed."""
    hops = config.TRUST_PROXY_HOPS if hops is None else hops
    if hops > 0 and forwarded_for:
        ips = [x.strip() for x in forwarded_for.split(",") if x.strip()]
        if len(ips) >= hops:
            return ips[-hops]
        if ips:
            return ips[0]
    return peer or "?"


_last_purge = [0.0]


def purge_if_due(engine, every_seconds: int = 60) -> None:
    """Expired demo workspaces go within about a minute, even when nobody makes a new one."""
    if not config.DEMO_MODE or time.monotonic() - _last_purge[0] < every_seconds:
        return
    _last_purge[0] = time.monotonic()
    with engine.begin() as conn:
        purge_expired(conn)


class DemoLimit(RuntimeError):
    pass


class RateLimiter:
    """Sliding five-minute windows per visitor, in memory (one server process)."""

    def __init__(self):
        self.hits: dict[tuple[str, str], deque] = defaultdict(deque)

    def allow(self, visitor: str, kind: str, limit: int, now: float | None = None) -> bool:
        now = now or time.monotonic()
        if len(self.hits) > 20_000:  # forget visitors with no hits in the window, so memory stays small
            for k in [k for k, v in self.hits.items() if not v or now - v[-1] > 300]:
                del self.hits[k]
        q = self.hits[(visitor, kind)]
        while q and now - q[0] > 300:
            q.popleft()
        if len(q) >= limit:
            return False
        q.append(now)
        return True

    def check(self, visitor: str, method: str, path: str) -> str | None:
        """None if allowed, else the reason in plain words."""
        if not self.allow(visitor, "all", config.DEMO_REQUESTS_PER_5_MIN):
            return "too many requests from you in five minutes; please wait a moment"
        if method in ("POST", "PUT", "DELETE", "PATCH"):
            if not self.allow(visitor, "write", config.DEMO_WRITES_PER_5_MIN):
                return "too many changes from you in five minutes; please wait a moment"
            if any(path.endswith(h) for h in HEAVY) and not self.allow(visitor, "heavy", config.DEMO_HEAVY_PER_5_MIN):
                return "this step is limited in the public demo; please wait a few minutes"
        return None


LIMITER = RateLimiter()
