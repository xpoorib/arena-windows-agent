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
import secrets
import shutil
import subprocess
import sys
from pathlib import Path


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
) -> dict[str, Path]:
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
    # Server cert (SAN for loopback + a friendly name; edit for LAN use)
    _run(openssl, ["req", "-newkey", "rsa:2048", "-nodes",
                   "-keyout", p("server.key"), "-out", p("server.csr"),
                   "-subj", f"/CN={server_cn}"])
    ext = out / "server_ext.cnf"
    ext.write_text(
        "[v3_req]\n"
        "subjectAltName=DNS:localhost,IP:127.0.0.1\n"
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
    try:
        (out / "token.txt").chmod(0o600)
    except OSError:
        pass
    for csr in ("server.csr", "client.csr"):
        (out / csr).unlink(missing_ok=True)
    ext.unlink(missing_ok=True)
    return {name: out / name for name in expected}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="arena-certtool")
    parser.add_argument("--out", default="certs")
    parser.add_argument("--days", type=int, default=825)
    parser.add_argument("--force", action="store_true")
    ns = parser.parse_args(argv)
    try:
        files = generate_certs(ns.out, days=ns.days, overwrite=ns.force)
    except (RuntimeError, FileExistsError) as exc:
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
