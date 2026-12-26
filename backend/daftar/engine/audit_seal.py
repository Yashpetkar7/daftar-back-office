"""Tamper check for the audit log.

Every audit entry gets a seal: hash = sha256(previous hash + the entry's own fields), one chain per workspace, written
in the same transaction as the entry. Changing, removing or slipping in an entry later breaks the chain at that point,
and `verify` names the first entry where it breaks.

What it can and can't do: it shows that the log changed after it was written. It can't stop a change, and someone who
can write to the database could rebuild every seal; to catch that, keep the head hash somewhere else (the screen shows
it) and compare later. Entries written before sealing existed are reported as "not sealed (older)", not as tampered.
"""
from __future__ import annotations

import hashlib
import json
from typing import Any

from sqlalchemy import desc, select
from sqlalchemy.engine import Connection

from daftar.db import audit, audit_seals

GENESIS = "0" * 64
FIELDS = ("seq", "workspace_id", "ts", "actor", "kind", "entity", "entity_id", "from_state", "to_state", "detail_json", "pack_version")


def entry_hash(prev_hash: str, row: dict[str, Any]) -> str:
    """requires: prev_hash is 64 hex chars. ensures: any change to any field, or to prev_hash, changes the result."""
    body = json.dumps([row.get(f) for f in FIELDS], ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256((prev_hash + "\n" + body).encode("utf-8")).hexdigest()


def head(conn: Connection, ws_id: str) -> str:
    r = conn.execute(select(audit_seals.c.hash).where(audit_seals.c.workspace_id == ws_id).order_by(desc(audit_seals.c.seq)).limit(1)).first()
    return r[0] if r else GENESIS


def seal(conn: Connection, row: dict[str, Any]) -> str:
    """Seal one entry that was just written (row holds every audit field, seq included)."""
    prev = head(conn, row["workspace_id"])
    h = entry_hash(prev, row)
    conn.execute(audit_seals.insert().values(seq=row["seq"], workspace_id=row["workspace_id"], prev_hash=prev, hash=h))
    return h


def verify(conn: Connection, ws_id: str, expected_head: str | None = None) -> dict:
    """Walk the workspace's audit log in order and check every seal. Problems are listed oldest first."""
    rows = conn.execute(select(audit).where(audit.c.workspace_id == ws_id).order_by(audit.c.seq)).mappings().all()
    seals = {s["seq"]: dict(s) for s in conn.execute(select(audit_seals).where(audit_seals.c.workspace_id == ws_id)).mappings()}
    problems: list[dict] = []
    prev, sealed, legacy, started = GENESIS, 0, 0, False
    seen = set()
    for r in rows:
        r = dict(r)
        seen.add(r["seq"])
        s = seals.get(r["seq"])
        if s is None:
            if started:
                problems.append({"seq": r["seq"], "problem": "added", "text": "this entry has no seal: it was added outside Daftar"})
            else:
                legacy += 1
            continue
        started = True
        if s["prev_hash"] != prev:
            problems.append({"seq": r["seq"], "problem": "removed",
                             "text": "the entry before this one is missing or was replaced: the chain does not join up"})
        if entry_hash(s["prev_hash"], r) != s["hash"]:
            problems.append({"seq": r["seq"], "problem": "changed", "text": "this entry was changed after it was written"})
        prev = s["hash"]
        sealed += 1
    for seq in sorted(set(seals) - seen):
        problems.append({"seq": seq, "problem": "removed", "text": "a sealed entry was deleted from the log"})
    problems.sort(key=lambda p: p["seq"])
    out = {"ok": not problems, "entries": len(rows), "sealed": sealed, "older_unsealed": legacy, "problems": problems[:50],
           "problem_count": len(problems), "head_hash": prev}
    if expected_head:
        out["matches_saved_head"] = expected_head.strip().lower() in {prev} | {s["hash"] for s in seals.values()}
        out["saved_head_is_latest"] = expected_head.strip().lower() == prev
        if not out["matches_saved_head"]:
            out["ok"] = False
    return out
