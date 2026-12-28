# Running on a real Windows 11 VM (the supported target)

This is the path to a **real, controllable Windows 11 VM**. It must be done
on a physical host that can actually virtualise — the Arena sandbox used to
develop this repo cannot (see `docs/ENVIRONMENT_REPORT.md`).

## 0. Host requirements

* CPU with hardware virtualisation (Intel VT-x / AMD-V) enabled in BIOS.
* ≥16 GB RAM recommended (host OS + 4–8 GB guest), ≥100 GB free disk.
* A hypervisor: **Hyper-V** (Pro/Enterprise host), **VirtualBox**,
  **VMware Workstation**, or **QEMU/KVM** on Linux.
* `python scripts/check_vm_environment.py` on the host should report
  `can_run_windows11_vm_here: true` (on Windows, check virtualisation in
  Task Manager → Performance → CPU, and that Hyper-V/VirtualBox is present).

## 1. Get a Windows 11 x64 ISO — and verify it

* Preferred: Microsoft's official Windows 11 download / evaluation media.
* The user-suggested source <https://p30download.ir> was checked on
  2026-12-28: it lists Windows 11 **26H2 Build 26300.10251 x64/arm64**,
  8630 MB. If you use it, take the **MSDN Untouched x64** variant **only**
  (never the unofficial “Unlocked” image with activation tools), and verify
  the SHA-256 against Microsoft's published hash before use:
  `Get-FileHash .\Win11*.iso -Algorithm SHA256` on Windows.
* Never commit the ISO to this repository.

## 2. Create the VM

Suggested settings (adjust to your hypervisor):

| Setting | Value |
|---|---|
| Generation/firmware | UEFI (Gen 2 where available) |
| Secure Boot | Enabled |
| TPM | 2.0 (vTPM for Hyper-V/QEMU; VirtualBox: enable TPM 2.0 + Secure Boot) |
| vCPU | 4 |
| RAM | 8 GB |
| Disk | 80 GB (Windows 11 minimum is 64 GB) |
| Display | ≥ 1024×768 (screenshot action) |
| Network | **Host-only / internal** segment shared only with the agent host (preferred) or NAT with port-forward to the host-only side. Avoid bridged-to-LAN unless your LAN is trusted. |

Install Windows 11 x64, create a normal local user (e.g. `arena`), log in,
then **snapshot the clean desktop**.

## 3. Prepare the guest

In the VM:

1. Install **Python 3.11+ x64** from python.org, ticking “Add to PATH”
   (or `winget install Python.Python.3.12`).
2. Make sure `openssl` is available for cert generation — easiest is
   **Git for Windows** (`winget install Git.Git`), which puts
   `openssl.exe` on PATH.
3. Copy this repository into the VM (e.g. `C:\arena-windows-agent`).
4. (Optional, recommended admin fallback) Enable the built-in OpenSSH
   Server: Settings → Apps → Optional features → *OpenSSH Server*, then
   in an elevated PowerShell:

   ```powershell
   Start-Service sshd
   Set-Service -Name sshd -StartupType Automatic
   ```

   This is for host administration only; agent control still goes
   through the gateway below.

## 4. Certificates and token (generate on the Linux agent host)

```bash
# Add the VM's host-only IP as a SAN (required: TLS hostname verification
# must match the address the client connects to):
python3 -m windows_agent.certtool --out ./certs --server-san IP:192.168.56.10
# ca.crt ca.key server.crt server.key client.crt client.key token.txt
```

* Copy `server.crt`, `server.key`, `ca.crt`, `token.txt` into the VM
  (e.g. `%LOCALAPPDATA%\ArenaWindowsAgent\certs\` + `token.txt` beside it).
* Keep `client.crt`, `client.key`, `ca.crt`, `token.txt` on the Linux host.
* Keep `ca.key` offline. Never commit any of these files.

> If the VM is reached at a LAN/host-only IP (not 127.0.0.1), the
> `--server-san IP:<vm-ip>` (or `--server-san DNS:<hostname>`) flag above
> is **required** — TLS hostname verification will (correctly) reject a
> certificate whose SANs do not include the address being connected to.
> Loopback (`DNS:localhost,IP:127.0.0.1`) is always included. If you
> generate the certificates inside the VM instead, pass the same value
> to `scripts\setup-windows.ps1 -ServerSan "IP:<vm-ip>"`.

## 5. First run inside the VM (foreground test)

```powershell
cd C:\arena-windows-agent
powershell -ExecutionPolicy Bypass -File .\scripts\run-agent.ps1 `
  -BindAddress 192.168.56.10 -Port 8443    # use the VM's host-only IP
```

Leave it running, then from the Linux agent host:

```bash
export ARENA_AGENT_TOKEN="$(cat certs/token.txt)"
python3 -m windows_agent.client --url https://192.168.56.10:8443 \
  --ca certs/ca.crt --cert certs/client.crt --key certs/client.key health
python3 -m windows_agent.client --url https://192.168.56.10:8443 \
  --ca certs/ca.crt --cert certs/client.crt --key certs/client.key info
python3 -m windows_agent.client --url https://192.168.56.10:8443 \
  --ca certs/ca.crt --cert certs/client.crt --key certs/client.key screenshot vm.png
```

Expected: `health` returns `"simulated": false`, `backend: "windows"`.

## 6. Make it persistent (interactive scheduled task)

```powershell
.\scripts\setup-windows.ps1 -BindAddress 192.168.56.10 `
  -OpenFirewall -RemoteAddress 192.168.56.1 -InstallStartupTask
```

* Run this in an **elevated** PowerShell session when using
  `-OpenFirewall` (creating firewall rules requires Administrator rights);
  without elevation that step will fail while the rest may succeed.
* `-OpenFirewall` creates a Private-profile rule for TCP 8443 restricted to
  the agent host IP only.
* `-InstallStartupTask` registers an at-logon task in the **interactive**
  session (required for screenshot/clipboard — a Session-0 service has no
  desktop). The agent then starts whenever the VM user logs on.

## 7. Verify, then snapshot

From Linux: `health`, `info`, `actions`, one `screenshot`, one
`run_script example-info`, and a wrong-token request (must be 401).
Check `%LOCALAPPDATA%\ArenaWindowsAgent\audit.jsonl` inside the VM.
Then take a “known-good agent” snapshot.

## Troubleshooting

| Symptom | Likely cause / fix |
|---|---|
| TLS handshake failure from Linux | Wrong CA/client cert, or SAN does not include the VM IP/hostname |
| HTTP 401 | Token mismatch (both sides must have the same `token.txt` value) |
| Screenshot errors mentioning interactive desktop | Agent running as a service / Session 0 — run via the logon task or manually in the logged-on session |
| Screenshot shows the lock screen / clipboard is empty | The VM desktop is locked or signed out — keep the agent user's session logged on **and unlocked** while automation runs |
| Clipboard empty in automation CI | Expected: runners have no interactive desktop (see `docs/TESTING.md`) |
| `powershell.exe not found` | Running the *fake* backend on Windows by mistake — use `--backend windows` (the `.ps1` launcher already does) |
| Firewall timeouts | Allow TCP 8443 only from the agent IP; check the VM is on the Private profile |
