"""Serve the mock systems over MCP (streamable HTTP), one server per system.

    python -m daftar.mcp_servers.servers erp --port 8101
    python -m daftar.mcp_servers.servers wms --port 8102   (crm 8103, mail 8104, einvoice 8105)

The tools are the same functions the engine calls in-process (tools.py), with the same guards:
write tools refuse to run without an approved proposal id. Replacing a mock with a real ERP means
pointing Daftar at that system's MCP server instead.
"""
from __future__ import annotations

import argparse
from typing import Any

from mcp.server.mcpserver import MCPServer

from daftar import db as dbm
from daftar.mcp_servers.tools import TOOLS, ToolError

SYSTEMS = ["erp", "wms", "crm", "mail", "einvoice"]
DEFAULT_PORTS = {"erp": 8101, "wms": 8102, "crm": 8103, "mail": 8104, "einvoice": 8105}


def build_server(system: str, url: str | None = None) -> MCPServer:
    if system not in SYSTEMS:
        raise ValueError(f"unknown system {system}")
    srv = MCPServer(name=f"daftar-{system}", instructions=f"Mock {system} for Daftar. Write tools need an approved proposal id.")
    for name, t in TOOLS.items():
        if not name.startswith(system + "."):
            continue

        def make(tool=t):
            def handler(workspace_id: str, args: dict[str, Any]) -> dict:
                eng = dbm.get_engine(url)
                try:
                    with eng.begin() as conn:
                        return tool.fn(conn, workspace_id, args)
                except ToolError as e:
                    return {"error": str(e)}
            return handler

        srv.add_tool(make(), name=name.split(".", 1)[1], description=("[WRITE, needs approval_id] " if t.write else "") + t.description)
    return srv


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("system", choices=SYSTEMS)
    ap.add_argument("--port", type=int)
    a = ap.parse_args()
    build_server(a.system).run("streamable-http", host="127.0.0.1", port=a.port or DEFAULT_PORTS[a.system])
