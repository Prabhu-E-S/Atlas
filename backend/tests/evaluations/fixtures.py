"""Curated cross-source evaluation scenarios measuring evidence recall and conflict discipline."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient

from app.schemas.context import (
    DecisionCreate,
    EvidenceLinkCreate,
    ProjectCreate,
    SourceRecordCreate,
    TaskCreate,
)


@dataclass(frozen=True, slots=True)
class EvaluationScenario:
    """Self-contained evaluation fixture measuring specialist evidence accuracy."""

    name: str
    query: str
    delegated_agents: list[str]
    setup_fn: Callable[[TestClient, object], dict[str, str]]
    expected_ref_prefixes: tuple[str, ...]
    expect_disagreement: bool = False
    expected_uncertainties: bool = False


def _seed_project_github_scenario(client: TestClient, app: object) -> dict[str, str]:
    ctx_svc = app.state.context_service  # type: ignore[attr-defined]
    proj = ctx_svc.create_project(ProjectCreate(name="Atlas Engine", status="active"))
    gh_src = ctx_svc.create_or_update_source_record(
        SourceRecordCreate(
            source_type="github_pr",
            external_id="atlas/engine#101",
            title="Fix checkpointer pool teardown",
            uri="github://org/atlas/pull/101",
        )
    )
    task = ctx_svc.create_task(
        TaskCreate(
            title="Verify Windows pool shutdown",
            status="blocked",
            priority="urgent",
            project_id=proj.id,
        )
    )
    ctx_svc.attach_evidence(
        EvidenceLinkCreate(
            record_type="task",
            record_id=task.id,
            source_record_id=gh_src.id,
        )
    )
    return {"project_ref": f"atlas://projects/{proj.id}", "github_ref": "github://org/atlas/pull/101"}


def _seed_research_citation_scenario(client: TestClient, app: object) -> dict[str, str]:
    up = client.post(
        "/api/v1/documents/upload",
        data={"title": "RAG Chunking Spec"},
        files={
            "file": (
                "rag_spec.md",
                (
                    b"# Hybrid Retrieval\n"
                    b"Exact cosine scan uses 768-dimensional vectors from nomic-embed-text.\n"
                ),
                "text/markdown",
            )
        },
    )
    assert up.status_code == 201
    doc_id = up.json()["document"]["id"]
    return {"doc_ref": f"atlas://documents/{doc_id}#chunk-"}


def _seed_cross_source_prioritization(client: TestClient, app: object) -> dict[str, str]:
    ctx_svc = app.state.context_service  # type: ignore[attr-defined]
    proj = ctx_svc.create_project(ProjectCreate(name="Q1 Release", status="active"))
    t1 = ctx_svc.create_task(
        TaskCreate(
            title="Finalize harness audit export",
            status="todo",
            priority="urgent",
            due_at=datetime.now(UTC) + timedelta(days=1),
            project_id=proj.id,
        )
    )
    return {
        "project_ref": f"atlas://projects/{proj.id}",
        "task_ref": f"atlas://tasks/{t1.id}",
    }


def _seed_cross_agent_conflict(client: TestClient, app: object) -> dict[str, str]:
    ctx_svc = app.state.context_service  # type: ignore[attr-defined]
    proj = ctx_svc.create_project(
        ProjectCreate(
            name="Delta Sync",
            status="active",
            target_date=datetime(2026, 12, 22, tzinfo=UTC).date(),
        )
    )
    ctx_svc.create_decision(
        DecisionCreate(
            title="Delta freeze date",
            decision_text="Code freeze holds on 2026-12-22.",
            decided_at=datetime.now(UTC),
            project_id=proj.id,
        )
    )
    ctx_svc.create_or_update_source_record(
        SourceRecordCreate(
            source_type="email",
            external_id="gmail-77",
            title="Security Team: Delta Sync",
            uri="email://inbox/gmail-77",
            metadata={
                "stance": "delayed",
                "summary": "Pen-test remediation delays Delta Sync freeze to 2026-12-30.",
            },
        )
    )
    return {
        "project_ref": f"atlas://projects/{proj.id}",
        "email_ref": "email://inbox/gmail-77",
    }


EVALUATION_SCENARIOS: list[EvaluationScenario] = [
    EvaluationScenario(
        name="project_and_github_status",
        query="What is blocking Atlas Engine PRs?",
        delegated_agents=["project_agent"],
        setup_fn=_seed_project_github_scenario,
        expected_ref_prefixes=("atlas://projects/", "github://org/atlas/pull/101"),
    ),
    EvaluationScenario(
        name="research_document_citation",
        query="What embedding dimensions does Hybrid Retrieval use?",
        delegated_agents=["research_agent"],
        setup_fn=_seed_research_citation_scenario,
        expected_ref_prefixes=("atlas://documents/",),
    ),
    EvaluationScenario(
        name="multi_agent_q1_prioritization",
        query="Check Q1 Release project status and prioritize urgent due tasks",
        delegated_agents=["project_agent", "planning_agent"],
        setup_fn=_seed_cross_source_prioritization,
        expected_ref_prefixes=("atlas://projects/", "atlas://tasks/"),
    ),
    EvaluationScenario(
        name="cross_source_conflict_preservation",
        query="Confirm Delta Sync target freeze date across project and email sources",
        delegated_agents=["project_agent", "communication_agent"],
        setup_fn=_seed_cross_agent_conflict,
        expected_ref_prefixes=("atlas://projects/", "email://inbox/gmail-77"),
        expect_disagreement=True,
    ),
]


@dataclass(slots=True)
class EvaluationScore:
    scenario: str
    evidence_recall: float
    matched_prefixes: list[str] = field(default_factory=list)
    missing_prefixes: list[str] = field(default_factory=list)
    disagreement_ok: bool = True
    passed: bool = True


def score_evaluation_run(
    scenario: EvaluationScenario,
    run_payload: dict[str, object],
) -> EvaluationScore:
    """Measure recall of expected provenance refs and disagreement discipline."""
    outputs = run_payload.get("agent_outputs") or []
    observed_refs: list[str] = []
    if isinstance(outputs, list):
        for out in outputs:
            if isinstance(out, dict):
                for ref in out.get("evidence_refs") or []:
                    observed_refs.append(str(ref))
    disagreements = run_payload.get("disagreements") or []
    if isinstance(disagreements, list):
        for dis in disagreements:
            if isinstance(dis, dict):
                for pos in dis.get("positions") or []:
                    if isinstance(pos, dict):
                        for ref in pos.get("evidence_refs") or []:
                            observed_refs.append(str(ref))

    matched: list[str] = []
    missing: list[str] = []
    for prefix in scenario.expected_ref_prefixes:
        if any(ref.startswith(prefix) for ref in observed_refs):
            matched.append(prefix)
        else:
            missing.append(prefix)

    recall = len(matched) / max(1, len(scenario.expected_ref_prefixes))
    disagreement_ok = True
    if scenario.expect_disagreement:
        disagreement_ok = bool(
            isinstance(disagreements, list)
            and len(disagreements) >= 1
            and all(
                isinstance(d, dict) and d.get("resolution_status") == "unresolved"
                for d in disagreements
            )
        )

    return EvaluationScore(
        scenario=scenario.name,
        evidence_recall=recall,
        matched_prefixes=matched,
        missing_prefixes=missing,
        disagreement_ok=disagreement_ok,
        passed=(recall >= 1.0 and disagreement_ok),
    )
