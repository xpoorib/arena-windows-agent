"""Arena Windows Agent Gateway.

A small, stdlib-only gateway that lets a trusted Linux agent control a
real Windows machine (physical PC or Windows 11 VM) over mTLS.

Security defaults are deliberately conservative:

* mTLS (client certificate required) *and* a bearer token are required.
* Only allowlisted, registered actions can be executed.
* Arbitrary PowerShell is disabled unless explicitly enabled by the operator.
* Every request is audit-logged (without secrets).
"""

__version__ = "0.1.0"
__all__ = ["__version__"]
