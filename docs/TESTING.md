# Testing — what is real, what is simulated, what is not tested

Honesty rule: **simulated results are never reported as real Windows
results**, and a skipped test is reported as skipped.

## Test matrix

| # | Test suite | Runs on | Backend | Kind | What it proves |
|---|---|---|---|---|---|
| 1 | `tests/test_security.py` | Linux + Windows CI | — | Unit | Token hashing/constant-time verify, action/args validation, rate limiter, audit log (no secrets) |
| 2 | `tests/test_fake_backend.py` | Linux + Windows CI | `FakeBackend` | **Simulated** | Action dispatch logic, allowlists, traversal rejection — flagged `simulated: true` |
| 3 | `tests/test_server_mtls.py` | Linux + Windows CI | `FakeBackend` over HTTPS | **Simulated transport, real TLS** | mTLS handshake, 401 on bad/no token, 403 on disabled PowerShell, 400 on traversal, screenshot PNG plumbing, audit contents |
| 4 | `tests/test_certtool.py` | Linux + Windows CI | openssl | Real tooling | CA/server/client cert + token generation, overwrite refusal |
| 5 | `tests/test_vmcheck.py` | Linux + Windows CI | — | Unit | VM-capability report shape/consistency |
| 6 | `tests/test_windows_real.py::test_system_info_real` / `test_list_processes_real` | **Windows only** (`.github/workflows/ci.yml` → `windows-latest`) | `WindowsBackend` | **REAL Windows** (hosted Server runner) | PowerShell/CIM `system_info` and process listing actually work on Windows |
| 7 | `test_screenshot_and_clipboard_interactive_only` | Windows **interactive desktop** with `ARENA_TEST_INTERACTIVE=1` | `WindowsBackend` | **REAL Windows** | Screenshot PNG + clipboard round-trip. **Not run in CI** (hosted runners have no interactive desktop) — skipped, not faked |
| 8 | End-to-end: Linux agent → Windows 11 VM (`docs/WINDOWS11_VM_SETUP.md`) | A real hypervisor host | `WindowsBackend` on Win11 | **REAL Windows 11 VM** | **Not performed yet** — the development sandbox cannot virtualise (see `docs/ENVIRONMENT_REPORT.md`). This remains the acceptance test for “a real Windows 11 VM controllable by the agent”. |

## Running

```bash
# everything that can run on this host (real-Windows tests self-skip on Linux)
python -m unittest discover -s tests -v

# on an interactive Windows desktop only, to also exercise screenshot/clipboard:
#   set ARENA_TEST_INTERACTIVE=1
python -m unittest tests.test_windows_real -v
```

## Latest known local result (2026-12-28, this Linux sandbox)

```
Ran 33 tests in ~3s — OK (skipped=4)
```

29 passed (suites 1–5, including cert-SAN validation/generation and
non-finite/clipboard argument regressions from the 2026-12-28 security
review), 4 skipped (suite 6/7: Windows-only, correctly
skipped rather than simulated). The GitHub Actions **Windows** job runs
the same suite **plus** the real-backend smoke tests (suite 6) — check the
PR's CI runs for that evidence; it still does not replace suite 8.
