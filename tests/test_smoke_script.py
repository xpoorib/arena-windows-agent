"""Focused tests for scripts/linux_vm_smoke_test.sh assertions."""
from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SMOKE_SCRIPT = REPO_ROOT / "scripts" / "linux_vm_smoke_test.sh"


class SmokeScriptTests(unittest.TestCase):
    @unittest.skipIf(
        sys.platform == "win32" or shutil.which("bash") is None,
        "bash smoke script is intended for Linux/POSIX clients",
    )
    def test_bash_syntax_ok(self) -> None:
        proc = subprocess.run(
            ["bash", "-n", str(SMOKE_SCRIPT)],
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_wrong_token_http_401_matching(self) -> None:
        # Mirror the exact negative-token check from scripts/linux_vm_smoke_test.sh
        script_text = SMOKE_SCRIPT.read_text(encoding="utf-8")
        self.assertIn('grep -qE "HTTP 401\\b"', script_text)

        if sys.platform == "win32" or shutil.which("bash") is None:
            self.skipTest("bash grep check is intended for Linux/POSIX clients")

        def check(stderr_text: str) -> bool:
            proc = subprocess.run(
                ["bash", "-c", 'grep -qE "HTTP 401\\b"'],
                input=stderr_text,
                text=True,
                capture_output=True,
            )
            return proc.returncode == 0

        # Exact AgentClientError output format from windows_agent/client.py
        self.assertTrue(
            check('error: agent returned HTTP 401 status=401 body={"ok": false, "error": "unauthorized"}\n')
        )
        # Must reject 403, other HTTP errors, connection failures, and empty output
        self.assertFalse(
            check('error: agent returned HTTP 403 status=403 body={"ok": false, "error": "forbidden"}\n')
        )
        self.assertFalse(
            check('error: agent returned HTTP 500 status=500 body=internal error\n')
        )
        self.assertFalse(
            check('error: connection/TLS error: [Errno 111] Connection refused status=None body=\n')
        )
        self.assertFalse(check(""))
        # Also verify word boundary prevents matching 4010 etc.
        self.assertFalse(check("error: agent returned HTTP 4010 status=4010\n"))

    def test_health_json_rejects_simulated_when_expect_real(self) -> None:
        # Verify the smoke test script contains JSON-based simulated/backend checks
        script_text = SMOKE_SCRIPT.read_text(encoding="utf-8")
        self.assertIn('data.get("simulated") is True', script_text)
        self.assertIn('backend != "windows"', script_text)

        snippet = (
            "import json, sys\n"
            "data = json.load(open(sys.argv[1], encoding='utf-8'))\n"
            "expect_real = sys.argv[2] == '1'\n"
            "if data.get('simulated') is True and expect_real: sys.exit(1)\n"
            "if expect_real and data.get('backend') != 'windows': sys.exit(1)\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "health.json"
            for payload, expected_rc in [
                ('{"simulated":true,"backend":"fake"}', 1),
                ('{"simulated": true, "backend": "windows"}', 1),
                ('{"simulated": false, "backend": "fake"}', 1),
                ('{"simulated": false, "backend": "windows"}', 0),
            ]:
                p.write_text(payload, encoding="utf-8")
                proc = subprocess.run(["python3", "-c", snippet, str(p), "1"])
                self.assertEqual(proc.returncode, expected_rc, payload)


if __name__ == "__main__":
    unittest.main()
