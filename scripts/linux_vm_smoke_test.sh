#!/usr/bin/env bash
# Arena Windows Agent -- Linux-side smoke test against a REAL Windows VM.
#
# Run this from the repo root on the Linux client machine. It exercises the
# gateway over mTLS and records outputs under --output-dir. It never prints
# the token. Exit code 0 = every enabled check passed; otherwise the number
# of failed checks (capped at 125).
#
# Environment:
#   ARENA_VM_URL          default https://192.168.56.10:8443
#   ARENA_VM_CA           default certs/ca.crt
#   ARENA_VM_CERT         default certs/client.crt
#   ARENA_VM_KEY          default certs/client.key
#   ARENA_VM_TOKEN_FILE   default certs/token.txt
#   ARENA_VM_EXPECT_REAL=1  fail if the agent reports simulated=true
#                           (always set this for the real-VM acceptance run)
#
# Options:
#   --output-dir DIR      evidence directory (default: ./vm-test-evidence)
#   --skip-screenshot --skip-clipboard
#   --wait-health SECONDS poll /healthz for up to SECONDS (restart/network tests)
set -u

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT" || exit 2

URL="${ARENA_VM_URL:-https://192.168.56.10:8443}"
CA="${ARENA_VM_CA:-$REPO_ROOT/certs/ca.crt}"
CERT="${ARENA_VM_CERT:-$REPO_ROOT/certs/client.crt}"
KEY="${ARENA_VM_KEY:-$REPO_ROOT/certs/client.key}"
TOKEN_FILE="${ARENA_VM_TOKEN_FILE:-$REPO_ROOT/certs/token.txt}"
OUT_DIR="$REPO_ROOT/vm-test-evidence"
DO_SCREENSHOT=1
DO_CLIPBOARD=1
WAIT_HEALTH=0

while [ $# -gt 0 ]; do
  case "$1" in
    --output-dir) OUT_DIR="$2"; shift 2 ;;
    --skip-screenshot) DO_SCREENSHOT=0; shift ;;
    --skip-clipboard) DO_CLIPBOARD=0; shift ;;
    --wait-health) WAIT_HEALTH="$2"; shift 2 ;;
    -h|--help) sed -n '2,25p' "$0"; exit 0 ;;
    *) echo "unknown option: $1" >&2; exit 2 ;;
  esac
done

mkdir -p "$OUT_DIR" || exit 2
PASS=0; FAIL=0
ok()   { PASS=$((PASS+1)); echo "PASS: $1"; }
bad()  { FAIL=$((FAIL+1)); echo "FAIL: $1"; }
info() { echo "INFO: $1"; }

for f in "$CA" "$CERT" "$KEY" "$TOKEN_FILE"; do
  [ -f "$f" ] || { echo "missing required file: $f" >&2; exit 2; }
done
# shellcheck disable=SC2016 -- token value itself is never echoed
export ARENA_AGENT_TOKEN="$(tr -d '\r\n' < "$TOKEN_FILE")"

client() {
  python3 -m windows_agent.client --url "$URL" --ca "$CA" --cert "$CERT" --key "$KEY" "$@"
}

# --- 1. health (optionally waiting for agent/VM/network to come back) -----
deadline=$((SECONDS + WAIT_HEALTH))
attempt=0
until client health >"$OUT_DIR/health.json" 2>"$OUT_DIR/health.err"; do
  attempt=$((attempt+1))
  if [ "$SECONDS" -ge "$deadline" ]; then
    bad "health (last error: $(head -c 300 "$OUT_DIR/health.err"))"
    break
  fi
  info "health attempt $attempt failed; retrying for up to ${WAIT_HEALTH}s..."
  sleep 5
done
if [ -s "$OUT_DIR/health.json" ]; then
  cat "$OUT_DIR/health.json"
  if python3 - "$OUT_DIR/health.json" "${ARENA_VM_EXPECT_REAL:-0}" <<'PY'
