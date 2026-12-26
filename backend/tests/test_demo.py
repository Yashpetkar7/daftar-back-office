"""Public demo mode: limits, purge, start over, and that none of it is on outside demo mode."""
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from daftar import config, demo
from daftar import db as dbm
from daftar.api.app import app


@pytest.fixture()
def demo_on(monkeypatch, generated):
    monkeypatch.setattr(config, "DEMO_MODE", True)
    monkeypatch.setattr(demo, "LIMITER", demo.RateLimiter())
    demo._last_purge[0] = 0.0
    yield
    demo._last_purge[0] = 0.0


def _make(c, name="Demo"):
    r = c.post("/api/workspaces", json={"name": name, "pack_id": "pharma_distributor", "answers": {}, "seed_demo": False})
    assert r.status_code == 200, r.text
    return r.json()


def test_off_by_default(generated):
    c = TestClient(app)
    assert c.get("/api/demo").json()["demo_mode"] is False
    w = _make(c)
    owner = next(u["id"] for u in w["users"] if u["role"] == "owner")
    assert c.post(f"/api/workspaces/{w['id']}/demo/reset", headers={"X-User-Id": owner}).status_code == 404


def test_visitor_counting_ignores_spoofed_left_entries():
    assert demo.visitor_of("6.6.6.6, 1.2.3.4", "10.0.0.1", hops=1) == "1.2.3.4"
    assert demo.visitor_of("6.6.6.6, 1.2.3.4, 10.0.0.9", "10.0.0.1", hops=2) == "1.2.3.4"
    assert demo.visitor_of("6.6.6.6", "10.0.0.1", hops=0) == "10.0.0.1"


def test_rate_limit_answers_429(demo_on, monkeypatch):
    monkeypatch.setattr(config, "DEMO_REQUESTS_PER_5_MIN", 3)
    c = TestClient(app)
    codes = [c.get("/api/packs").status_code for _ in range(5)]
    assert codes[:3] == [200, 200, 200] and codes[3:] == [429, 429]


def test_workspace_cap(demo_on, monkeypatch):
    c = TestClient(app)
    with dbm.get_engine().begin() as conn:
        n = conn.execute(select(func.count()).select_from(dbm.workspaces)).scalar()
    monkeypatch.setattr(config, "DEMO_MAX_WORKSPACES", n + 1)
    _make(c)
    r = c.post("/api/workspaces", json={"name": "x", "pack_id": "pharma_distributor", "answers": {}, "seed_demo": False})
    assert r.status_code == 429 and "full" in r.json()["detail"]


def test_purge_deletes_whole_expired_workspaces_only(demo_on):
    c = TestClient(app)
    old, new = _make(c, "old"), _make(c, "new")
    past = (datetime.now(timezone.utc) - timedelta(minutes=config.DEMO_RESET_MINUTES + 5)).isoformat(timespec="seconds").replace("+00:00", "Z")
    with dbm.get_engine().begin() as conn:
        conn.execute(dbm.workspaces.update().where(dbm.workspaces.c.id == old["id"]).values(created_at=past))
        gone = demo.purge_expired(conn)
        assert old["id"] in gone and new["id"] not in gone
        for t in dbm.metadata.sorted_tables:
            if "workspace_id" in t.c:
                assert conn.execute(select(func.count()).select_from(t).where(t.c.workspace_id == old["id"])).scalar() == 0
        assert conn.execute(select(func.count()).select_from(dbm.workspaces).where(dbm.workspaces.c.id == new["id"])).scalar() == 1


def test_start_over_makes_fresh_and_deletes_old(demo_on):
    c = TestClient(app)
    w = _make(c, "Mine")
    owner = next(u["id"] for u in w["users"] if u["role"] == "owner")
    r = c.post(f"/api/workspaces/{w['id']}/demo/reset", headers={"X-User-Id": owner})
    assert r.status_code == 200, r.text
    fresh = r.json()
    assert fresh["id"] != w["id"] and fresh["name"] == "Mine" and fresh["pack_id"] == "pharma_distributor"
    assert c.get(f"/api/workspaces/{w['id']}").status_code in (400, 404)
    assert c.post(f"/api/workspaces/{w['id']}/demo/reset").status_code in (401, 404)


def test_pack_saving_off_in_demo(demo_on):
    assert demo.info()["pack_saving"] is False
    from daftar import services_packgen as pg
    from daftar.services import ServiceError
    w = _make(TestClient(app))
    owner = next(u["id"] for u in w["users"] if u["role"] == "owner")
    with dbm.get_engine().begin() as conn, pytest.raises(ServiceError, match="off in the public demo"):
        pg.save_draft(conn, w["id"], "pd_missing", owner)


def test_scores_endpoint_lists_both_packs():
    r = TestClient(app).get("/api/scores").json()
    packs = {s["pack"].split("@")[0] for s in r["scorecards"]}
    assert {"pharma_distributor", "freight_forwarder"} <= packs
    assert r["attacks"] and r["attacks"]["held"] == r["attacks"]["attacks"]
