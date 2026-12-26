"""Paths and settings. Everything is overridable by environment variables."""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(os.environ.get("DAFTAR_ROOT", Path(__file__).resolve().parents[2]))
PACKS_DIR = Path(os.environ.get("DAFTAR_PACKS_DIR", ROOT / "packs"))
DATA_DIR = Path(os.environ.get("DAFTAR_DATA_DIR", ROOT / "data"))
CUSTOM_PACKS_DIR = DATA_DIR / "packs"  # packs a business drafted from its own papers and an owner saved (never in git)
EVALS_DIR = ROOT / "evals"
# SQLite by default so the app runs free with no server. Set DATABASE_URL for Postgres later.
DATABASE_URL = os.environ.get("DATABASE_URL", f"sqlite:///{DATA_DIR / 'daftar.db'}")
# Which model backend to use. "mock" = free, deterministic stand-in (no API key, no cost).
MODEL_BACKEND = os.environ.get("DAFTAR_MODEL_BACKEND", "mock")

# Public demo mode (off unless DAFTAR_DEMO_MODE=1): workspaces are deleted after DEMO_RESET_MINUTES, requests are
# rate-limited per visitor, and anything that writes files on the server (saving a drafted pack) is turned off.
DEMO_MODE = os.environ.get("DAFTAR_DEMO_MODE", "0") == "1"
DEMO_RESET_MINUTES = int(os.environ.get("DAFTAR_DEMO_RESET_MINUTES", "60"))
DEMO_MAX_WORKSPACES = int(os.environ.get("DAFTAR_DEMO_MAX_WORKSPACES", "100"))
DEMO_MAX_DOCUMENTS = int(os.environ.get("DAFTAR_DEMO_MAX_DOCUMENTS", "120"))  # per workspace
DEMO_REQUESTS_PER_5_MIN = int(os.environ.get("DAFTAR_DEMO_REQUESTS_PER_5_MIN", "600"))
DEMO_WRITES_PER_5_MIN = int(os.environ.get("DAFTAR_DEMO_WRITES_PER_5_MIN", "150"))
DEMO_HEAVY_PER_5_MIN = int(os.environ.get("DAFTAR_DEMO_HEAVY_PER_5_MIN", "15"))  # rule search, pack drafts, processing
# Where the web app is served from, for the browser's cross-origin check (comma-separated).
# How many proxies in front of the API add themselves to X-Forwarded-For. 0: use the connection's own address.
# The visitor is the address that many places from the right, so a visitor can't dodge the limits by sending the header.
TRUST_PROXY_HOPS = int(os.environ.get("DAFTAR_TRUST_PROXY_HOPS", "0"))
WEB_ORIGINS = [o.strip() for o in os.environ.get("DAFTAR_WEB_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000").split(",") if o.strip()]