import json, sys
data = json.load(open(sys.argv[1], encoding="utf-8"))
expect_real = sys.argv[2] == "1"
simulated = data.get("simulated") is True
backend = data.get("backend")
if simulated:
    if expect_real:
        print("ERROR: agent reports simulated=true but ARENA_VM_EXPECT_REAL=1 (fake backend is NOT a real VM)", file=sys.stderr)
        sys.exit(1)
    print("WARNING: agent reports simulated=true -- this is the FAKE backend, not a real Windows VM.", file=sys.stderr)
if expect_real and backend != "windows":
    print(f"ERROR: expected backend='windows' but got {backend!r}", file=sys.stderr)
    sys.exit(1)
PY
  then
    ok "health"
  else
    bad "health real-backend check failed (see message above)"
  fi
fi

# --- 2. system_info ---------------------------------------------------------
if client info >"$OUT_DIR/system_info.json" 2>"$OUT_DIR/info.err"; then
  ok "system_info"
  cat "$OUT_DIR/system_info.json"
else
  bad "system_info ($(head -c 300 "$OUT_DIR/info.err"))"
fi

# --- 3. list_processes --------------------------------------------------------
if client exec list_processes --json '{"limit": 5}' >"$OUT_DIR/list_processes.json" 2>"$OUT_DIR/processes.err"; then
  ok "list_processes"
else
  bad "list_processes ($(head -c 300 "$OUT_DIR/processes.err"))"
fi

# --- 4. negative test: wrong token must be rejected with HTTP 401 -------------
if ARENA_AGENT_TOKEN="definitely-wrong-token-for-smoke-test" \
     client health >/dev/null 2>"$OUT_DIR/wrong-token.err"; then
  bad "wrong token was ACCEPTED (expected HTTP 401 rejection)"
elif grep -qE "HTTP 401\b" "$OUT_DIR/wrong-token.err"; then
  ok "wrong token rejected with HTTP 401"
else
  bad "wrong token failed, but NOT with HTTP 401 ($(head -c 300 "$OUT_DIR/wrong-token.err"))"
fi

# --- 5. screenshot (real PNG header + dimensions) -----------------------------
if [ "$DO_SCREENSHOT" = "1" ]; then
  if client screenshot "$OUT_DIR/screenshot.png" >"$OUT_DIR/screenshot.log" 2>"$OUT_DIR/screenshot.err" \
     && python3 - "$OUT_DIR/screenshot.png" <<'PY'
import struct, sys
data = open(sys.argv[1], "rb").read(24)
assert data[:8] == b"\x89PNG\r\n\x1a\n", "not a PNG"
w, h = struct.unpack(">II", data[16:24])
assert w > 0 and h > 0, "zero dimensions"
print(f"PNG OK: {w}x{h}")
PY
  then
    ok "screenshot"
    sha256sum "$OUT_DIR/screenshot.png" > "$OUT_DIR/screenshot.sha256" 2>/dev/null || true
  else
    bad "screenshot ($(head -c 300 "$OUT_DIR/screenshot.err"))"
  fi
fi

# --- 6. clipboard round-trip ---------------------------------------------------
if [ "$DO_CLIPBOARD" = "1" ]; then
  MARKER="arena-vm-test-$(date +%s)"
  if client exec clipboard_set --json "{\"text\": \"$MARKER\"}" >"$OUT_DIR/clipboard_set.json" 2>"$OUT_DIR/clipboard.err" \
     && client exec clipboard_get >"$OUT_DIR/clipboard_get.json" 2>>"$OUT_DIR/clipboard.err" \
     && grep -q "$MARKER" "$OUT_DIR/clipboard_get.json"; then
    ok "clipboard round-trip"
  else
    bad "clipboard round-trip ($(head -c 300 "$OUT_DIR/clipboard.err"))"
  fi
fi

echo "---------------------------------------------------------------"
echo "RESULT: $PASS passed, $FAIL failed. Evidence: $OUT_DIR"
[ "$FAIL" -le 125 ] || FAIL=125
exit "$FAIL"
