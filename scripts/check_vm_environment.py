#!/usr/bin/env python3
"""Report whether this machine can run a real Windows 11 VM.

Usage:  python scripts/check_vm_environment.py [--json]
Exit code 0 = report printed (check the JSON field
``can_run_windows11_vm_here``); this script never installs anything.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from windows_agent.vmcheck import check_environment  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--json", action="store_true")
    ns = parser.parse_args()
    report = check_environment()
    if ns.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        print(f"platform          : {report['platform']}")
        print(f"cpu cores         : {report['cpu_count']}")
        print(f"RAM (GB)          : {report['ram_gb']}")
        print(f"free disk (GB)    : {report['free_disk_gb']}")
        print(f"virt flag exposed : {report['cpu_virtualisation_flag_exposed']}")
        print(f"/dev/kvm present  : {report['kvm_device_present']}")
        print(f"hypervisors       : {report['hypervisors_found']}")
        print(f"openssl           : {report['openssl_found']}")
        print(f"can run Win11 VM  : {report['can_run_windows11_vm_here']}")
        for blocker in report["blockers"]:
            print(f"  BLOCKER: {blocker}")
        print()
        print(report["note"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
