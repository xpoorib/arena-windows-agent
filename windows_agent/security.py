"""Security helpers: token verification, validation, rate limiting, audit.

Nothing in this module ever logs a token or certificate material.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import math
import re
import threading
import time
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Deque, Dict, Optional

logger = logging.getLogger("arena_windows_agent.audit")

ACTION_NAME_RE = re.compile(r"^[a-z][a-z0-9_-]{1,63}$")
MAX_ARGS_JSON_BYTES = 16 * 1024


def hash_token(token: str) -> str:
    """Return the SHA-256 hex digest of a bearer token."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def verify_token(provided: Optional[str], expected_hash: Optional[str]) -> bool:
    """Constant-time check of a provided token against a stored hash.

    ``expected_hash`` is the SHA-256 hex digest produced by :func:`hash_token`
    (the server should never need to store the raw token).
    """
    if not provided or not expected_hash:
        return False
    return hmac.compare_digest(hash_token(provided), expected_hash)


def validate_action_name(name: Any) -> str:
    if not isinstance(name, str) or not ACTION_NAME_RE.match(name):
        raise ValueError("invalid action name")
    return name


def validate_args(args: Any) -> Dict[str, Any]:
    """Validate that ``args`` is a small JSON object with safe value types."""
    if args is None:
        return {}
    if not isinstance(args, dict):
        raise ValueError("args must be a JSON object")
    encoded = json.dumps(args, ensure_ascii=False).encode("utf-8")
    if len(encoded) > MAX_ARGS_JSON_BYTES:
        raise ValueError("args too large")
    _check_value_types(args, depth=0)
    return args


def _check_value_types(value: Any, depth: int) -> None:
    if depth > 4:
        raise ValueError("args nested too deeply")
    if value is None or isinstance(value, (str, int, float, bool)):
        if isinstance(value, str) and len(value) > 10_000:
            raise ValueError("string argument too long")
        if isinstance(value, float) and not math.isfinite(value):
            raise ValueError("non-finite numeric argument")
        return
    if isinstance(value, list):
        if len(value) > 100:
            raise ValueError("list argument too long")
        for item in value:
            _check_value_types(item, depth + 1)
        return
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str) or len(key) > 100:
                raise ValueError("invalid argument key")
            _check_value_types(item, depth + 1)
        return
    raise ValueError(f"unsupported argument type: {type(value).__name__}")


def truncate_output(text: str, max_bytes: int) -> str:
    if len(text.encode("utf-8", errors="ignore")) <= max_bytes:
        return text
    return text.encode("utf-8", errors="ignore")[:max_bytes].decode(
        "utf-8", errors="ignore"
    ) + "\n...[truncated]"


class RateLimiter:
    """Simple thread-safe sliding-window limiter, keyed by client identity."""

    def __init__(self, limit: int = 120, window_seconds: float = 60.0) -> None:
        self.limit = limit
        self.window = window_seconds
        self._hits: Dict[str, Deque[float]] = {}
        self._lock = threading.Lock()

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        with self._lock:
            # Prune fully-expired buckets occasionally so a long-running
            # agent cannot grow this dict without bound.
            if len(self._hits) > 4096:
                self._hits = {
                    k: v for k, v in self._hits.items()
                    if v and now - v[-1] < self.window
                }
            bucket = self._hits.setdefault(key, deque())
            while bucket and now - bucket[0] >= self.window:
                bucket.popleft()
            if len(bucket) >= self.limit:
                return False
            bucket.append(now)
            return True


class AuditLogger:
    """Append-only JSON-lines audit log. Never receives secrets."""

    def __init__(self, path: Optional[str | Path] = None) -> None:
        self.path = Path(path) if path else None
        self._lock = threading.Lock()
        if self.path is not None:
            self.path.parent.mkdir(parents=True, exist_ok=True)

    def record(
        self, *, client: str, action: str, ok: bool, detail: str = ""
    ) -> None:
        entry = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "client": client or "unknown",
            "action": action,
            "ok": bool(ok),
            "detail": detail[:200],
        }
        logger.info("audit %s", json.dumps(entry, ensure_ascii=False))
        if self.path is None:
            return
        line = json.dumps(entry, ensure_ascii=False)
        with self._lock:
            with self.path.open("a", encoding="utf-8") as fh:
                fh.write(line + "\n")
