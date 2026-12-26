"""Load and validate business packs.

Contract: loading a pack file either returns a fully valid Pack or raises PackError.
No partial pack is ever returned (INVARIANTS.md, rule 8).
"""
from __future__ import annotations

import json
import re
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from pydantic import ValidationError

from daftar.config import CUSTOM_PACKS_DIR, PACKS_DIR
from daftar.packs.schema import Pack


class PackError(ValueError):
    pass


def parse_pack(text: str, source: str = "<string>") -> Pack:
    try:
        raw = yaml.safe_load(text)
    except yaml.YAMLError as e:
        raise PackError(f"{source}: not valid YAML: {e}") from e
    if not isinstance(raw, dict):
        raise PackError(f"{source}: a pack must be a mapping at the top level")
    try:
        return Pack.model_validate(raw)
    except ValidationError as e:
        raise PackError(f"{source}: {e}") from e


def load_pack_file(path: Path) -> Pack:
    return parse_pack(path.read_text(encoding="utf-8"), str(path))


@lru_cache(maxsize=32)
def _load_cached(path: str, mtime: float) -> Pack:
    return load_pack_file(Path(path))


def pack_files(packs_dir: Path | None = None) -> list[Path]:
    """The shipped packs, plus (unless a folder is named) the packs owners saved from the pack builder."""
    dirs = [packs_dir] if packs_dir else [PACKS_DIR, CUSTOM_PACKS_DIR]
    return sorted(p for d in dirs if d.exists() for p in d.glob("*.yaml") if not p.name.startswith("_"))


def available_packs(packs_dir: Path | None = None) -> dict[str, Pack]:
    out: dict[str, Pack] = {}
    for p in pack_files(packs_dir):
        pack = _load_cached(str(p), p.stat().st_mtime)
        if pack.meta.id in out:
            raise PackError(f"two packs share the id {pack.meta.id!r}")
        out[pack.meta.id] = pack
    return out


_TRYING: dict[str, Pack] = {}  # a drafted pack being tried on its sample papers (never listed, never saved)


@contextmanager
def trying_pack(pack: Pack):
    """Make a pack that is not saved yet readable by id for the length of a dry run."""
    _TRYING[pack.meta.id] = pack
    try:
        yield pack
    finally:
        _TRYING.pop(pack.meta.id, None)


def get_pack(pack_id: str, packs_dir: Path | None = None) -> Pack:
    if pack_id in _TRYING and packs_dir is None:
        return _TRYING[pack_id]
    packs = available_packs(packs_dir)
    if pack_id not in packs:
        raise PackError(f"unknown pack {pack_id!r}; available: {sorted(packs)}")
    return packs[pack_id]


_PLACEHOLDER = re.compile(r"\{([a-z0-9_]+)\}")


def resolve_setting(value: Any, settings: dict[str, Any]) -> Any:
    """Turn "{near_expiry_months}" into the workspace's answer (or the question default)."""
    if isinstance(value, str):
        m = _PLACEHOLDER.fullmatch(value)
        if m:
            if m.group(1) not in settings:
                raise PackError(f"setting {m.group(1)!r} has no value")
            return settings[m.group(1)]
    return value


def fill_template(text: str, settings: dict[str, Any]) -> str:
    def rep(m: re.Match) -> str:
        k = m.group(1)
        if k not in settings:
            raise PackError(f"setting {k!r} has no value")
        v = settings[k]
        if not isinstance(v, (int, float)):
            raise PackError(f"setting {k!r} must be a number to be used in SQL")
        return str(v)

    return _PLACEHOLDER.sub(rep, text)


def default_settings(pack: Pack) -> dict[str, Any]:
    return {q.id: q.default for q in pack.onboarding}


def validate_answers(pack: Pack, answers: dict[str, Any]) -> dict[str, Any]:
    """Merge onboarding answers over defaults, checking each answer's type."""
    out = default_settings(pack)
    qs = {q.id: q for q in pack.onboarding}
    for k, v in answers.items():
        if k not in qs:
            raise PackError(f"unknown onboarding question {k!r}")
        q = qs[k]
        if q.type == "int":
            if isinstance(v, bool) or not isinstance(v, int) or v < 0 or v > 1000:
                raise PackError(f"{k}: expected a whole number 0-1000")
        elif q.type == "bool":
            if not isinstance(v, bool):
                raise PackError(f"{k}: expected true or false")
        elif q.type == "choice":
            if v not in (q.options or []):
                raise PackError(f"{k}: expected one of {q.options}")
        elif q.type == "multi":
            if not isinstance(v, list) or any(x not in (q.options or []) for x in v):
                raise PackError(f"{k}: expected a list from {q.options}")
        elif q.type == "text":
            if not isinstance(v, str) or len(v) > 200:
                raise PackError(f"{k}: expected text up to 200 characters")
        out[k] = v
    return out


def export_schema(path: Path | None = None) -> Path:
    path = path or (PACKS_DIR / "pack.schema.json")
    path.write_text(json.dumps(Pack.model_json_schema(), indent=2, ensure_ascii=False), encoding="utf-8")
    return path


if __name__ == "__main__":
    print(export_schema())
