#!/usr/bin/env python3
"""Thin wrapper around windows_agent.certtool (see that module for details)."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from windows_agent.certtool import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
