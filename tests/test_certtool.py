import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from windows_agent.certtool import generate_certs, validate_server_sans

HAS_OPENSSL = shutil.which("openssl") is not None


@unittest.skipUnless(HAS_OPENSSL, "openssl required")
class CertToolTests(unittest.TestCase):
    def test_generate_and_refuse_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "certs"
            files = generate_certs(out)
            for name in ("ca.crt", "ca.key", "server.crt", "server.key",
                         "client.crt", "client.key", "token.txt"):
                self.assertTrue(files[name].is_file(), name)
            token = (out / "token.txt").read_text(encoding="utf-8").strip()
            self.assertGreaterEqual(len(token), 32)
            with self.assertRaises(FileExistsError):
                generate_certs(out)
            # forced regeneration works
            generate_certs(out, overwrite=True)

    def test_server_san_validation(self):
        sans = validate_server_sans(["IP:192.168.56.10", "DNS:my-vm", "IP:192.168.56.10"])
        self.assertIn("IP:192.168.56.10", sans)
        self.assertIn("DNS:localhost", sans)  # loopback always present
        self.assertEqual(sans.count("IP:192.168.56.10"), 1)  # de-duplicated
        # Anything that is not a bare DNS/IP literal is an injection risk
        # in the openssl ext file and must be rejected.
        for bad in ["IP:1.2.3.4\n[evil]", "DNS:x,extendedKeyUsage=any", "../etc/passwd"]:
            with self.assertRaises(ValueError, msg=repr(bad)):
                validate_server_sans([bad])

    def test_server_cert_contains_vm_ip_san(self):
        openssl = shutil.which("openssl")
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "certs"
            generate_certs(out, server_sans=["IP:192.0.2.10"])
            text = subprocess.run(
                [openssl, "x509", "-noout", "-text", "-in", str(out / "server.crt")],
                capture_output=True, text=True, timeout=30, check=True,
            ).stdout
            self.assertIn("192.0.2.10", text)
            self.assertIn("127.0.0.1", text)


if __name__ == "__main__":
    unittest.main()
