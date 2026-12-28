# arena-windows-agent

A small, secure **Windows Agent Gateway**: it lets a trusted Linux agent
control a **real Windows machine or Windows 11 VM** over an encrypted,
authenticated connection — without exposing a shell to the network.

> **Status (honest):** the gateway is implemented and tested end-to-end
> with a *simulated* backend on Linux, and its real Windows backend is
> smoke-tested on GitHub's Windows runners. It has **not yet** been run
> against a real Windows 11 VM — the development sandbox cannot
> virtualise (details in [`docs/ENVIRONMENT_REPORT.md`](docs/ENVIRONMENT_REPORT.md)).
> The acceptance path to a real Windows 11 VM is
> [`docs/WINDOWS11_VM_SETUP.md`](docs/WINDOWS11_VM_SETUP.md), and
> [`docs/TESTING.md`](docs/TESTING.md) separates real vs. simulated tests.

## How it works

```
Linux agent ──HTTPS + mTLS + token──▶ Windows host (VM or PC)
                                       python -m windows_agent
                                       allowlisted actions only
```

* **Transport:** TLS ≥1.2, mutual certificates from a private CA — a
  client without a valid certificate cannot connect at all.
* **Second factor:** bearer token (server stores only its SHA-256 hash).
* **Actions (allowlisted, not a shell):** `system_info`,
  `list_processes`, `screenshot`, `clipboard_get/set`, `open_app`
  (allowlisted exes), `run_script` (registered `.ps1` files only).
  Arbitrary PowerShell (`run_powershell`) is **disabled by default**.
* **Audit:** every request is logged (client cert CN, action, result) —
  never any secret.
* **Zero dependencies:** Python ≥3.10 standard library only, on both sides.

See [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) and
[`docs/SECURITY.md`](docs/SECURITY.md).

## Quick start — protocol test on Linux (simulated, not Windows)

```bash
python3 -m windows_agent.certtool --out ./certs

ARENA_AGENT_TOKEN="$(cat certs/token.txt)" python3 -m windows_agent \
  --cert certs/server.crt --key certs/server.key --client-ca certs/ca.crt \
  --backend fake &        # ⚠️ fake = simulation ONLY, responses say so

export ARENA_AGENT_TOKEN="$(cat certs/token.txt)"
python3 -m windows_agent.client --url https://127.0.0.1:8443 \
  --ca certs/ca.crt --cert certs/client.crt --key certs/client.key health
```

## Quick start — real Windows 11 VM

1. Create the VM on a host that can virtualise (TPM 2.0/Secure Boot,
   ≥8 GB RAM, ≥80 GB disk) — step-by-step in
   [`docs/WINDOWS11_VM_SETUP.md`](docs/WINDOWS11_VM_SETUP.md).
2. Generate certificates on the Linux host, copy the server files + token
   into the VM.
3. In the VM: `scripts\setup-windows.ps1` (verifies Python, optionally
   creates a firewall rule restricted to the agent IP and an at-logon
   scheduled task — interactive session is required for screenshot/
   clipboard).
4. From Linux, use the client CLI/library against the VM address.

Can your current machine run a Windows 11 VM at all? Check instead of
guessing:

```bash
python3 scripts/check_vm_environment.py
```

## Repository layout

```
windows_agent/            gateway package (server, client, backends, security)
  server.py               mTLS HTTP server
  client.py               Linux-side client library + CLI
  backends.py             WindowsBackend (real) / FakeBackend (test-only)
  certtool.py             CA + cert + token generation (openssl)
  vmcheck.py              "can this host run a Win11 VM?" checker
scripts/
  setup-windows.ps1       Windows host setup (firewall/task helpers)
  run-agent.ps1           start the agent with the real backend
  generate_certs.py       cert generation wrapper
  check_vm_environment.py VM-capability report CLI
allowed_scripts/          .ps1 files runnable via the run_script action
tests/                    unit + mTLS protocol + real-Windows suites
docs/                     architecture, security, VM setup, testing, environment report
.github/workflows/ci.yml  Linux (simulated) + Windows (real backend) CI
```

## Safety rules baked in

* Never commit `certs/`, `*.key`, `*.crt`, or `token.txt` (git-ignored).
* Never bind the agent to a public network; host-only/private segment +
  firewall rule restricted to the agent IP.
* Keep `ca.key` offline; rotate certificates to revoke.
* This project is independent of `pooria-language`; nothing here belongs
  in that repository.

## Tests

```bash
python -m unittest discover -s tests -v
```

Real-Windows tests self-skip on Linux (never faked). See
[`docs/TESTING.md`](docs/TESTING.md) for exactly what each suite proves.
