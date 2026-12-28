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

Set your environment variables once (replace with your actual host-only IPs
and Windows local user name):

```bash
VM_IP="192.168.56.10"      # host-only IP of the Windows 11 VM
HOST_IP="192.168.56.1"     # host-only IP of the Linux agent host
PORT="8443"
WIN_USER="arena"           # local Windows user that stays logged on

# Add the VM's host-only IP as a SAN (required: TLS hostname verification
# must match the address the client connects to):
python3 -m windows_agent.certtool --out ./certs --server-san "IP:${VM_IP}"
# Produces: ca.crt ca.key server.crt server.key client.crt client.key token.txt
```

**Before copying files with `scp`, create the destination directory inside
the Windows VM** (PowerShell):

```powershell
$CertDir = "C:\arena-windows-agent\certs"
New-Item -ItemType Directory -Force -Path $CertDir | Out-Null
```

Then copy **only** the server-side files from Linux to the VM:

```bash
# ca.key and client.key MUST NEVER be copied to the VM.
scp certs/ca.crt certs/server.crt certs/server.key certs/token.txt \
    "${WIN_USER}@${VM_IP}:C:/arena-windows-agent/certs/"
```

**Where each file belongs:**

| File | Linux agent host | Windows 11 VM (`C:\arena-windows-agent\certs\`) | Offline backup |
|---|---|---|---|
| `ca.crt` | Keep | Copy | Optional |
| `ca.key` | Move offline after signing | **NEVER copy** | Keep offline & encrypted |
| `server.crt` | Not needed | Copy | Optional |
| `server.key` | Not needed | Copy | Optional |
| `client.crt` | Keep | Not needed | Optional |
| `client.key` | Keep (`0600`) | **NEVER copy** | Optional |
| `token.txt` | Keep (`0600`) | Copy | Optional |

Never commit any of these files.

> If the VM is reached at a LAN/host-only IP (not 127.0.0.1), the
> `--server-san IP:<vm-ip>` (or `--server-san DNS:<hostname>`) flag above
> is **required** — TLS hostname verification will (correctly) reject a
> certificate whose SANs do not include the address being connected to.
> Loopback (`DNS:localhost,IP:127.0.0.1`) is always included. If you
> generate the certificates inside the VM instead, pass the same value
> to `scripts\setup-windows.ps1 -ServerSan "IP:$VmIp"`.

## 5. First run inside the VM (foreground test)

Inside the Windows VM (as the logged-on local user, e.g. `arena`, with the
desktop unlocked):

```powershell
$VmIp    = "192.168.56.10"
$Port    = 8443
$CertDir = "C:\arena-windows-agent\certs"
$Token   = "C:\arena-windows-agent\certs\token.txt"

cd C:\arena-windows-agent
powershell -ExecutionPolicy Bypass -File .\scripts\run-agent.ps1 `
  -BindAddress $VmIp -Port $Port -CertDir $CertDir -TokenFile $Token
```

Leave it running, then from the Linux agent host (using a Bash array —
never a plain string variable for the command):

```bash
VM_IP="192.168.56.10"
PORT="8443"
export ARENA_AGENT_TOKEN="$(tr -d '\r\n' < certs/token.txt)"

CLIENT=(
  python3 -m windows_agent.client
  --url "https://${VM_IP}:${PORT}"
  --ca certs/ca.crt
  --cert certs/client.crt
  --key certs/client.key
)

"${CLIENT[@]}" health
"${CLIENT[@]}" info
"${CLIENT[@]}" exec list_processes --json '{"limit": 5}'
"${CLIENT[@]}" screenshot vm.png
```

Expected: `health` returns `"simulated": false`, `"backend": "windows"`.

## 6. Make it persistent (interactive scheduled task)

In an **elevated** PowerShell inside the Windows VM (required for
`-OpenFirewall`):

```powershell
$VmIp    = "192.168.56.10"
$HostIp  = "192.168.56.1"
$Port    = 8443
$CertDir = "C:\arena-windows-agent\certs"
$Token   = "C:\arena-windows-agent\certs\token.txt"

cd C:\arena-windows-agent
.\scripts\setup-windows.ps1 `
  -BindAddress $VmIp `
  -Port $Port `
  -RemoteAddress $HostIp `
  -CertDir $CertDir `
  -TokenFile $Token `
  -OpenFirewall `
  -InstallStartupTask
```

* **Account & session:** The scheduled task (`ArenaWindowsAgent`) is
  registered with `-LogonType Interactive -RunLevel Limited` and triggered
  `-AtLogOn -User $env:USERNAME` (see `scripts/setup-windows.ps1`). It runs
  in that local user's **interactive desktop session** (Session 1+), never
  as `SYSTEM` / Session 0, and without elevation.

  | Desktop / Session state | `health` / `info` / `list_processes` | `screenshot` | `clipboard_get` / `clipboard_set` |
  |---|---|---|---|
  | Signed in & **unlocked** | Works | Works (real desktop) | Works |
  | Signed in & **locked** | Works | May capture lock screen / fail | May return empty or fail |
  | **Signed out** (no logon) | Gateway not started | Not available | Not available |
* `-OpenFirewall` creates a Private-profile rule for TCP 8443 restricted to
  `$HostIp` only.
* If you restart the VM, verify **both** stages separately from Linux:
  1. **Service readiness** (gateway responds over mTLS after logon):
     ```bash
     export ARENA_VM_URL="https://${VM_IP}:${PORT}"
     export ARENA_VM_EXPECT_REAL=1
     ./scripts/linux_vm_smoke_test.sh --wait-health 120 \
       --skip-screenshot --skip-clipboard --output-dir ./vm-test-restart-svc
     ```
  2. **Interactive session readiness** (only after the desktop is unlocked):
     ```bash
     ./scripts/linux_vm_smoke_test.sh --output-dir ./vm-test-restart-desktop
     ```

## 7. Verify, then snapshot

Run the Linux smoke test (it parses `health.json`, rejects `simulated: true`
when `ARENA_VM_EXPECT_REAL=1`, verifies `backend == "windows"`, and checks
that a wrong token returns **HTTP 401** specifically):

```bash
export ARENA_VM_URL="https://${VM_IP}:${PORT}"
export ARENA_VM_EXPECT_REAL=1
./scripts/linux_vm_smoke_test.sh --output-dir ./vm-test-evidence
```

Also verify `run_script example-info` manually and inspect
`%LOCALAPPDATA%\ArenaWindowsAgent\audit.jsonl` inside the VM (must contain
no token or private key). Then take a “known-good agent” snapshot.

> **Status:** None of the real Windows 11 VM steps above have been executed
> in this sandbox. Do not mark real Windows 11 tests as passed until you run
> them on a virtualisation-capable host and record the evidence.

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
