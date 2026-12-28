import shutil
import tempfile
import unittest
from pathlib import Path

from windows_agent.certtool import generate_certs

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


if __name__ == "__main__":
    unittest.main()
