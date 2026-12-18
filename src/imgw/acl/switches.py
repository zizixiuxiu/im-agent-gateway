from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field


class CapabilitySwitches(BaseModel):
    """Per-user toggleable capability switches (no rigid role explosion)."""

    display_name: str = ""
    allow_catalog: bool = True
    allow_kb: bool = True
    allow_sql_agent: bool = False
    allow_ops: bool = False
    allow_finance: bool = False

    def allowed_agent_domains(self) -> list[str]:
        """Translate boolean switches into downstream OntoSQL domain allowlist."""
        if not self.allow_sql_agent:
            return []
        domains = ["orders", "catalog"]
        if self.allow_ops:
            domains.append("workshop")
        if self.allow_finance:
            domains.append("finance")
        return domains


class _ACLFileSchema(BaseModel):
    version: str = "1.0"
    default_switches: CapabilitySwitches = Field(default_factory=CapabilitySwitches)
    user_overrides: dict[str, CapabilitySwitches] = Field(default_factory=dict)


class ACLPolicyStore:
    """Thread-safe declarative YAML capability switch registry with live runtime updates."""

    def __init__(
        self,
        default_switches: CapabilitySwitches | None = None,
        user_overrides: dict[str, CapabilitySwitches] | None = None,
    ) -> None:
        self._lock = threading.RLock()
        self._default = default_switches or CapabilitySwitches()
        self._overrides: dict[str, CapabilitySwitches] = dict(user_overrides or {})

    @classmethod
    def from_yaml(cls, path: Path | str) -> ACLPolicyStore:
        raw = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
        parsed = _ACLFileSchema.model_validate(raw or {})
        return cls(
            default_switches=parsed.default_switches,
            user_overrides=parsed.user_overrides,
        )

    def resolve(self, sender_id: str) -> CapabilitySwitches:
        with self._lock:
            override = self._overrides.get(sender_id)
            if override is not None:
                return override.model_copy()
            return self._default.model_copy()

    def set_user_switches(self, sender_id: str, switches: CapabilitySwitches) -> CapabilitySwitches:
        with self._lock:
            self._overrides[sender_id] = switches.model_copy()
            return self._overrides[sender_id].model_copy()

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "default_switches": self._default.model_dump(),
                "user_overrides": {k: v.model_dump() for k, v in sorted(self._overrides.items())},
            }
