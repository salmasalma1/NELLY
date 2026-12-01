"""NELLY shared contracts - tool calls, their results and their verification (owned by the vision package).

The typed argument models per tool live in the tool registry (Noran); here `args` stays a dict so
perception and verification do not depend on the final tool list.
"""
from __future__ import annotations

from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from .perception import SCHEMA_VERSION, GroundingResult, SchemaVersion


class ToolCall(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: SchemaVersion = SCHEMA_VERSION
    call_id: str = Field(default_factory=lambda: uuid4().hex[:12])
    tool: str = Field(min_length=1, description="Tool name from the registry, e.g. 'click_element'")
    args: dict[str, Any] = Field(default_factory=dict)
    target_element_id: str | None = Field(None, pattern=r"^e\d+$")
    # --- 0.3
    irreversible: bool = Field(False, description="Set by the planner / safety policy: never auto-retried")
    sensitive: bool = Field(False, description="args hold private values (passwords, ...): never logged or stored")


class ActionResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: SchemaVersion = SCHEMA_VERSION
    call_id: str
    status: Literal["ok", "error", "skipped", "blocked"]
    before_id: str | None = Field(None, description="screenshot_id before the action")
    after_id: str | None = Field(None, description="screenshot_id after the action")
    error: str | None = None
    # --- 0.3
    tool: str | None = None
    target_element_id: str | None = Field(None, pattern=r"^e\d+$")
    screen_point: tuple[int, int] | None = Field(
        None, description="Where the pointer action went, virtual-desktop physical pixels")
    coordinate_frame: Literal["virtual_desktop_physical"] = "virtual_desktop_physical"


CheckStatus = Literal["pass", "fail", "unknown"]
FailureCategory = Literal["execution_error", "no_change", "wrong_state", "target_not_found",
                          "target_ambiguous", "stale_target", "unknown"]


class CheckEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid")

    check: str
    status: CheckStatus
    detail: str = Field("", description="Human-readable evidence; private values are redacted")
    strong: bool = Field(description="Semantic evidence (text / window) rather than a pixel diff")


class RecoveryInfo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["none", "retry", "ask_user", "request_approval", "abort"] = "none"
    reason: str = ""
    retry_allowed: bool = False
    retries_used: int = Field(0, ge=0)
    regrounded: GroundingResult | None = None


class VerificationResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: SchemaVersion = SCHEMA_VERSION
    call_id: str
    status: Literal["success", "failure", "uncertain", "skipped"]
    before_id: str | None = None
    after_id: str | None = None
    checks: list[CheckEvidence] = Field(default_factory=list)
    attempts: int = Field(1, ge=0)
    reperceived: bool = False
    failure_category: FailureCategory | None = None
    recovery: RecoveryInfo = Field(default_factory=RecoveryInfo)
    timings_ms: dict[str, float] = Field(default_factory=dict)
