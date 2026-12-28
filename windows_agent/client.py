"""Linux-side client library + CLI for the Windows Agent Gateway.

Example:
    export ARENA_AGENT_TOKEN="$(cat token.txt)"
    python -m windows_agent.client --url https://192.168.56.10:8443 \
        --ca ca.crt --cert client.crt --key client.key info
"""

from __future__ import annotations

import argparse
import http.client
import json
import os
import ssl
import sys
from pathlib import Path
from typing import Any, Dict, Optional
from urllib.parse import urlparse


class AgentClientError(RuntimeError):
    def __init__(self, message: str, status: Optional[int] = None, body: str = "") -> None:
        super().__init__(message)
        self.status = status
        self.body = body


class WindowsAgentClient:
    def __init__(
        self,
        base_url: str,
        ca_file: Optional[str] = None,
        cert_file: Optional[str] = None,
        key_file: Optional[str] = None,
        token: Optional[str] = None,
        timeout: float = 30.0,
    ) -> None:
        parsed = urlparse(base_url)
        if parsed.scheme != "https" or not parsed.hostname:
            raise ValueError("base_url must look like https://host:port")
        self.host = parsed.hostname
        self.port = parsed.port or 8443
        self.timeout = timeout
        self.token = token or os.environ.get("ARENA_AGENT_TOKEN", "")

        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        if ca_file:
            context.load_verify_locations(cafile=ca_file)
        else:
            context.load_default_certs()
        if cert_file:
            context.load_cert_chain(certfile=cert_file, keyfile=key_file)
        self._context = context

    # -- transport --------------------------------------------------------
    def _request(
        self,
        method: str,
        path: str,
        payload: Optional[Dict[str, Any]] = None,
        expect_binary: bool = False,
    ) -> Any:
        body = json.dumps(payload).encode("utf-8") if payload is not None else None
        headers = {"Accept": "application/json"}
        if body is not None:
            headers["Content-Type"] = "application/json"
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        conn = http.client.HTTPSConnection(
            self.host, self.port, timeout=self.timeout, context=self._context
        )
        try:
            conn.request(method, path, body=body, headers=headers)
            resp = conn.getresponse()
            data = resp.read()
        except (OSError, ssl.SSLError) as exc:
            raise AgentClientError(f"connection/TLS error: {exc}") from exc
        finally:
            conn.close()
        if resp.status != 200:
            raise AgentClientError(
                f"agent returned HTTP {resp.status}", status=resp.status,
                body=data.decode("utf-8", errors="replace"),
            )
        return data if expect_binary else json.loads(data.decode("utf-8"))

    # -- API ---------------------------------------------------------------
    def health(self) -> Dict[str, Any]:
        return self._request("GET", "/healthz")

    def info(self) -> Dict[str, Any]:
        return self._request("GET", "/v1/info")

    def actions(self) -> Dict[str, Any]:
        return self._request("GET", "/v1/actions")

    def execute(self, action: str, args: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        return self._request("POST", "/v1/execute", {"action": action, "args": args or {}})

    def screenshot(self) -> bytes:
        return self._request("POST", "/v1/screenshot", {}, expect_binary=True)


def _build_client(ns: argparse.Namespace) -> WindowsAgentClient:
    return WindowsAgentClient(
        base_url=ns.url,
        ca_file=ns.ca,
        cert_file=ns.cert,
        key_file=ns.key,
        token=ns.token,
    )


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="arena-windows-agent-client")
    parser.add_argument("--url", default="https://127.0.0.1:8443")
    parser.add_argument("--ca", default="ca.crt", help="CA certificate file")
    parser.add_argument("--cert", default="client.crt", help="client certificate")
    parser.add_argument("--key", default="client.key", help="client private key")
    parser.add_argument("--token", default=None,
                        help="bearer token (prefer ARENA_AGENT_TOKEN env var)")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("health")
    sub.add_parser("info")
    sub.add_parser("actions")
    p_exec = sub.add_parser("exec")
    p_exec.add_argument("action")
    p_exec.add_argument("--json", default="{}", help='JSON args, e.g. \'{"limit": 5}\'')
    p_shot = sub.add_parser("screenshot")
    p_shot.add_argument("output", nargs="?", default="screenshot.png")

    ns = parser.parse_args(argv)
    client = _build_client(ns)
    try:
        if ns.command == "health":
            print(json.dumps(client.health(), ensure_ascii=False, indent=2))
        elif ns.command == "info":
            print(json.dumps(client.info(), ensure_ascii=False, indent=2))
        elif ns.command == "actions":
            print(json.dumps(client.actions(), ensure_ascii=False, indent=2))
        elif ns.command == "exec":
            result = client.execute(ns.action, json.loads(ns.json))
            print(json.dumps(result, ensure_ascii=False, indent=2))
        elif ns.command == "screenshot":
            png = client.screenshot()
            Path(ns.output).write_bytes(png)
            print(f"wrote {len(png)} bytes to {ns.output}")
    except AgentClientError as exc:
        print(f"error: {exc} status={exc.status} body={exc.body[:500]}", file=sys.stderr)
        return 1
    except (ValueError, json.JSONDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
