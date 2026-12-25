"""Smoke test of the HTTP API (demo flow) and of one mock system over MCP."""
import asyncio

from fastapi.testclient import TestClient


def test_demo_flow_over_http(generated):
    from daftar.api.app import app
    c = TestClient(app)
    w = c.post("/api/workspaces", json={"name": "demo", "pack_id": "pharma_distributor"}).json()
    ws = w["id"]
    H = {"X-User-Id": f"{ws}:clerk"}
    assert c.post(f"/api/workspaces/{ws}/demo-inbox/load", headers=H).json()["uploaded"] > 50
    res = c.post(f"/api/workspaces/{ws}/process", headers=H).json()
    assert sum(r["state"] == "matched" for r in res) == 15
    pend = c.get(f"/api/workspaces/{ws}/approvals").json()
    assert len(pend) == 5
    assert c.post(f"/api/workspaces/{ws}/approvals/{pend[0]['id']}", headers=H, json={"decision": "approve"}).status_code == 400
    assert c.post(f"/api/workspaces/{ws}/documents", json={"text": "x"}).status_code == 401
    a = c.post(f"/api/workspaces/{ws}/analyst", headers=H, json={"question": "How much is in dispute?"}).json()
    assert not a["refused"] and a["rows"]
    assert c.post(f"/api/workspaces/{ws}/pack", headers=H, json={"pack_id": "pharma_distributor"}).status_code == 403
    k = c.get(f"/api/workspaces/{ws}/kpis").json()
    assert all(x["value"] is not None for x in k)


def test_mcp_server_round_trip(generated):
    from mcp import Client
    from daftar.mcp_servers.servers import build_server

    async def go():
        async with Client(build_server("erp")) as cl:
            tools = await cl.list_tools()
            names = {t.name for t in tools.tools}
            assert {"get_invoice", "create_credit_note"} <= names
            r = await cl.call_tool("create_credit_note", {"workspace_id": "ws_nope000", "args": {"invoice_number": "X", "amount": "5"}})
            text = " ".join(getattr(b, "text", "") for b in r.content)
            assert "approval" in text
    asyncio.run(go())
