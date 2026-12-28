"""Server configuration (built from CLI/env in __main__)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, Optional

from .backends import DEFAULT_ALLOWED_APPS
from .security import hash_token


@dataclass
class AgentConfig:
    host: str = "127.0.0.1"
    port: int = 8443
    cert_file: str = ""
    key_file: str = ""
    client_ca_file: str = ""
    token_hash: str = ""
    backend_name: str = "auto"
    scripts_dir: str = "allowed_scripts"
    allowed_apps: Dict[str, str] = field(default_factory=lambda: dict(DEFAULT_ALLOWED_APPS))
    allow_arbitrary_powershell: bool = False
    audit_log: Optional[str] = None
    rate_limit: int = 120

    @classmethod
    def from_token(cls, token: str, **kwargs) -> "AgentConfig":
        """Build a config, storing only the token hash (never the raw token)."""
        cfg = cls(token_hash=hash_token(token), **kwargs)
        return cfg
