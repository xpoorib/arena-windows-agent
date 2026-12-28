"""Backends: real Windows implementation and an explicit fake for testing.

The real backend is meant to run **on Windows** (Windows 11 VM or physical
PC). It talks to the OS through PowerShell (``Get-CimInstance`` etc. -- WMIC
was removed from Windows 11 24H2+, so it is never used).

The fake backend exists only so the protocol/client/server can be tested on
Linux. Every response from it is flagged ``simulated: true``; it must never be
mistaken for a real Windows test.
"""

from __future__ import annotations

import base64
import json
import os
import platform
import re
import struct
import subprocess
import sys
import tempfile
import zlib
from pathlib import Path
from typing import Any, Dict, Optional

from .security import truncate_output

SCRIPT_NAME_RE = re.compile(r"^[A-Za-z0-9_-]+\.ps1$")
APP_NAME_RE = re.compile(r"^[a-z][a-z0-9_-]{0,63}$")

# Actions exposed by the gateway. ``run_powershell`` is gated separately.
ACTION_DESCRIPTIONS: Dict[str, str] = {
    "system_info": "Operating system, host, user, CPU/RAM summary.",
    "list_processes": "List running processes (argument: limit).",
    "screenshot": "Capture the primary monitor as PNG (interactive session).",
    "clipboard_get": "Read the interactive-session clipboard text.",
    "clipboard_set": "Set the interactive-session clipboard text (argument: text).",
    "open_app": "Launch an allowlisted application (argument: app).",
    "run_script": "Run a server-side registered .ps1 script (argument: name).",
    "run_powershell": "Run arbitrary PowerShell. DISABLED unless explicitly enabled.",
}

DEFAULT_ALLOWED_APPS: Dict[str, str] = {
    "notepad": r"C:\Windows\System32\notepad.exe",
    "explorer": r"C:\Windows\explorer.exe",
}


class BackendError(RuntimeError):
    """A backend operation failed (reported to the client generically)."""


def _clamp_limit(value: Any, default: int = 50, maximum: int = 500) -> int:
    try:
        limit = int(value)
    except (TypeError, ValueError, OverflowError):
        return default
    return max(1, min(limit, maximum))


def _png_bytes(width: int = 8, height: int = 8, rgb=(32, 64, 128)) -> bytes:
    """Build a tiny solid-colour PNG with the stdlib only (fake backend)."""

    def chunk(tag: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    raw = b"".join(b"\x00" + bytes(rgb) * width for _ in range(height))
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )


