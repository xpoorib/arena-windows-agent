"""Entry point: ``python -m windows_agent ...`` (run this ON the Windows host)."""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from pathlib import Path

from .backends import DEFAULT_ALLOWED_APPS
from .config import AgentConfig
from .server import serve

LOOPBACK = {"127.0.0.1", "::1", "localhost"}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="arena-windows-agent",
        description="Windows Agent Gateway server (run on the Windows host/VM).",
    )
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8443)
    parser.add_argument("--cert", required=True, help="server certificate PEM")
    parser.add_argument("--key", required=True, help="server private key PEM")
    parser.add_argument("--client-ca", required=True, help="CA that signed client certs")
    parser.add_argument("--token-file", default=None, help="file containing the bearer token")
    parser.add_argument("--token-env", default="ARENA_AGENT_TOKEN",
                        help="env var holding the bearer token (if no --token-file)")
    parser.add_argument("--backend", default="auto", choices=["auto", "windows", "fake"],
                        help="auto = windows on Windows, fake elsewhere (simulation ONLY)")
    parser.add_argument("--scripts-dir", default="allowed_scripts",
                        help="directory of registered .ps1 scripts runnable via run_script")
    parser.add_argument("--audit-log", default=None, help="append audit JSONL to this file")
    parser.add_argument("--allowed-apps-json", default=None,
                        help='JSON object {"name": "C:\\\\path\\\\exe"} replacing defaults')
    parser.add_argument("--allow-arbitrary-powershell", action="store_true",
                        help="DANGEROUS: allow arbitrary PowerShell via run_powershell")
    parser.add_argument("--rate-limit", type=int, default=120,
                        help="requests per minute per client")
    parser.add_argument("-v", "--verbose", action="store_true")
    ns = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if ns.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    # Resolve the token without ever logging it.
    token = ""
    if ns.token_file:
        token = Path(ns.token_file).read_text(encoding="utf-8").strip()
    elif ns.token_env:
        token = os.environ.get(ns.token_env, "")
    if not token:
        parser.error("no token: pass --token-file or set the --token-env env var")

    allowed_apps = dict(DEFAULT_ALLOWED_APPS)
    if ns.allowed_apps_json:
        allowed_apps = {str(k).lower(): str(v) for k, v in json.loads(ns.allowed_apps_json).items()}

    if ns.host not in LOOPBACK:
        logging.warning(
            "Binding to %s (non-loopback). Restrict it with the Windows Firewall "
            "to the agent host IP only, on a private/host-only network.", ns.host,
        )
    if ns.allow_arbitrary_powershell:
        logging.warning("Arbitrary PowerShell ENABLED by operator choice.")

    config = AgentConfig.from_token(
        token,
        host=ns.host,
        port=ns.port,
        cert_file=ns.cert,
        key_file=ns.key,
        client_ca_file=ns.client_ca,
        backend_name=ns.backend,
        scripts_dir=ns.scripts_dir,
        allowed_apps=allowed_apps,
        allow_arbitrary_powershell=ns.allow_arbitrary_powershell,
        audit_log=ns.audit_log,
        rate_limit=ns.rate_limit,
    )
    try:
        serve(config)
    except SystemExit:
        raise
    except OSError as exc:
        logging.error("failed to start: %s", exc)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
