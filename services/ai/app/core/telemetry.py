"""Structured JSON logger (auto-redacted), in-memory per-agent metrics, and opt-in LangSmith wrapper."""

from __future__ import annotations

import json
import logging
import threading
import time
from collections import defaultdict
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Iterator

from app.core.config import Settings, get_settings
from app.core.redaction import redact_value


class RedactingJsonFormatter(logging.Formatter):
    """Format log records as single-line JSON after recursive PII/secret redaction."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        extra = getattr(record, "extra_fields", None)
        if isinstance(extra, dict):
            payload["fields"] = extra
        if record.exc_info and record.exc_info[0] is not None:
            payload["error_type"] = record.exc_info[0].__name__
        return json.dumps(redact_value(payload), ensure_ascii=False, default=str)


def get_logger(name: str = "trustpay.ai") -> logging.Logger:
    """Return a logger configured with RedactingJsonFormatter."""
    logger = logging.getLogger(name)
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(RedactingJsonFormatter())
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
        logger.propagate = False
    return logger


def log_event(
    logger: logging.Logger,
    level: int,
    message: str,
    **fields: Any,
) -> None:
    """Emit a structured JSON log line with automatic redaction."""
    logger.log(level, message, extra={"extra_fields": redact_value(fields)})


@dataclass
class AgentMetricsBucket:
    calls: int = 0
    errors: int = 0
    total_latency_ms: float = 0.0
    max_latency_ms: float = 0.0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    last_updated: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def to_dict(self) -> dict[str, Any]:
        avg_ms = (self.total_latency_ms / self.calls) if self.calls else 0.0
        return {
            "calls": self.calls,
            "errors": self.errors,
            "avg_latency_ms": round(avg_ms, 2),
            "max_latency_ms": round(self.max_latency_ms, 2),
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "total_tokens": self.total_tokens,
            "last_updated": self.last_updated,
        }


class TelemetryCollector:
    """Thread-safe in-memory per-agent latency, token, and error metrics collector."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._buckets: dict[str, AgentMetricsBucket] = defaultdict(AgentMetricsBucket)

    def record(
        self,
        agent_name: str,
        *,
        latency_ms: float,
        prompt_tokens: int = 0,
        completion_tokens: int = 0,
        error: bool = False,
    ) -> None:
        with self._lock:
            b = self._buckets[agent_name]
            b.calls += 1
            if error:
                b.errors += 1
            b.total_latency_ms += max(0.0, latency_ms)
            b.max_latency_ms = max(b.max_latency_ms, max(0.0, latency_ms))
            b.prompt_tokens += max(0, prompt_tokens)
            b.completion_tokens += max(0, completion_tokens)
            b.total_tokens += max(0, prompt_tokens) + max(0, completion_tokens)
            b.last_updated = datetime.now(timezone.utc).isoformat()

    def snapshot(self) -> dict[str, dict[str, Any]]:
        with self._lock:
            return {name: bucket.to_dict() for name, bucket in self._buckets.items()}

    def reset(self) -> None:
        with self._lock:
            self._buckets.clear()

    @contextmanager
    def measure(
        self,
        agent_name: str,
        *,
        logger: logging.Logger | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> Iterator[dict[str, int]]:
        """Measure latency & record call outcome; caller can set usage['prompt_tokens'/'completion_tokens']."""
        usage: dict[str, int] = {"prompt_tokens": 0, "completion_tokens": 0}
        start = time.perf_counter()
        had_error = False
        try:
            yield usage
        except Exception:
            had_error = True
            raise
        finally:
            elapsed_ms = (time.perf_counter() - start) * 1000.0
            self.record(
                agent_name,
                latency_ms=elapsed_ms,
                prompt_tokens=usage.get("prompt_tokens", 0),
                completion_tokens=usage.get("completion_tokens", 0),
                error=had_error,
            )
            if logger is not None:
                log_event(
                    logger,
                    logging.ERROR if had_error else logging.INFO,
                    f"agent_call:{agent_name}",
                    latency_ms=round(elapsed_ms, 2),
                    error=had_error,
                    usage=usage,
                    metadata=metadata or {},
                )


_COLLECTOR = TelemetryCollector()


def get_telemetry_collector() -> TelemetryCollector:
    return _COLLECTOR


@contextmanager
def langsmith_trace_context(
    run_name: str,
    *,
    inputs: dict[str, Any] | None = None,
    metadata: dict[str, Any] | None = None,
    settings: Settings | None = None,
) -> Iterator[dict[str, Any]]:
    """Opt-in redacted LangSmith trace wrapper.

    Disabled unless LANGSMITH_TRACING=true and LANGSMITH_API_KEY is configured.
    All inputs, outputs, and metadata are recursively redacted before export (T23).
    """
    cfg = settings or get_settings()
    safe_inputs = redact_value(inputs or {})
    safe_meta = redact_value(metadata or {})
    trace_bag: dict[str, Any] = {
        "enabled": False,
        "run_name": run_name,
        "inputs": safe_inputs,
        "outputs": {},
        "metadata": safe_meta,
    }

    if not cfg.LANGSMITH_TRACING or not cfg.LANGSMITH_API_KEY.strip():
        yield trace_bag
        return

    try:
        from langsmith import Client  # type: ignore
        from langsmith.run_helpers import trace as ls_trace  # type: ignore
    except Exception:
        yield trace_bag
        return

    client = Client(api_key=cfg.LANGSMITH_API_KEY)
    trace_bag["enabled"] = True
    with ls_trace(
        name=run_name,
        run_type="chain",
        inputs=safe_inputs,
        metadata=safe_meta,
        project_name=cfg.LANGSMITH_PROJECT,
        client=client,
    ) as run_tree:
        try:
            yield trace_bag
        finally:
            if run_tree is not None:
                run_tree.end(outputs=redact_value(trace_bag.get("outputs", {})))
