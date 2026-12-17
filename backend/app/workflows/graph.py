"""LangGraph StateGraph builder wiring ATLAS nodes, supervisor delegation, and checkpoints."""

from __future__ import annotations

from typing import Literal

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from app.workflows.nodes import WorkflowDependencies
from app.workflows.nodes.compose import (
    compose_response_node,
    handle_failure_node,
    persist_result_node,
)
from app.workflows.nodes.execution import (
    execute_approved_action_node,
    prepare_approval_node,
    run_read_tool_node,
    wait_for_approval_node,
)
from app.workflows.nodes.intake import (
    classify_request_node,
    load_context_node,
    load_conversation_node,
    plan_node,
)
from app.workflows.state import AgentWorkflowState
from app.workflows.supervisor import (
    aggregate_results_node,
    route_after_supervisor_step,
    supervisor_step_node,
)


def route_after_plan(
    state: AgentWorkflowState,
    deps: WorkflowDependencies,
) -> Literal[
    "run_read_tool",
    "prepare_approval",
    "supervisor_step",
    "compose_response",
    "handle_failure",
]:
    """Determine workflow edge without bypassing harness security boundaries."""
    if state.get("error_code") or int(state.get("step_count", 0)) >= int(
        state.get("max_steps", deps.settings.workflow_max_steps)
    ):
        return "handle_failure"

    tool_name = state.get("requested_tool_name")
    if tool_name:
        tool = deps.tool_registry.get(tool_name)
        if tool is None or tool.permission_class == "read_only":
            return "run_read_tool"
        return "prepare_approval"

    delegated = list(state.get("delegated_agents") or [])
    if delegated:
        return "supervisor_step"

    return "compose_response"


def route_after_prepare_approval(
    state: AgentWorkflowState,
) -> Literal["wait_for_approval", "compose_response"]:
    """Interrupt for approval only when harness emitted a pending approval ID."""
    if state.get("pending_approval_id") and not state.get("error_code"):
        return "wait_for_approval"
    return "compose_response"


def route_after_approval(
    state: AgentWorkflowState,
) -> Literal["execute_approved_action", "compose_response"]:
    """Route post-interrupt decision toward execution only on explicit approval."""
    if state.get("approval_decision") == "approved" and not state.get("error_code"):
        return "execute_approved_action"
    return "compose_response"


def build_atlas_workflow_graph(
    *,
    deps: WorkflowDependencies,
    checkpointer: BaseCheckpointSaver[object],
) -> CompiledStateGraph[AgentWorkflowState, None, AgentWorkflowState, AgentWorkflowState]:
    """Build and compile the ATLAS StateGraph with sequential supervisor delegation."""
    builder: StateGraph[AgentWorkflowState] = StateGraph(AgentWorkflowState)

    async def load_conversation(state: AgentWorkflowState):
        return await load_conversation_node(state, deps)

    async def classify_request(state: AgentWorkflowState):
        return await classify_request_node(state, deps)

    async def load_context(state: AgentWorkflowState):
        return await load_context_node(state, deps)

    async def plan(state: AgentWorkflowState):
        return await plan_node(state, deps)

    async def supervisor_step(state: AgentWorkflowState):
        return await supervisor_step_node(state, deps)

    async def aggregate_results(state: AgentWorkflowState):
        return await aggregate_results_node(state, deps)

    async def run_read_tool(state: AgentWorkflowState):
        return await run_read_tool_node(state, deps)

    async def prepare_approval(state: AgentWorkflowState):
        return await prepare_approval_node(state, deps)

    async def wait_for_approval(state: AgentWorkflowState):
        return await wait_for_approval_node(state, deps)

    async def execute_approved_action(state: AgentWorkflowState):
        return await execute_approved_action_node(state, deps)

    async def compose_response(state: AgentWorkflowState):
        return await compose_response_node(state, deps)

    async def handle_failure(state: AgentWorkflowState):
        return await handle_failure_node(state, deps)

    async def persist_result(state: AgentWorkflowState):
        return await persist_result_node(state, deps)

    builder.add_node("load_conversation", load_conversation)
    builder.add_node("classify_request", classify_request)
    builder.add_node("load_context", load_context)
    builder.add_node("plan", plan)
    builder.add_node("supervisor_step", supervisor_step)
    builder.add_node("aggregate_results", aggregate_results)
    builder.add_node("run_read_tool", run_read_tool)
    builder.add_node("prepare_approval", prepare_approval)
    builder.add_node("wait_for_approval", wait_for_approval)
    builder.add_node("execute_approved_action", execute_approved_action)
    builder.add_node("compose_response", compose_response)
    builder.add_node("handle_failure", handle_failure)
    builder.add_node("persist_result", persist_result)

    builder.add_edge(START, "load_conversation")
    builder.add_edge("load_conversation", "classify_request")
    builder.add_edge("classify_request", "load_context")
    builder.add_edge("load_context", "plan")

    builder.add_conditional_edges(
        "plan",
        lambda st: route_after_plan(st, deps),
        {
            "run_read_tool": "run_read_tool",
            "prepare_approval": "prepare_approval",
            "supervisor_step": "supervisor_step",
            "compose_response": "compose_response",
            "handle_failure": "handle_failure",
        },
    )

    builder.add_conditional_edges(
        "supervisor_step",
        lambda st: route_after_supervisor_step(st, deps),
        {
            "supervisor_step": "supervisor_step",
            "aggregate_results": "aggregate_results",
            "handle_failure": "handle_failure",
        },
    )
    builder.add_edge("aggregate_results", "compose_response")

    builder.add_edge("run_read_tool", "compose_response")
    builder.add_conditional_edges(
        "prepare_approval",
        route_after_prepare_approval,
        {
            "wait_for_approval": "wait_for_approval",
            "compose_response": "compose_response",
        },
    )
    builder.add_conditional_edges(
        "wait_for_approval",
        route_after_approval,
        {
            "execute_approved_action": "execute_approved_action",
            "compose_response": "compose_response",
        },
    )
    builder.add_edge("execute_approved_action", "compose_response")
    builder.add_edge("compose_response", "persist_result")
    builder.add_edge("handle_failure", "persist_result")
    builder.add_edge("persist_result", END)

    return builder.compile(checkpointer=checkpointer)
