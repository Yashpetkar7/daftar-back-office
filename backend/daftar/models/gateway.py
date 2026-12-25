"""One door for every model call: pick a tier (router), call the backend, check the output, log it.

Backends
  mock    free, deterministic stand-in. Each task has a rule-based handler registered with
          @mock_task. No API key, no network, no cost. This is what runs today.
  hosted  a real hosted model (added at the end of the build). It implements the same tasks
          with prompts + JSON schemas, so the engine code does not change.

Never local models (no Ollama): the hosted backend refuses local endpoints.
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Literal

from pydantic import BaseModel, ValidationError

Tier = Literal["fast", "strong"]

# List prices per million tokens (input, output) used to ESTIMATE what a hosted run would cost.
# The mock backend itself costs nothing. Update when the hosted model is chosen.
PRICE_TABLE: dict[str, tuple[float, float]] = {
    "fast": (0.10, 0.50),   # e.g. a small hosted model
    "strong": (2.00, 10.00),  # e.g. a larger hosted model
}

_MOCK_TASKS: dict[str, Callable[[dict, Tier], dict]] = {}
_SCHEMAS: dict[str, type[BaseModel]] = {}


def mock_task(name: str, schema: type[BaseModel] | None = None):
    """Register the free stand-in for a task. The handler gets (inputs, tier) and returns a dict."""
    def deco(fn):
        _MOCK_TASKS[name] = fn
        if schema is not None:
            _SCHEMAS[name] = schema
        return fn
    return deco


def register_schema(name: str, schema: type[BaseModel]) -> None:
    _SCHEMAS[name] = schema


@dataclass
class CallRecord:
    task: str
    tier: Tier
    model: str
    tokens_in: int
    tokens_out: int
    latency_ms: float
    est_cost_usd: float
    outcome: str  # ok | schema_retry | escalated | failed
    workspace_id: str | None = None


@dataclass
class ModelResult:
    output: dict
    tier: Tier
    calls: list[CallRecord] = field(default_factory=list)


class ModelError(RuntimeError):
    pass


def estimate_tokens(obj: Any) -> int:
    s = obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False, default=str)
    return max(1, len(s) // 4)


class Backend:
    name = "base"

    def run(self, task: str, inputs: dict, tier: Tier) -> dict:  # pragma: no cover - interface
        raise NotImplementedError


class MockBackend(Backend):
    name = "mock"

    def run(self, task: str, inputs: dict, tier: Tier) -> dict:
        if task not in _MOCK_TASKS:
            raise ModelError(f"no stand-in registered for task {task!r}")
        return _MOCK_TASKS[task](inputs, tier)


class HostedBackend(Backend):
    """Placeholder for the hosted model API, plugged in at the end of the build.

    It will send prompts from backend/daftar/prompts/<task>.md with the task's JSON schema and
    parse the reply. Kept as a stub so nothing calls a paid API by accident.
    """
    name = "hosted"

    def __init__(self, base_url: str | None = None, api_key_env: str = "DAFTAR_MODEL_API_KEY"):
        if base_url and any(h in base_url for h in ("localhost", "127.0.0.1", "11434", "ollama")):
            raise ModelError("local model endpoints are not allowed in this project (hosted models only)")
        self.base_url, self.api_key_env = base_url, api_key_env

    def run(self, task: str, inputs: dict, tier: Tier) -> dict:
        raise ModelError("hosted backend not connected yet: set DAFTAR_MODEL_BACKEND=mock, or add the API at the end of the build")


def get_backend(name: str) -> Backend:
    if name == "mock":
        return MockBackend()
    if name == "hosted":
        return HostedBackend()
    raise ModelError(f"unknown model backend {name!r}")


class Router:
    """Rules first: fast tier by default; strong tier for agent reasoning or when the fast answer fails checks."""

    STRONG_TASKS = {"propose_fix"}

    def pick(self, task: str, signals: dict | None = None) -> Tier:
        s = signals or {}
        if task in self.STRONG_TASKS:
            return "strong"
        if s.get("previous_failure") or s.get("low_confidence"):
            return "strong"
        if s.get("pages", 1) > 3:
            return "strong"
        return "fast"


class ModelGateway:
    def __init__(self, backend: Backend | None = None, router: Router | None = None,
                 sink: Callable[[CallRecord], None] | None = None):
        from daftar.config import MODEL_BACKEND

        self.backend = backend or get_backend(MODEL_BACKEND)
        self.router = router or Router()
        self.sink = sink
        self.log: list[CallRecord] = []

    def _record(self, rec: CallRecord) -> None:
        self.log.append(rec)
        if self.sink:
            self.sink(rec)

    def call(self, task: str, inputs: dict, signals: dict | None = None, tier: Tier | None = None,
             workspace_id: str | None = None) -> ModelResult:
        tier = tier or self.router.pick(task, signals)
        calls: list[CallRecord] = []
        attempts: list[Tier] = [tier, tier] + (["strong"] if tier == "fast" else [])
        last_err: Exception | None = None
        for i, t in enumerate(attempts):
            t0 = time.perf_counter()
            try:
                out = self.backend.run(task, inputs, t)
                schema = _SCHEMAS.get(task)
                if schema is not None:
                    out = schema.model_validate(out).model_dump(mode="json")
                outcome = "ok" if i == 0 else ("schema_retry" if t == tier else "escalated")
                err = None
            except (ValidationError, ModelError, ValueError, KeyError) as e:
                out, outcome, err = None, "failed", e
            ms = (time.perf_counter() - t0) * 1000
            tin, tout = estimate_tokens(inputs), estimate_tokens(out or {})
            pin, pout = PRICE_TABLE[t]
            rec = CallRecord(task, t, f"{self.backend.name}:{t}", tin, tout, round(ms, 2),
                             round(tin / 1e6 * pin + tout / 1e6 * pout, 6), outcome, workspace_id)
            calls.append(rec)
            self._record(rec)
            if out is not None:
                return ModelResult(out, t, calls)
            last_err = err
        raise ModelError(f"task {task} failed after retries and escalation: {last_err}")
