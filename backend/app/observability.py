"""Structured JSON logging, operational metrics, and AI cost-control quota tracking."""

from __future__ import annotations

import json
import logging
import threading
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any

from app.security import redact_sensitive


class StructuredJsonFormatter(logging.Formatter):
    """Cloud Logging compatible structured JSON formatter with PII/secret redaction."""

    _STANDARD_ATTRS = frozenset(
        {
            "name",
            "msg",
            "args",
            "levelname",
            "levelno",
            "pathname",
            "filename",
            "module",
            "exc_info",
            "exc_text",
            "stack_info",
            "lineno",
            "funcName",
            "created",
            "msecs",
            "relativeCreated",
            "thread",
            "threadName",
            "processName",
            "process",
            "message",
            "asctime",
            "taskName",
        }
    )

    def format(self, record: logging.LogRecord) -> str:
        ts = datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat().replace("+00:00", "Z")
        payload: dict[str, Any] = {
            "timestamp": ts,
            "severity": record.levelname,
            "logger": record.name,
            "message": redact_sensitive(record.getMessage()),
        }
        for key, val in record.__dict__.items():
            if key not in self._STANDARD_ATTRS and not key.startswith("_"):
                payload[key] = redact_sensitive(val) if isinstance(val, str) else val
        if record.exc_info:
            payload["exception"] = redact_sensitive(self.formatException(record.exc_info))
        return json.dumps(payload, default=str)


def configure_logging(log_format: str = "json", level: str = "INFO") -> None:
    """Configure application logging cleanly without duplicating handlers."""
    root = logging.getLogger("reclaimai")
    root.setLevel(getattr(logging, level.upper(), logging.INFO))
    root.handlers.clear()
    handler = logging.StreamHandler()
    if log_format == "json":
        handler.setFormatter(StructuredJsonFormatter())
    else:
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root.addHandler(handler)
    root.propagate = False


class OperationalMetrics:
    """Thread-safe in-process operational counters and daily AI cost-control quotas."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.reset()

    def reset(self) -> None:
        with self._lock:
            self.requests_total = 0
            self.errors_4xx = 0
            self.errors_5xx = 0
            self.latency_sum_ms = 0.0
            self.ai_cache_hits = 0
            self.ai_failures = 0
            self.fraud_flagged_total = 0
            self.retention_sweeps_total = 0
            self._daily_date = ""
            self._daily_global_ai = 0
            self._daily_user_ai: dict[str, int] = defaultdict(int)

    def _roll_day_locked(self) -> None:
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        if self._daily_date != today:
            self._daily_date = today
            self._daily_global_ai = 0
            self._daily_user_ai.clear()

    def record_request(self, status_code: int, duration_ms: float) -> None:
        with self._lock:
            self.requests_total += 1
            self.latency_sum_ms += duration_ms
            if 400 <= status_code < 500:
                self.errors_4xx += 1
            elif status_code >= 500:
                self.errors_5xx += 1

    def record_ai_cache_hit(self) -> None:
        with self._lock:
            self.ai_cache_hits += 1

    def record_ai_failure(self) -> None:
        with self._lock:
            self.ai_failures += 1

    def record_fraud_flag(self) -> None:
        with self._lock:
            self.fraud_flagged_total += 1

    def record_retention_sweep(self) -> None:
        with self._lock:
            self.retention_sweeps_total += 1

    def consume_ai_quota(
        self,
        user_id: str,
        per_user_limit: int,
        global_limit: int,
        repo: Any = None,
    ) -> tuple[bool, str]:
        """Enforce daily per-user and global AI budget before live Gemini calls."""
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        if repo is not None and hasattr(repo, "consume_ai_quota"):
            allowed, msg = repo.consume_ai_quota(today, user_id, per_user_limit, global_limit)
            with self._lock:
                self._roll_day_locked()
                if allowed:
                    self._daily_global_ai += 1
                    self._daily_user_ai[user_id] += 1
            return allowed, msg
        with self._lock:
            self._roll_day_locked()
            if self._daily_global_ai >= global_limit:
                return False, "Global daily AI processing budget reached. Enter item details manually."
            if self._daily_user_ai[user_id] >= per_user_limit:
                return False, "Daily per-user AI analysis quota reached. Enter item details manually."
            self._daily_global_ai += 1
            self._daily_user_ai[user_id] += 1
            return True, ""

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            self._roll_day_locked()
            avg = round(self.latency_sum_ms / self.requests_total, 2) if self.requests_total else 0.0
            return {
                "requestsTotal": self.requests_total,
                "errors4xx": self.errors_4xx,
                "errors5xx": self.errors_5xx,
                "avgLatencyMs": avg,
                "aiCallsToday": self._daily_global_ai,
                "aiCacheHits": self.ai_cache_hits,
                "aiFailures": self.ai_failures,
                "fraudFlaggedTotal": self.fraud_flagged_total,
                "retentionSweepsTotal": self.retention_sweeps_total,
            }
