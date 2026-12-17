"""Automated evaluation runner measuring specialist evidence recall and conflict surfacing."""

from __future__ import annotations

from pathlib import Path

import httpx
from alembic.config import Config
from fastapi.testclient import TestClient

from alembic import command
from app.core.config import Settings
from app.integrations.ollama.client import OllamaClient
from app.main import create_app
from app.services.model_service import ModelService, OllamaModelProvider
from tests.evaluations.fixtures import EVALUATION_SCENARIOS, score_evaluation_run

BACKEND_DIR = Path(__file__).resolve().parents[2]


def _upgrade(db_url: str) -> None:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(cfg, "head")


def _eval_model_service(cfg: Settings) -> ModelService:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("deterministic evaluation mode", request=request)

    client = OllamaClient(
        base_url=cfg.ollama_base_url,
        model=cfg.ollama_model,
        transport=httpx.MockTransport(handler),
    )
    return ModelService(settings=cfg, provider=OllamaModelProvider(client, cfg.ollama_model))


def test_phase09_curated_evaluation_fixtures_measure_evidence_selection(tmp_path: Path) -> None:
    """Every curated cross-source scenario meets 1.0 evidence recall and conflict rules."""
    for idx, scenario in enumerate(EVALUATION_SCENARIOS):
        db_url = f"sqlite+pysqlite:///{(tmp_path / f'eval_{idx}.db').as_posix()}"
        _upgrade(db_url)
        cfg = Settings(
            app_env="test",
            database_url=db_url,
            data_dir=tmp_path / f"data_{idx}",
        )
        app = create_app(cfg, model_service=_eval_model_service(cfg))
        client = TestClient(app)

        try:
            scenario.setup_fn(client, app)
            res = client.post(
                "/api/v1/workflows/runs",
                json={
                    "user_request": scenario.query,
                    "delegated_agents": scenario.delegated_agents,
                    "stream": False,
                },
            )
            assert res.status_code == 200, f"Scenario '{scenario.name}' failed HTTP check"
            payload = res.json()
            assert payload["status"] == "completed"
            score = score_evaluation_run(scenario, payload)
            assert score.passed, (
                f"Evaluation failed for '{scenario.name}': "
                f"missing={score.missing_prefixes}, disagreement_ok={score.disagreement_ok}"
            )
        finally:
            app.state.agent_workflow_service.dispose()
            app.state.db_manager.dispose()
