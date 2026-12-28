"""Check whether the *current* machine could run a Windows 11 VM.

This exists so the project never claims a VM was tested when the host
simply cannot run one. Thresholds are the official Windows 11 minimums
(4 GB RAM, 64 GB storage, TPM 2.0 / Secure Boot, 2+ cores) with headroom
for the ISO (~9 GB) and the host OS itself.
"""

from __future__ import annotations

import os
import platform
import shutil
import sys
from pathlib import Path
from typing import Any, Dict, Optional

MIN_RAM_GB = 4
RECOMMENDED_RAM_GB = 16
MIN_FREE_DISK_GB = 80  # ISO (~9 GB) + VM disk (64 GB) + host headroom
MIN_CORES = 2


def _total_memory_bytes() -> Optional[int]:
    try:
        if hasattr(os, "sysconf"):
            return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")  # type: ignore[attr-defined]
    except (ValueError, OSError, AttributeError):
        pass
    try:
        import ctypes

        class _MemStatus(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]

        status = _MemStatus()
        status.dwLength = ctypes.sizeof(_MemStatus)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):  # type: ignore[attr-defined]
            return int(status.ullTotalPhys)
    except Exception:
        pass
    return None


def _cpu_virtualisation_flag() -> Optional[bool]:
    """True/False if detectable, else None (unknown)."""
    cpuinfo = Path("/proc/cpuinfo")
    if cpuinfo.is_file():
        text = cpuinfo.read_text(encoding="utf-8", errors="ignore").lower()
        if "vmx" in text or "svm" in text:
            return True
        return False
    return None  # e.g. on Windows: check via Hyper-V/systeminfo instead


def check_environment(path: str = ".") -> Dict[str, Any]:
    hypervisors = {
        name: shutil.which(tool)
        for name, tool in {
            "qemu": "qemu-system-x86_64",
            "libvirt": "virsh",
            "virtualbox": "VBoxManage",
            "vmware": "vmware",
            "hyperv": "vmconnect.exe",
        }.items()
    }
    mem_bytes = _total_memory_bytes()
    ram_gb = round(mem_bytes / (1024**3), 2) if mem_bytes else None
    try:
        free_bytes = shutil.disk_usage(path).free
    except OSError:
        free_bytes = None
    disk_gb = round(free_bytes / (1024**3), 2) if free_bytes is not None else None

    virt_flag = _cpu_virtualisation_flag()
    kvm_exists = Path("/dev/kvm").exists()
    blockers: list[str] = []

    if sys.platform.startswith("linux"):
        if virt_flag is False:
            blockers.append("CPU virtualisation flags (vmx/svm) not exposed to this environment")
        if not kvm_exists:
            blockers.append("/dev/kvm not present (no KVM; nested virtualisation unavailable)")
    # On every platform: without a detectable hypervisor we must not claim
    # this host can run a VM (previously this check was Linux-only, which
    # could false-positive on Windows/macOS hosts with no hypervisor).
    if not any(hypervisors.values()):
        blockers.append("no hypervisor found (qemu-system-x86_64 / virsh / VBoxManage / vmware / Hyper-V vmconnect)")
    if ram_gb is None:
        blockers.append("could not determine RAM size")
    elif ram_gb < MIN_RAM_GB:
        blockers.append(f"RAM {ram_gb} GB is below the Windows 11 minimum of {MIN_RAM_GB} GB")
    if disk_gb is None:
        blockers.append("could not determine free disk space")
    elif disk_gb < MIN_FREE_DISK_GB:
        blockers.append(
            f"free disk {disk_gb} GB < required ~{MIN_FREE_DISK_GB} GB "
            "(Windows 11 ISO ~9 GB + VM disk >=64 GB + host headroom)"
        )
    if (os.cpu_count() or 0) < MIN_CORES:
        blockers.append(f"only {os.cpu_count()} CPU core(s); Windows 11 needs >= {MIN_CORES}")

    can_run = not blockers
    return {
        "platform": platform.platform(),
        "python_version": platform.python_version(),
        "cpu_count": os.cpu_count(),
        "cpu_virtualisation_flag_exposed": virt_flag,
        "kvm_device_present": kvm_exists,
        "hypervisors_found": {k: (v is not None) for k, v in hypervisors.items()},
        "ram_gb": ram_gb,
        "free_disk_gb": disk_gb,
        "openssl_found": shutil.which("openssl") is not None,
        "can_run_windows11_vm_here": can_run,
        "blockers": blockers,
        "note": (
            "can_run_windows11_vm_here=False means a REAL Windows 11 VM was NOT "
            "run in this environment. Use a suitable host (see "
            "docs/WINDOWS11_VM_SETUP.md) or a real Windows machine."
        ),
    }
