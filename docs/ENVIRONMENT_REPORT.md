# Environment report — 2026-12-28

Honest record of what this sandbox can and cannot do, and what was found
about the Windows 11 ISO source the user pointed to. **No Windows VM was
installed or tested in this environment.**

## 1. This sandbox cannot run a Windows 11 VM

Measured with `python scripts/check_vm_environment.py --json`:

| Check | Result | Windows 11 / VM need |
|---|---|---|
| OS | Debian 12, x86_64 | — |
| CPU cores | 2 | ≥ 2 (bare minimum) |
| CPU virtualisation flag (`vmx`/`svm`) | **not exposed** | required for hardware acceleration |
| `/dev/kvm` | **absent** | required for KVM/QEMU acceleration |
| Hypervisor binaries (`qemu-system-x86_64`, `virsh`, `VBoxManage`, `vmware`) | **none found** | one is required |
| RAM | 3.85 GB | Windows 11 minimum 4 GB (+ host OS overhead) |
| Free disk | 19.28 GB | ISO ≈ 8.6 GB + VM disk ≥ 64 GB + headroom |
| `can_run_windows11_vm_here` | **false** | — |

Blockers reported by the checker:

```
CPU virtualisation flags (vmx/svm) not exposed to this environment
/dev/kvm not present (no KVM; nested virtualisation unavailable)
no hypervisor found (qemu-system-x86_64 / virsh / VBoxManage / vmware / Hyper-V vmconnect)
RAM 3.85 GB is below the Windows 11 minimum of 4 GB
free disk 19.28 GB < required ~80 GB (ISO ~9 GB + VM disk >=64 GB + host headroom)
```

Even pure emulation (no KVM) is not viable here: with <4 GB RAM total the
guest could not meet the Windows 11 minimum, and the disk cannot hold the
ISO plus a 64 GB guest disk.

## 2. Windows 11 ISO on p30download.ir (checked 2026-12-28)

Page: <https://p30download.ir/fa/entry/97807/windows-11-r1>

| Field | Value on the page |
|---|---|
| Edition | Windows 11 **26H2**, Build **26300.10251** (Dec 2026) |
| Architectures offered | **x64 / arm64** (this project targets **x64**) |
| ISO size | **8630 MB** |
| Variants | **MSDN Untouched** (official Microsoft image, hash matches Microsoft) and **Unlocked** (unofficial: TPM/Secure Boot checks removed, activation tool bundled) |
| Download links | Page showed “download links are being prepared”; no direct ISO URL was extractable from the fetched page |
| Availability from this sandbox | ❌ `curl https://p30download.ir` fails (`SSL_ERROR_SYSCALL`); this sandbox's outbound network is restricted to allow-listed hosts (GitHub/npm/PyPI) |

Conclusions:

1. **Do not download the “Unlocked” variant** for this project: it is a
   modified image with an activation tool baked in — unacceptable supply-
   chain and licensing risk for a remote-control agent host.
2. If you use this source at all, use **MSDN Untouched x64** and verify the
   SHA-256 against Microsoft's published hash before installing.
3. Downloading was **not attempted** here: it is impossible from this
   sandbox (network policy) and would not fit anyway (8.6 GB ISO into
   19.3 GB free, then a ≥64 GB guest disk).
4. The recommended source remains Microsoft's official download page /
   evaluation media; the ISO itself must never be committed to this repo
   (see `.gitignore`).

## 3. What *was* tested instead (and its limits)

| Test | Where | Proves | Does **not** prove |
|---|---|---|---|
| Unit tests + mTLS protocol tests with `FakeBackend` | This Linux sandbox + Linux CI | Client/server/TLS/auth/validation/audit logic | Anything about real Windows |
| `WindowsBackend.system_info/list_processes` smoke test | GitHub Actions `windows-latest` runner | Real Windows (Server) PowerShell/CIM calls work | Windows 11 VM behaviour; screenshot/clipboard (no interactive desktop on runner) |
| Windows 11 VM end-to-end (install → agent → control from Linux) | **Not done anywhere yet** | — | Must be done on a suitable host per `docs/WINDOWS11_VM_SETUP.md` |

See `docs/TESTING.md` for the full matrix.
