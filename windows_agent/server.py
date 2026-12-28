"""mTLS HTTP server exposing the gateway API.

Endpoints (all require a client certificate *and* a bearer token):
  GET  /healthz                 -> {"ok": true, ...}
  GET  /v1/info                 -> backend.system_info()
  GET  /v1/actions              -> available actions
  POST /v1/execute              -> {"action": ..., "args": {...}}
  POST /v1/screenshot           -> image/png bytes
"""

from __future__ import annotations

import json
import logging
import ssl
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, Optional

from .backends import BackendError, BaseBackend, get_backend
from .config import AgentConfig
from .security import AuditLogger, RateLimiter, validate_action_name, validate_args, verify_token

logger = logging.getLogger("arena_windows_agent.server")
MAX_BODY_BYTES = 32 * 1024


def _client_identity(handler: BaseHTTPRequestHandler) -> str:
    try:
        cert = handler.connection.getpeercert() or {}
    except Exception:
        return "unknown"
    parts = []
    for rdn in cert.get("subject", []) or []:
        for key, value in rdn:
            parts.append(f"{key}={value}")
    return ",".join(parts) if parts else "unknown-cert"


class _Handler(BaseHTTPRequestHandler):
    server_version = "ArenaWindowsAgent/0.1"
    protocol_version = "HTTP/1.1"

    # -- plumbing -------------------------------------------------------
    @property
    def cfg(self) -> AgentConfig:
        return self.server.agent_config  # type: ignore[attr-defined]

    @property
    def backend(self) -> BaseBackend:
        return self.server.agent_backend  # type: ignore[attr-defined]

    @property
    def audit(self) -> AuditLogger:
        return self.server.agent_audit  # type: ignore[attr-defined]

    @property
    def limiter(self) -> RateLimiter:
        return self.server.agent_limiter  # type: ignore[attr-defined]

    def log_message(self, fmt: str, *args: Any) -> None:  # keep logs clean
        logger.debug("%s - %s", self.address_string(), fmt % args)

    def _send_json(self, status: int, payload: Dict[str, Any]) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_bytes(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _authorized(self, action: str) -> bool:
        identity = _client_identity(self)
        # Rate-limit BEFORE token verification: the client certificate is
        # already authenticated by the TLS handshake, so keying on it here
        # also throttles repeated bad-token guesses instead of only
        # throttling already-authenticated callers.
        if not self.limiter.allow(identity + "@" + self.client_address[0]):
            self.audit.record(client=identity, action=action, ok=False, detail="rate limited")
            self._send_json(429, {"ok": False, "error": "rate limited"})
            return False
        header = self.headers.get("Authorization", "")
        provided = header[len("Bearer "):] if header.lower().startswith("bearer ") else None
        if not verify_token(provided, self.cfg.token_hash):
            self.audit.record(client=identity, action=action, ok=False, detail="bad token")
            self._send_json(401, {"ok": False, "error": "unauthorized"})
            return False
        return True

    def _content_length(self) -> int:
        length = int(self.headers.get("Content-Length") or 0)
        if length < 0 or length > MAX_BODY_BYTES:
            raise ValueError("request body too large")
        return length

    def _read_json_body(self) -> Dict[str, Any]:
        length = self._content_length()
        raw = self.rfile.read(length) if length else b"{}"
        data = json.loads(raw.decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError("request body must be a JSON object")
        return data

    def _discard_body(self) -> None:
        """Consume (and ignore) a request body, e.g. POST /v1/screenshot.

        HTTP/1.1 keep-alive would otherwise mis-parse the unread `{}` body
        as the start of the next request on a reused connection.
        """
        length = self._content_length()
        remaining = length
        while remaining > 0:
            chunk = self.rfile.read(min(remaining, 8192))
            if not chunk:
                break
            remaining -= len(chunk)

    # -- routes ------------------------------------------------------------
    def do_GET(self) -> None:
        if self.path == "/healthz":
            if not self._authorized("healthz"):
                return
            self.audit.record(client=_client_identity(self), action="healthz", ok=True)
            self._send_json(200, {
                "ok": True,
                "backend": self.backend.name,
                "simulated": self.backend.is_fake,
                "version": "0.1.0",
            })
        elif self.path == "/v1/info":
            self._execute_and_reply("system_info", {})
        elif self.path == "/v1/actions":
            if not self._authorized("list_actions"):
                return
            self.audit.record(client=_client_identity(self), action="list_actions", ok=True)
            self._send_json(200, {
                "ok": True,
                "simulated": self.backend.is_fake,
                "actions": self.backend.available_actions(),
            })
        else:
            self._send_json(404, {"ok": False, "error": "not found"})

    def do_POST(self) -> None:
        if self.path == "/v1/execute":
            try:
                payload = self._read_json_body()
                action = validate_action_name(payload.get("action"))
                args = validate_args(payload.get("args", {}))
            except (ValueError, json.JSONDecodeError) as exc:
                self._send_json(400, {"ok": False, "error": str(exc)})
                return
            self._execute_and_reply(action, args)
        elif self.path == "/v1/screenshot":
            try:
                self._discard_body()
            except ValueError as exc:
                self._send_json(400, {"ok": False, "error": str(exc)})
                return
            if not self._authorized("screenshot"):
                return
            identity = _client_identity(self)
            try:
                png = self.backend.screenshot()
            except PermissionError as exc:
                self.audit.record(client=identity, action="screenshot", ok=False, detail=str(exc))
                self._send_json(403, {"ok": False, "error": str(exc)})
                return
            except Exception as exc:
                self.audit.record(client=identity, action="screenshot", ok=False, detail=str(exc))
                self._send_json(502, {"ok": False, "error": "backend error"})
                return
            self.audit.record(client=identity, action="screenshot", ok=True)
            self._send_bytes(200, png, "image/png")
        else:
            self._send_json(404, {"ok": False, "error": "not found"})

    def _execute_and_reply(self, action: str, args: Dict[str, Any]) -> None:
        if not self._authorized(action):
            return
        identity = _client_identity(self)
        try:
            result = self.backend.execute(action, args)
        except PermissionError as exc:
            self.audit.record(client=identity, action=action, ok=False, detail=str(exc))
            self._send_json(403, {"ok": False, "error": str(exc), "simulated": self.backend.is_fake})
            return
        except ValueError as exc:
            self.audit.record(client=identity, action=action, ok=False, detail=str(exc))
            self._send_json(400, {"ok": False, "error": str(exc), "simulated": self.backend.is_fake})
            return
        except BackendError as exc:
            logger.warning("backend error on %s: %s", action, exc)
            self.audit.record(client=identity, action=action, ok=False, detail="backend error")
            self._send_json(502, {
                "ok": False, "error": "backend error", "detail": str(exc),
                "simulated": self.backend.is_fake,
            })
            return
        except Exception:  # never leak stack traces to the client
            logger.exception("unexpected error on %s", action)
            self.audit.record(client=identity, action=action, ok=False, detail="internal error")
            self._send_json(500, {"ok": False, "error": "internal error"})
            return
        self.audit.record(client=identity, action=action, ok=True)
        self._send_json(200, {
            "ok": True,
            "action": action,
            "backend": self.backend.name,
            "simulated": self.backend.is_fake,
            "result": result,
        })


def build_server(config: AgentConfig, backend: Optional[BaseBackend] = None) -> ThreadingHTTPServer:
    backend = backend or get_backend(
        config.backend_name,
        scripts_dir=config.scripts_dir,
        allowed_apps=config.allowed_apps,
        allow_arbitrary_powershell=config.allow_arbitrary_powershell,
    )
    server = ThreadingHTTPServer((config.host, config.port), _Handler)
    server.agent_config = config  # type: ignore[attr-defined]
    server.agent_backend = backend  # type: ignore[attr-defined]
    server.agent_audit = AuditLogger(config.audit_log)  # type: ignore[attr-defined]
    server.agent_limiter = RateLimiter(limit=config.rate_limit)  # type: ignore[attr-defined]
    server.daemon_threads = True
    return server


def wrap_tls(server: ThreadingHTTPServer, config: AgentConfig) -> ThreadingHTTPServer:
    for label, path in (("server certificate", config.cert_file),
                        ("server key", config.key_file),
                        ("client CA", config.client_ca_file)):
        if not path or not Path(path).is_file():
            raise SystemExit(
                f"missing {label}: {path!r}. Generate certificates first "
                "(see docs/WINDOWS11_VM_SETUP.md / `python -m windows_agent.certtool`)."
            )
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(certfile=config.cert_file, keyfile=config.key_file)
    context.load_verify_locations(cafile=config.client_ca_file)
    context.verify_mode = ssl.CERT_REQUIRED
    server.socket = context.wrap_socket(server.socket, server_side=True)
    return server


def serve(config: AgentConfig) -> None:
    server = wrap_tls(build_server(config), config)
    backend: BaseBackend = server.agent_backend  # type: ignore[attr-defined]
    if backend.is_fake:
        logger.warning(
            "SIMULATED (fake) backend active -- this is NOT controlling a real "
            "Windows machine. Use --backend windows on a real Windows host."
        )
    if config.allow_arbitrary_powershell:
        logger.warning("Arbitrary PowerShell execution is ENABLED (operator opted in).")
    logger.info(
        "Arena Windows Agent listening on https://%s:%d (backend=%s, simulated=%s)",
        config.host, server.server_address[1], backend.name, backend.is_fake,
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        logger.info("shutting down")
    finally:
        server.shutdown()
        server.server_close()
