"""Registry of Phase 09 specialized ATLAS agents."""

from __future__ import annotations

from app.agents.base import (
    AgentDisagreement,
    AgentFinding,
    AgentSpec,
    AgentTaskInput,
    AgentToolInvocation,
    ProposedAction,
    SpecializedAgentRunner,
    StructuredAgentOutput,
)
from app.agents.communication import COMMUNICATION_AGENT_SPEC
from app.agents.planning import PLANNING_AGENT_SPEC
from app.agents.project import PROJECT_AGENT_SPEC
from app.agents.research import RESEARCH_AGENT_SPEC


class AgentRegistry:
    """Frozen role registry enforcing narrow, non-overlapping specialist definitions."""

    def __init__(self, specs: dict[str, AgentSpec]) -> None:
        self._specs = dict(specs)

    def get(self, name: str) -> AgentSpec | None:
        return self._specs.get(name)

    def names(self) -> tuple[str, ...]:
        return tuple(self._specs.keys())

    def list_specs(self) -> list[AgentSpec]:
        return list(self._specs.values())


def build_default_agent_registry() -> AgentRegistry:
    """Construct the frozen Phase 09 specialized agent registry."""
    specs = {
        PROJECT_AGENT_SPEC.name: PROJECT_AGENT_SPEC,
        RESEARCH_AGENT_SPEC.name: RESEARCH_AGENT_SPEC,
        PLANNING_AGENT_SPEC.name: PLANNING_AGENT_SPEC,
        COMMUNICATION_AGENT_SPEC.name: COMMUNICATION_AGENT_SPEC,
    }
    return AgentRegistry(specs)


__all__ = [
    "COMMUNICATION_AGENT_SPEC",
    "PLANNING_AGENT_SPEC",
    "PROJECT_AGENT_SPEC",
    "RESEARCH_AGENT_SPEC",
    "AgentDisagreement",
    "AgentFinding",
    "AgentRegistry",
    "AgentSpec",
    "AgentTaskInput",
    "AgentToolInvocation",
    "ProposedAction",
    "SpecializedAgentRunner",
    "StructuredAgentOutput",
    "build_default_agent_registry",
]
