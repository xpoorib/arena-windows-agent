# Architecture

```
┌──────────────────────────── Linux agent host ────────────────────────────┐
│  windows_agent.client.WindowsAgentClient  (or the CLI)                   │
│  holds: client.crt/client.key, ca.crt, ARENA_AGENT_TOKEN                 │
└───────────────┬───────────────────────────────────────────────────────────┘
                │  HTTPS + mTLS (client cert REQUIRED) + Bearer token
                │  TLS ≥ 1.2, cert verified against our CA, rate limited,
                │  every request audit-logged (no secrets logged)
┌───────────────▼──────────────── Windows host / Windows 11 VM ───────────┐
│  python -m windows_agent        (interactive user session!)              │
│  ┌──────────────────────────────────────────────────────────────────┐   │
│  │ server.py  auth → validate → dispatch → JSON                      │   │
│  │ backends.WindowsBackend                                           │   │
│  │   system_info / list_processes  via PowerShell + CIM (no WMIC)    │   │
│  │   screenshot / clipboard          interactive desktop only        │   │
│  │   open_app                        allowlisted .exe paths only     │   │
│  │   run_script <name>.ps1           files inside allowed_scripts/   │   │
│  │   run_powershell                  DISABLED unless operator opts in│   │
│  └──────────────────────────────────────────────────────────────────┘   │
└─────────────────────────────────────────────────────────────────────────┘
```

Design points:

* **Stdlib-only, no pip installs on the Windows host.** Python ≥3.10 is the
  only runtime dependency (plus `openssl` binaries only for cert generation).
* **Backend abstraction.** `BaseBackend` defines the action set;
  `WindowsBackend` implements it against a real Windows OS;
  `FakeBackend` implements it in-memory for Linux protocol tests and marks
  every response `simulated: true`.
* **Allowlist, not a shell.** The wire API accepts an action name from a
  fixed registry plus a small validated JSON argument object. There is no
  endpoint that takes a free-form command line (unless the operator
  explicitly starts the agent with `--allow-arbitrary-powershell`).
* **Interactive session requirement.** Screenshot and clipboard operate on
  the logged-on desktop. A Windows *service* running in Session 0 has no
  desktop, so the supported deployment is a per-user Scheduled Task /
  startup launcher in the interactive session (see
  `scripts/setup-windows.ps1`). System-info/process actions also work
  from a service, but one deployment mode is kept for simplicity.
* **Restartability.** Nothing is stateful except the optional in-memory
  fake clipboard; the agent can be restarted freely. Installing/updating
  = copy the repo, restart.
