"""Regression tests for Uvicorn access log formatting."""

import io
import logging
import os
import subprocess
import sys
from pathlib import Path

from uvicorn.logging import AccessFormatter

from app.core.logging import configure_logging
from app.main import _configure_access_log_format


def test_uvicorn_access_log_formats_after_message_is_rendered(monkeypatch) -> None:
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(AccessFormatter())
    access_logger = logging.getLogger("uvicorn.access")
    monkeypatch.setattr(access_logger, "handlers", [handler])
    monkeypatch.setattr(access_logger, "filters", [])
    monkeypatch.setattr(access_logger, "propagate", False)
    monkeypatch.setattr(access_logger, "level", logging.INFO)
    monkeypatch.setattr(access_logger, "disabled", False)

    configure_logging(app_env="test")
    _configure_access_log_format()
    access_logger.info(
        '%s - "%s %s HTTP/%s" %d', "127.0.0.1:1234", "GET", "/health/live", "1.1", 200
    )

    assert '127.0.0.1:1234 - "GET /health/live HTTP/1.1" 200' in stream.getvalue()


def test_uvicorn_startup_configures_access_logging(tmp_path: Path) -> None:
    script = """
import logging
import uvicorn

config = uvicorn.Config("app.main:app")
config.load()
logging.getLogger("uvicorn.access").info(
    '%s - "%s %s HTTP/%s" %d', "127.0.0.1:1234", "GET", "/health/live", "1.1", 200
)
"""
    env = os.environ.copy()
    env.update(
        APP_ENV="test",
        DATABASE_URL=f"sqlite+pysqlite:///{(tmp_path / 'logging.db').as_posix()}",
        DATA_DIR=str(tmp_path),
        SCHEDULER_ENABLED="false",
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        cwd=Path(__file__).resolve().parents[1],
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        check=True,
    )
    output = result.stdout + result.stderr
    assert '127.0.0.1:1234 - "GET /health/live HTTP/1.1" 200' in output
    assert "--- Logging error ---" not in output
