"""Test setup: a private data folder and database per test session, generated from the seeded generator."""
import os
import sys
import tempfile
from pathlib import Path

_TMP = Path(tempfile.mkdtemp(prefix="daftar_test_"))
os.environ["DAFTAR_DATA_DIR"] = str(_TMP)
os.environ["DATABASE_URL"] = f"sqlite:///{_TMP / 'api_test.db'}"
os.environ["DAFTAR_MODEL_BACKEND"] = "mock"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402

from daftar import db as dbm  # noqa: E402
from daftar import services as svc  # noqa: E402
from daftar.engine.reader.pipeline import read_document  # noqa: E402,F401  (registers stand-in tasks)
from daftar.engine.matcher import fix  # noqa: E402,F401
from daftar.gen.__main__ import generate  # noqa: E402

GEN = _TMP / "generated"


@pytest.fixture(scope="session")
def generated() -> Path:
    if not (GEN / "master.json").exists():
        generate(GEN, n_eval=40)
    return GEN


@pytest.fixture()
def engine():
    eng = create_engine("sqlite:///:memory:", future=True)
    dbm.init_db(eng)
    return eng


@pytest.fixture()
def ws(engine, generated):
    """A seeded pharma workspace; yields (engine, workspace dict)."""
    with engine.begin() as conn:
        w = svc.create_workspace(conn, "test", "pharma_distributor")
        svc.seed_demo(conn, w["id"], generated)
        w = svc.get_workspace(conn, w["id"])
    return engine, w
