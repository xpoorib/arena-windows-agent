"""REAL Windows backend tests.

Run only on a Windows host (e.g. the GitHub Actions ``windows-latest``
runner -- which is a real Windows Server runner, **not** a Windows 11 VM).
On Linux these are skipped, never faked into passing.

Screenshot/clipboard need an interactive desktop session; on CI runners
there is none, so those are opt-in via ARENA_TEST_INTERACTIVE=1.
"""

import os
import sys
import unittest

from windows_agent.backends import WindowsBackend

IS_WINDOWS = sys.platform.startswith("win")
INTERACTIVE = os.environ.get("ARENA_TEST_INTERACTIVE") == "1"


@unittest.skipUnless(IS_WINDOWS, "real Windows backend test (Windows host only)")
class RealWindowsBackendTests(unittest.TestCase):
    def setUp(self):
        self.backend = WindowsBackend(scripts_dir="allowed_scripts")

    def test_system_info_real(self):
        info = self.backend.system_info()
        self.assertFalse(info["simulated"])
        self.assertEqual(info["backend"], "windows")
        self.assertIn("os", info)

    def test_list_processes_real(self):
        result = self.backend.list_processes({"limit": 5})
        self.assertEqual(result["count"], len(result["processes"]))

    @unittest.skipUnless(INTERACTIVE, "needs interactive desktop (ARENA_TEST_INTERACTIVE=1)")
    def test_screenshot_and_clipboard_interactive_only(self):
        png = self.backend.screenshot()
        self.assertTrue(png.startswith(b"\x89PNG\r\n\x1a\n"))
        marker = "arena-agent-test"
        self.backend.clipboard_set({"text": marker})
        self.assertEqual(self.backend.clipboard_get()["text"].strip(), marker)

    def test_run_powershell_disabled_by_default(self):
        with self.assertRaises(PermissionError):
            self.backend.run_powershell({"command": "whoami"})


if __name__ == "__main__":
    unittest.main()
