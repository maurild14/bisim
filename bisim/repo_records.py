"""Versioned private evidence. JSON Schema exports are generated from these same models."""

from typing import Literal

from pydantic import Field, JsonValue

from .repo_profile import Environment, Hash, Name, Record


class Runtime(Record):
    schema_id: Literal["environment/v1"] = Field(alias="schema")
    release: Hash
    observer: str | None
    profile: Environment
    platform: Literal["linux"]
    isolation: Literal["runsc", "desktop"]
    reset: Literal["fresh"]


class Attempt(Record):
    schema_id: Literal["attempt/v1"] = Field(alias="schema")
    id: str
    workspace: str
    state: Literal["authorized", "submitted", "rejected"]
    scope: Hash
    base: Hash | None
    client: Literal["cli", "codex", "claude", "mcp"]
    parent: str | None
    deadline: int
    candidate: Hash | None = None
    receipt: Hash | None = None
    paths: list[str] = Field(default_factory=list)


class Observation(Record):
    schema_id: Literal["observation/v3"] = Field(alias="schema")
    run: str
    side: Literal["R1", "R2", "T", "M"]
    case: Name
    generation: str | None = None
    reset: str | None = None
    artifact: Hash | None = None
    facts: dict[Name, dict[str, JsonValue]] = Field(default_factory=dict)
    gaps: list[str]
    journal: dict[str, JsonValue] | None = None


class Coverage(Record):
    complete: bool
    gaps: list[dict[str, JsonValue]]
    selected: list[Name]
    unverified: list[str]
    inventory_gaps: list[str]
    exclusions: dict[str, str]
    components: dict[Name, Literal["migrate", "retain", "replace", "retire", "blocked"]]
    component_operations: dict[Name, list[Name]]
    retirement_reasons: dict[Name, str]


class Decision(Record):
    schema_id: Literal["decision/v3"] = Field(alias="schema")
    id: str
    workspace: str
    state: Literal["review"]
    verdict: Literal["pass", "regression", "inconclusive"]
    reason: str
    scope: Hash
    pins: dict[Literal["source", "target"], Hash]
    project_verified: bool
    parent: str | None
    case: Name | None
    delivery: str | None
    reduction: dict[str, JsonValue] | None
    evidence: Hash
    digest: Hash
    next: str
    first_difference: dict[str, JsonValue] | None
    violations: list[dict[str, JsonValue]]
    checks: list[dict[str, JsonValue]]
    coverage: Coverage


class Delivery(Record):
    schema_id: Literal["delivery/v1"] = Field(alias="schema")
    id: str
    workspace: str
    state: Literal["exported"]
    scope: Hash
    digest: Hash
    run: str
    coverage: Coverage
    next: str
    environment: Runtime
    notices: list[str]
    distribution: Literal["review_required"]