class BaseBackend:
    name = "base"
    is_fake = False

    def __init__(
        self,
        scripts_dir: Optional[str | Path] = None,
        allowed_apps: Optional[Dict[str, str]] = None,
        allow_arbitrary_powershell: bool = False,
        timeout: int = 30,
        max_output_bytes: int = 65_536,
    ) -> None:
        self.scripts_dir = Path(scripts_dir) if scripts_dir else Path("allowed_scripts")
        self.allowed_apps = dict(allowed_apps or DEFAULT_ALLOWED_APPS)
        self.allow_arbitrary_powershell = allow_arbitrary_powershell
        self.timeout = timeout
        self.max_output_bytes = max_output_bytes

    # -- dispatch ---------------------------------------------------------
    def available_actions(self) -> Dict[str, str]:
        actions = dict(ACTION_DESCRIPTIONS)
        if not self.allow_arbitrary_powershell:
            actions.pop("run_powershell", None)
        return actions

    def execute(self, action: str, args: Dict[str, Any]) -> Any:
        handler = {
            "system_info": self.system_info,
            "list_processes": self.list_processes,
            "screenshot": self.screenshot,
            "clipboard_get": self.clipboard_get,
            "clipboard_set": self.clipboard_set,
            "open_app": self.open_app,
            "run_script": self.run_script,
            "run_powershell": self.run_powershell,
        }.get(action)
        if handler is None:
            raise ValueError(f"unknown action: {action}")
        if action == "screenshot":
            return {
                "png_base64": base64.b64encode(handler()).decode("ascii"),
                "format": "png",
            }
        return handler(args)

    # -- to override ------------------------------------------------------
    def system_info(self, args: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        raise NotImplementedError

    def list_processes(self, args: Optional[Dict[str, Any]] = None) -> Any:
        raise NotImplementedError

    def screenshot(self, args: Optional[Dict[str, Any]] = None) -> bytes:
        raise NotImplementedError

    def clipboard_get(self, args: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        raise NotImplementedError

    def clipboard_set(self, args: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        raise NotImplementedError

    def open_app(self, args: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        raise NotImplementedError

    def run_script(self, args: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        raise NotImplementedError

    def run_powershell(self, args: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        if not self.allow_arbitrary_powershell:
            raise PermissionError("arbitrary PowerShell execution is disabled")
        raise NotImplementedError


class WindowsBackend(BaseBackend):
    """Real backend. Only fully functional on Windows."""

    name = "windows"
    is_fake = False

    # -- PowerShell plumbing ----------------------------------------------
    def _powershell_command(self, command: str, timeout: Optional[int] = None,
                            extra_env: Optional[Dict[str, str]] = None) -> str:
        env = dict(os.environ)
        if extra_env:
            env.update(extra_env)
        argv = [
            "powershell.exe",
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-Command",
            command,
        ]
        kwargs: Dict[str, Any] = {}
        if sys.platform.startswith("win"):
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            proc = subprocess.run(
                argv,
                capture_output=True,
                text=True,
                timeout=timeout or self.timeout,
                env=env,
                **kwargs,
            )
        except FileNotFoundError as exc:
            raise BackendError("powershell.exe not found on this host") from exc
        except subprocess.TimeoutExpired as exc:
            raise BackendError("PowerShell command timed out") from exc
        if proc.returncode != 0:
            detail = truncate_output((proc.stderr or proc.stdout or "").strip(), 500)
            raise BackendError(f"PowerShell failed (exit {proc.returncode}): {detail}")
        return proc.stdout or ""

    def _powershell_json(self, command: str) -> Any:
        out = self._powershell_command(command).strip()
        if not out:
            return None
        return json.loads(out)

    # -- actions ------------------------------------------------------------
    def system_info(self, args: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        info: Dict[str, Any] = {
            "simulated": False,
            "backend": self.name,
            "platform": platform.platform(),
            "python_version": platform.python_version(),
            "hostname": platform.node(),
            "os": {"caption": platform.system(), "version": platform.version()},
        }
        if sys.platform.startswith("win"):
            ps = (
                "Get-CimInstance Win32_OperatingSystem | "
                "Select-Object Caption, Version, BuildNumber, OSArchitecture, "
                "TotalVisibleMemorySize, FreePhysicalMemory, "
                "LastBootUpTime | ConvertTo-Json -Compress"
            )
            try:
                data = self._powershell_json(ps)
                if isinstance(data, dict):
                    info["os"].update(data)
                    total_kb = data.get("TotalVisibleMemorySize")
                    free_kb = data.get("FreePhysicalMemory")
                    if isinstance(total_kb, (int, float)):
                        info["memory"] = {
                            "total_bytes": int(total_kb) * 1024,
                            "free_bytes": int(free_kb) * 1024 if isinstance(free_kb, (int, float)) else None,
                        }
            except Exception as exc:  # keep basic info even if CIM fails
                info["os_detail_error"] = str(exc)
        return info

    def list_processes(self, args: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        if not sys.platform.startswith("win"):
            raise BackendError(
                "list_processes requires the real Windows backend on Windows"
            )
        limit = _clamp_limit((args or {}).get("limit"))
        ps = (
            f"Get-Process | Sort-Object ProcessName | Select-Object -First {limit} "
            "Id, ProcessName, CPU, WS | ConvertTo-Json -Compress"
        )
        data = self._powershell_json(ps)
        if data is None:
            processes = []
        elif isinstance(data, dict):
            processes = [data]
        else:
            processes = data
        return {"count": len(processes), "processes": processes}

    def screenshot(self, args: Optional[Dict[str, Any]] = None) -> bytes:
        if not sys.platform.startswith("win"):
            raise BackendError("screenshot requires the real Windows backend on Windows")
        ps = r"""
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
$bounds = [System.Windows.Forms.Screen]::PrimaryScreen.Bounds
$bitmap = New-Object System.Drawing.Bitmap $bounds.Width, $bounds.Height
$graphics = [System.Drawing.Graphics]::FromImage($bitmap)
$graphics.CopyFromScreen($bounds.Location, [System.Drawing.Point]::Empty, $bounds.Size)
$path = [System.IO.Path]::Combine($env:TEMP, "arena-screenshot-" + [System.Guid]::NewGuid().ToString("N") + ".png")
$bitmap.Save($path, [System.Drawing.Imaging.ImageFormat]::Png)
$graphics.Dispose(); $bitmap.Dispose()
Write-Output $path
"""
        out = self._powershell_command(ps).strip().splitlines()
        path = out[-1].strip() if out else ""
        try:
            if not path or not Path(path).is_file():
                raise BackendError(
                    "screenshot failed: no interactive desktop available "
                    "(run the agent in the logged-on user session, not Session 0)"
                )
            return Path(path).read_bytes()
        finally:
            if path and Path(path).is_file():
                Path(path).unlink(missing_ok=True)

    def clipboard_get(self, args: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        if not sys.platform.startswith("win"):
            raise BackendError("clipboard requires the real Windows backend on Windows")
        text = self._powershell_command("Get-Clipboard -Raw")
        return {"text": truncate_output(text, 10_000)}

    def clipboard_set(self, args: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        if not sys.platform.startswith("win"):
            raise BackendError("clipboard requires the real Windows backend on Windows")
        text = str((args or {}).get("text", ""))
        if len(text) > 10_000:
            raise ValueError("clipboard text too long (max 10000 chars)")
        if chr(0) in text:
            raise ValueError("clipboard text contains a NUL byte")
        # Text travels via environment, never interpolated into the command.
        self._powershell_command(
            "Set-Clipboard -Value $env:ARENA_CLIPBOARD_TEXT",
            extra_env={"ARENA_CLIPBOARD_TEXT": text},
        )
        return {"ok": True}

    def open_app(self, args: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        app = str((args or {}).get("app", "")).lower()
        if not APP_NAME_RE.match(app):
            raise ValueError("invalid app name")
        exe = self.allowed_apps.get(app)
        if not exe:
            raise PermissionError(f"app is not allowlisted: {app}")
        if not Path(exe).is_file():
            raise BackendError(f"allowlisted executable not found: {exe}")
        subprocess.Popen([exe], close_fds=True)
        return {"ok": True, "app": app}

    def run_script(self, args: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        name = str((args or {}).get("name", ""))
        if not SCRIPT_NAME_RE.match(name):
            raise ValueError("invalid script name (basename .ps1 only)")
        scripts_dir = self.scripts_dir.resolve()
        script = (scripts_dir / name).resolve()
        if script.parent != scripts_dir:
            raise PermissionError("script path escapes the allowed scripts directory")
        if not script.is_file():
            raise BackendError(f"registered script not found: {name}")
        if not sys.platform.startswith("win"):
            raise BackendError("run_script requires Windows (powershell.exe)")
        argv = [
            "powershell.exe", "-NoProfile", "-NonInteractive",
            "-ExecutionPolicy", "Bypass", "-File", str(script),
        ]
        kwargs: Dict[str, Any] = {}
        if sys.platform.startswith("win"):
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            proc = subprocess.run(
                argv, capture_output=True, text=True, timeout=self.timeout, **kwargs
            )
        except subprocess.TimeoutExpired as exc:
            raise BackendError("script timed out") from exc
        return {
            "script": name,
            "exit_code": proc.returncode,
            "stdout": truncate_output(proc.stdout or "", self.max_output_bytes),
            "stderr": truncate_output(proc.stderr or "", self.max_output_bytes),
        }

    def run_powershell(self, args: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        if not self.allow_arbitrary_powershell:
            raise PermissionError("arbitrary PowerShell execution is disabled")
        command = str((args or {}).get("command", ""))
        if not command.strip():
            raise ValueError("command is required")
        if len(command) > 4_000:
            raise ValueError("command too long")
        out = self._powershell_command(command)
        return {"stdout": truncate_output(out, self.max_output_bytes)}


class FakeBackend(BaseBackend):
    """Explicit simulation for Linux/protocol tests. Never real Windows."""

    name = "fake"
    is_fake = True

    def __init__(self, *a: Any, **kw: Any) -> None:
        super().__init__(*a, **kw)
        self._clipboard = ""
        self.opened_apps: list[str] = []

    def system_info(self, args: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        return {
            "simulated": True,
            "backend": self.name,
            "platform": f"FakeWindows (simulated on {sys.platform})",
            "python_version": platform.python_version(),
            "hostname": "SIMULATED-HOST",
            "os": {"caption": "Simulated Windows", "version": "0.0.0-fake"},
            "note": "This is NOT a real Windows machine. Protocol test only.",
        }

    def list_processes(self, args: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        limit = _clamp_limit((args or {}).get("limit"))
        procs = [
            {"Id": 1, "ProcessName": "simulated-explorer"},
            {"Id": 2, "ProcessName": "simulated-runtime"},
        ]
        return {"simulated": True, "count": min(limit, len(procs)), "processes": procs[:limit]}

    def screenshot(self, args: Optional[Dict[str, Any]] = None) -> bytes:
        return _png_bytes()

    def clipboard_get(self, args: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        return {"simulated": True, "text": self._clipboard}

    def clipboard_set(self, args: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        text = str((args or {}).get("text", ""))
        if len(text) > 10_000:
            raise ValueError("clipboard text too long (max 10000 chars)")
        if chr(0) in text:
            raise ValueError("clipboard text contains a NUL byte")
        self._clipboard = text
        return {"simulated": True, "ok": True}

    def open_app(self, args: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        app = str((args or {}).get("app", "")).lower()
        if not APP_NAME_RE.match(app):
            raise ValueError("invalid app name")
        if app not in self.allowed_apps:
            raise PermissionError(f"app is not allowlisted: {app}")
        self.opened_apps.append(app)
        return {"simulated": True, "ok": True, "app": app}

    def run_script(self, args: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        name = str((args or {}).get("name", ""))
        if not SCRIPT_NAME_RE.match(name):
            raise ValueError("invalid script name (basename .ps1 only)")
        scripts_dir = self.scripts_dir.resolve()
        script = (scripts_dir / name).resolve()
        if script.parent != scripts_dir:
            raise PermissionError("script path escapes the allowed scripts directory")
        if not script.is_file():
            raise BackendError(f"registered script not found: {name}")
        return {
            "simulated": True,
            "script": name,
            "exit_code": 0,
            "stdout": "[simulated] script was NOT executed (fake backend)\n",
            "stderr": "",
        }

    def run_powershell(self, args: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        if not self.allow_arbitrary_powershell:
            raise PermissionError("arbitrary PowerShell execution is disabled")
        # Even when enabled, the fake backend never executes anything real.
        return {"simulated": True, "stdout": "[simulated] PowerShell was NOT executed\n"}


def get_backend(
    name: str,
    scripts_dir: Optional[str | Path] = None,
    allowed_apps: Optional[Dict[str, str]] = None,
    allow_arbitrary_powershell: bool = False,
) -> BaseBackend:
    normalised = (name or "auto").lower()
    if normalised == "auto":
        normalised = "windows" if sys.platform.startswith("win") else "fake"
    if normalised == "windows":
        return WindowsBackend(
            scripts_dir=scripts_dir,
            allowed_apps=allowed_apps,
            allow_arbitrary_powershell=allow_arbitrary_powershell,
        )
    if normalised in ("fake", "simulated"):
        return FakeBackend(
            scripts_dir=scripts_dir,
            allowed_apps=allowed_apps,
            allow_arbitrary_powershell=allow_arbitrary_powershell,
        )
    raise ValueError(f"unknown backend: {name!r} (expected auto|windows|fake)")
