"""Simulated-backend tests. These NEVER prove anything about real Windows."""

import tempfile
import unittest
from pathlib import Path

from windows_agent.backends import FakeBackend, get_backend

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


class FakeBackendTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.scripts = Path(self.tmp.name)
        (self.scripts / "example-info.ps1").write_text("# fake\n", encoding="utf-8")
        self.backend = FakeBackend(scripts_dir=self.scripts)

    def tearDown(self):
        self.tmp.cleanup()

    def test_system_info_is_flagged_simulated(self):
        info = self.backend.system_info()
        self.assertTrue(info["simulated"])
        self.assertEqual(info["backend"], "fake")

    def test_screenshot_is_png(self):
        result = self.backend.execute("screenshot", {})
        import base64

        png = base64.b64decode(result["png_base64"])
        self.assertTrue(png.startswith(PNG_SIGNATURE))
        self.assertTrue(self.backend.screenshot().startswith(PNG_SIGNATURE))

    def test_clipboard_roundtrip(self):
        self.backend.clipboard_set({"text": "hello"})
        self.assertEqual(self.backend.clipboard_get()["text"], "hello")
        with self.assertRaises(ValueError):
            self.backend.clipboard_set({"text": "bad\x00text"})

    def test_list_processes_nonfinite_limit_falls_back(self):
        # Direct backend calls bypass server-side validation; int(inf) must
        # not surface as an uncaught OverflowError.
        result = self.backend.list_processes({"limit": float("inf")})
        self.assertLessEqual(result["count"], 2)

    def test_open_app_allowlist(self):
        self.assertTrue(self.backend.open_app({"app": "notepad"})["ok"])
        with self.assertRaises(PermissionError):
            self.backend.open_app({"app": "evil-app"})

    def test_run_script_traversal_rejected(self):
        with self.assertRaises(ValueError):
            self.backend.run_script({"name": "../outside.ps1"})
        # backslash traversal is rejected by the basename regex too
        with self.assertRaises((ValueError, PermissionError)):
            self.backend.run_script({"name": "..\\outside.ps1"})

    def test_run_script_simulated_not_executed(self):
        result = self.backend.run_script({"name": "example-info.ps1"})
        self.assertTrue(result["simulated"])
        self.assertIn("NOT executed", result["stdout"])

    def test_run_powershell_disabled_by_default(self):
        with self.assertRaises(PermissionError):
            self.backend.run_powershell({"command": "whoami"})

    def test_actions_exclude_powershell_when_disabled(self):
        self.assertNotIn("run_powershell", self.backend.available_actions())
        enabled = FakeBackend(scripts_dir=self.scripts, allow_arbitrary_powershell=True)
        self.assertIn("run_powershell", enabled.available_actions())

    def test_get_backend_names(self):
        self.assertIsInstance(get_backend("fake"), FakeBackend)
        with self.assertRaises(ValueError):
            get_backend("nonsense")


if __name__ == "__main__":
    unittest.main()
