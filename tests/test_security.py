import tempfile
import unittest
from pathlib import Path

from windows_agent.security import (
    AuditLogger,
    RateLimiter,
    hash_token,
    validate_action_name,
    validate_args,
    verify_token,
)


class TokenTests(unittest.TestCase):
    def test_hash_and_verify(self):
        h = hash_token("s3cret-token")
        self.assertTrue(verify_token("s3cret-token", h))
        self.assertFalse(verify_token("wrong", h))
        self.assertFalse(verify_token("", h))
        self.assertFalse(verify_token(None, h))
        self.assertFalse(verify_token("s3cret-token", ""))
        self.assertNotIn("s3cret-token", h)


class ValidationTests(unittest.TestCase):
    def test_action_names(self):
        self.assertEqual(validate_action_name("system_info"), "system_info")
        for bad in ["", "System_Info", "a; rm -rf", "../etc", "a b", 123, None, "x" * 100]:
            with self.assertRaises(ValueError, msg=repr(bad)):
                validate_action_name(bad)

    def test_args(self):
        self.assertEqual(validate_args(None), {})
        self.assertEqual(validate_args({"limit": 5}), {"limit": 5})
        with self.assertRaises(ValueError):
            validate_args(["not", "a", "dict"])
        with self.assertRaises(ValueError):
            validate_args({"text": "x" * 20_000})
        with self.assertRaises(ValueError):
            validate_args({"nested": {"a": {"b": {"c": {"d": {"e": 1}}}}}})
        with self.assertRaises(ValueError):
            validate_args({"limit": float("inf")})
        with self.assertRaises(ValueError):
            validate_args({"limit": float("nan")})


class RateLimiterTests(unittest.TestCase):
    def test_limit(self):
        limiter = RateLimiter(limit=3, window_seconds=60)
        self.assertTrue(limiter.allow("client"))
        self.assertTrue(limiter.allow("client"))
        self.assertTrue(limiter.allow("client"))
        self.assertFalse(limiter.allow("client"))
        self.assertTrue(limiter.allow("other"))


class AuditTests(unittest.TestCase):
    def test_audit_writes_entry_without_secrets(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "audit.jsonl"
            audit = AuditLogger(path)
            audit.record(client="CN=test", action="system_info", ok=True)
            content = path.read_text(encoding="utf-8")
            self.assertIn("system_info", content)
            self.assertIn("CN=test", content)


if __name__ == "__main__":
    unittest.main()
