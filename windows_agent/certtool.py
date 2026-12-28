"""Generate the CA + server + client certificates and a bearer token.

Uses the ``openssl`` binary (on Windows: the one shipping with Git for
Windows, or install OpenSSL). Output layout::

    ca.crt  ca.key            <- CA (keep ca.key offline/secret)
    server.crt server.key     <- goes to the Windows host
    client.crt client.key     <- goes to the Linux agent
    token.txt                 <- bearer token; same value on both sides

Run:  ``python -m windows_agent.certtool --out ./certs``
"""

from __future__ import annotations

import argparse
import re
import secrets
import shutil
import subprocess
import sys
from pathlib import Path

# SAN entries are written into an openssl extension file, so they are
# strictly validated (DNS name or IP literal only) to make config-file
# injection through this value impossible.
_SAN_RE = re.compile(r"^(DNS:[A-Za-z0-9_.-]+|IP:[0-9a-fA-F.:]+)$")
DEFAULT_SERVER_SANS = ["DNS:localhost", "IP:127.0.0.1"]


def validate_server_sans(extra: list[str] | None) -> list[str]:
    sans = list(DEFAULT_SERVER_SANS)
    for entry in extra or []:
        entry = entry.strip()
        if not entry:
            continue
        if not _SAN_RE.match(entry):
            raise ValueError(
                f"invalid server SAN {entry!r}: expected DNS:<name> or IP:<address>"
            )
        if entry not in sans:
            sans.append(entry)
    return sans


def _restrict_permissions(path: Path) -> None:
    try:
        path.chmod(0o600)
    except (OSError, NotImplementedError):
        pass  # e.g. Windows: rely on the user-profile ACLs instead


def _run(openssl: str, args: list[str]) -> None:
    proc = subprocess.run(
        [openssl, *args], capture_output=True, text=True, timeout=120
    )
    if proc.returncode != 0:
        raise RuntimeError(
            f"openssl {' '.join(args[:2])} failed: {(proc.stderr or proc.stdout).strip()[:500]}"
        )


def generate_certs(
    out_dir: str | Path,
    server_cn: str = "arena-windows-agent",
    client_cn: str = "arena-linux-agent",
    days: int = 825,
    overwrite: bool = False,
    openssl: str | None = None,
    server_sans: list[str] | None = None,
) -> dict[str, Path]:
    sans = validate_server_sans(server_sans)
    openssl = openssl or shutil.which("openssl") or ""
    if not openssl:
        raise RuntimeError(
            "openssl binary not found. On Windows install Git for Windows or "
            "OpenSSL and make sure openssl.exe is on PATH."
        )
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    expected = ["ca.crt", "ca.key", "server.crt", "server.key",
                "client.crt", "client.key", "token.txt"]
    existing = [name for name in expected if (out / name).exists()]
    if existing and not overwrite:
        raise FileExistsError(
            f"{existing} already exist in {out}; pass overwrite=True / --force to replace"
        )

    def p(name: str) -> str:
        return str(out / name)

    # CA
    _run(openssl, ["req", "-x509", "-newkey", "rsa:2048", "-nodes",
                   "-keyout", p("ca.key"), "-out", p("ca.crt"),
                   "-days", str(days), "-subj", f"/CN=Arena Agent CA"])
    # Server cert (SAN: loopback by default, plus any --server-san entries
    # such as the VM's host-only IP, e.g. IP:192.168.56.10)
    _run(openssl, ["req", "-newkey", "rsa:2048", "-nodes",
                   "-keyout", p("server.key"), "-out", p("server.csr"),
                   "-subj", f"/CN={server_cn}"])
    ext = out / "server_ext.cnf"
    ext.write_text(
        "[v3_req]\n"
        f"subjectAltName={','.join(sans)}\n"
        "extendedKeyUsage=serverAuth\n", encoding="utf-8",
    )
    _run(openssl, ["x509", "-req", "-in", p("server.csr"), "-CA", p("ca.crt"),
                   "-CAkey", p("ca.key"), "-CAcreateserial", "-out", p("server.crt"),
                   "-days", str(days), "-extensions", "v3_req", "-extfile", str(ext)])
    # Client cert
    _run(openssl, ["req", "-newkey", "rsa:2048", "-nodes",
                   "-keyout", p("client.key"), "-out", p("client.csr"),
                   "-subj", f"/CN={client_cn}"])
    _run(openssl, ["x509", "-req", "-in", p("client.csr"), "-CA", p("ca.crt"),
                   "-CAkey", p("ca.key"), "-CAcreateserial", "-out", p("client.crt"),
                   "-days", str(days)])
    # Bearer token (sent only inside TLS; server stores its SHA-256 hash)
    token = secrets.token_urlsafe(32)
    (out / "token.txt").write_text(token + "\n", encoding="utf-8")
    for secret_name in ("ca.key", "server.key", "client.key", "token.txt"):
        _restrict_permissions(out / secret_name)
    for csr in ("server.csr", "client.csr"):
        (out / csr).unlink(missing_ok=True)
    ext.unlink(missing_ok=True)
    return {name: out / name for name in expected}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="arena-certtool")
    parser.add_argument("--out", default="certs")
    parser.add_argument("--days", type=int, default=825)
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--openssl", default=None,
                        help="path to openssl binary (default: search PATH)")
    parser.add_argument("--server-san", action="append", default=[],
                        help="extra server SAN, e.g. IP:192.168.56.10 or "
                             "DNS:my-vm (repeatable, comma-separated allowed). "
                             "Needed when the client reaches the VM by IP/hostname.")
    ns = parser.parse_args(argv)
    extra_sans = [
        part for value in ns.server_san for part in value.split(",") if part.strip()
    ]
    try:
        files = generate_certs(
            ns.out, days=ns.days, overwrite=ns.force,
            openssl=ns.openssl, server_sans=extra_sans,
        )
    except (RuntimeError, FileExistsError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print("generated in", ns.out)
    for name, path in files.items():
        print(f"  {name}: {path}")
    print("\nCopy server.crt/server.key + ca.crt to the Windows host;")
    print("copy client.crt/client.key + ca.crt to the Linux agent.")
    print("Keep ca.key and token.txt secret; never commit them.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
