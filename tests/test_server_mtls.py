"""End-to-end protocol test over real mTLS, with the FAKE backend.

This proves the client/server/TLS/auth path works. It does NOT prove
anything about real Windows -- the backend is explicitly simulated.
Skipped when openssl is unavailable.
"""

import shutil
import threading
import unittest
from pathlib import Path

from windows_agent.certtool import generate_certs
from windows_agent.client import AgentClientError, WindowsAgentClient
from windows_agent.config import AgentConfig
from windows_agent.server import build_server, wrap_tls

TOKEN = "test-token-not-secret-because-it-is-a-test"

HAS_OPENSSL = shutil.which("openssl") is not None


@unittest.skipUnless(HAS_OPENSSL, "openssl binary required for mTLS test")
class ServerMtlsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import tempfile

        cls.tmp = tempfile.TemporaryDirectory()
        cls.dir = Path(cls.tmp.name)
        generate_certs(cls.dir)
        cls.token_file = cls.dir / "token.txt"

        config = AgentConfig.from_token(
            TOKEN,
            host="127.0.0.1",
            port=0,  # ephemeral
            cert_file=str(cls.dir / "server.crt"),
            key_file=str(cls.dir / "server.key"),
            client_ca_file=str(cls.dir / "ca.crt"),
            backend_name="fake",
            scripts_dir="allowed_scripts",
            audit_log=str(cls.dir / "audit.jsonl"),
        )
        cls.server = wrap_tls(build_server(config), config)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f"https://127.0.0.1:{cls.port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=5)
        cls.tmp.cleanup()

    def client(self, token=TOKEN):
        return WindowsAgentClient(
            self.base,
            ca_file=str(self.dir / "ca.crt"),
            cert_file=str(self.dir / "client.crt"),
            key_file=str(self.dir / "client.key"),
            token=token,
        )

    def test_health_and_info_simulated(self):
        client = self.client()
        self.assertTrue(client.health()["ok"])
        self.assertTrue(client.health()["simulated"])
        info = client.info()
        self.assertTrue(info["ok"])
        self.assertTrue(info["result"]["simulated"])

    def test_execute_list_processes(self):
        result = self.client().execute("list_processes", {"limit": 2})
        self.assertTrue(result["ok"])
        self.assertEqual(result["result"]["count"], 2)

    def test_screenshot_png(self):
        png = self.client().screenshot()
        self.assertTrue(png.startswith(b"\x89PNG\r\n\x1a\n"))

    def test_wrong_token_rejected_401(self):
        with self.assertRaises(AgentClientError) as ctx:
            self.client(token="wrong-token").info()
        self.assertEqual(ctx.exception.status, 401)

    def test_no_token_rejected_401(self):
        with self.assertRaises(AgentClientError) as ctx:
            self.client(token="").health()
        self.assertEqual(ctx.exception.status, 401)

    def test_run_powershell_disabled_403(self):
        with self.assertRaises(AgentClientError) as ctx:
            self.client().execute("run_powershell", {"command": "whoami"})
        self.assertEqual(ctx.exception.status, 403)

    def test_unknown_action_400(self):
        with self.assertRaises(AgentClientError) as ctx:
            self.client().execute("does_not_exist", {})
        self.assertIn(ctx.exception.status, (400, 403))

    def test_script_traversal_rejected(self):
        with self.assertRaises(AgentClientError) as ctx:
            self.client().execute("run_script", {"name": "../outside.ps1"})
        self.assertEqual(ctx.exception.status, 400)

    def test_actions_list_hides_powershell(self):
        actions = self.client().actions()
        self.assertNotIn("run_powershell", actions["actions"])

    def test_audit_log_contains_no_token(self):
        self.client().info()
        audit = (self.dir / "audit.jsonl").read_text(encoding="utf-8")
        self.assertIn("system_info", audit)
        self.assertNotIn(TOKEN, audit)


if __name__ == "__main__":
    unittest.main()
