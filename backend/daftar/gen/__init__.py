"""Synthetic data generators, one module per business pack. Each module exposes FAULT_CHECKS: fault -> checks that catch it."""
from __future__ import annotations

import importlib

GENERATORS = {"pharma_distributor": "daftar.gen.synth", "freight_forwarder": "daftar.gen.freight"}


def fault_checks(pack_id: str) -> dict | None:
    mod = GENERATORS.get(pack_id)
    return importlib.import_module(mod).FAULT_CHECKS if mod else None
