# Security model

## Threat model

Who are we defending against?

* Anyone else on the network who can reach the agent port.
* A stolen / guessed bearer token, or a rogue client certificate.
* A malicious or compromised Linux-side caller abusing the agent beyond
  its intended actions.
* Accidental misuse: an agent issuing destructive commands by mistake.

The Windows host is *the thing being controlled* — whoever passes all
checks below effectively operates that desktop session. Treat the
credentials accordingly.

## Defences (all on by default)

| Layer | Mechanism |
|---|---|
| Transport encryption + peer identity | TLS ≥1.2 with **mutual** certificates from a private CA (`ssl.CERT_REQUIRED`); unknown client certs cannot even complete the handshake. The server certificate's SANs must include the VM IP/hostname clients connect to (`--server-san`, strictly validated against ext-file injection); private-key files get restrictive permissions at generation time where the OS supports it |
| Second factor | Bearer token inside TLS; server stores only its SHA-256 hash and compares in constant time (`hmac.compare_digest`) |
| Authorisation | Fixed action registry; app launches restricted to an allowlist of exe paths; scripts restricted to basenames inside `allowed_scripts/` (path traversal rejected) |
| Arbitrary code | `run_powershell` **disabled by default**; enabling it requires the explicit server-side flag `--allow-arbitrary-powershell` and is loudly logged |
| Input validation | Action-name regex, JSON args size/type/depth limits, per-action argument checks (e.g. clipboard text ≤ 10k chars, process limit clamped), request body ≤ 32 KB |
| Abuse resistance | Per-client sliding-window rate limit (default 120 req/min), applied immediately after the TLS handshake (keyed by client-cert CN + source IP) and **before** token verification — so repeated bad-token guesses are throttled too, not just authenticated callers. Expired limiter entries are pruned periodically |
| Auditability | Append-only JSONL audit log: timestamp, client certificate CN, action, ok/fail. **Tokens and cert contents are never logged** |
| Output safety | Command output truncated to 64 KB; errors to clients are generic (details stay in server logs) |
| Network exposure | Default bind is loopback. Binding to a LAN/VM address logs a warning; the setup script's firewall rule (if used) restricts the port to the single agent IP on the Private profile |
| Secrets hygiene | `token.txt`, `*.key`, `*.crt` are git-ignored; cert generation writes the token with restrictive permissions where supported |

## Operational rules

1. **Network:** prefer a host-only / internal VM network segment containing
   only the agent host and the Windows VM. Never port-forward this agent to
   the public internet.
2. **CA key:** `ca.key` stays offline (e.g. on the Linux agent host, backed
   up encrypted). Anyone with it can mint client certs.
3. **Rotation:** re-run `generate_certs.py --force`, redistribute, restart
   both sides. There is no CRL/OCSP — rotation *is* revocation here.
4. **Least privilege:** run the agent as the normal interactive desktop
   user, not as Administrator/SYSTEM, unless an action truly needs it.
5. **Snapshots:** take a clean VM snapshot after setup; roll back instead
   of debugging a dirty guest.
6. **Screenshot/clipboard privacy:** these actions expose whatever is on
   screen / in the clipboard. They exist because the agent needs them;
   don't leave the agent running on a desktop with secrets on screen.
7. **`-ExecutionPolicy Bypass`** is passed per-invocation for the agent's
   own PowerShell calls (it does not change machine policy). The registered
   scripts directory is therefore as sensitive as the agent itself — only
   trusted `.ps1` files belong there.

## Known limitations

* No per-action fine-grained client authorisation (any valid client cert +
  token can call any enabled action). Add per-action scopes if multiple
  untrusted clients ever need access.
* No CRL/OCSP (see rotation above).
* Token is a bearer credential; TLS + mTLS in front of it is the real
  protection. Losing both a client key *and* the token = full guest control.
