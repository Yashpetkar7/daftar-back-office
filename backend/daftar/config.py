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
