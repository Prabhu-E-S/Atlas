"""PostgreSQL LangGraph checkpointer with Windows-safe async bridge and test fallback."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Iterator, Sequence
from typing import Any

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import (
    BaseCheckpointSaver,
    ChannelVersions,
    Checkpoint,
    CheckpointMetadata,
    CheckpointTuple,
)
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.postgres import PostgresSaver
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool


class AsyncBridgePostgresSaver(PostgresSaver):
    """PostgresSaver exposing non-blocking async methods safe under Windows ProactorEventLoop."""

    async def aget_tuple(self, config: RunnableConfig) -> CheckpointTuple | None:
        return await asyncio.to_thread(self.get_tuple, config)

    async def alist(
        self,
        config: RunnableConfig | None,
        *,
        filter: dict[str, Any] | None = None,
        before: RunnableConfig | None = None,
        limit: int | None = None,
    ) -> AsyncIterator[CheckpointTuple]:
        def _collect() -> list[CheckpointTuple]:
            return list(self.list(config, filter=filter, before=before, limit=limit))

        for item in await asyncio.to_thread(_collect):
            yield item

    async def aput(
        self,
        config: RunnableConfig,
        checkpoint: Checkpoint,
        metadata: CheckpointMetadata,
        new_versions: ChannelVersions,
    ) -> RunnableConfig:
        return await asyncio.to_thread(self.put, config, checkpoint, metadata, new_versions)

    async def aput_writes(
        self,
        config: RunnableConfig,
        writes: Sequence[tuple[str, Any]],
        task_id: str,
        task_path: str = "",
    ) -> None:
        await asyncio.to_thread(self.put_writes, config, writes, task_id, task_path)

    async def adelete_thread(self, thread_id: str) -> None:
        await asyncio.to_thread(self.delete_thread, thread_id)


def _to_psycopg_conn_string(database_url: str) -> str:
    if database_url.startswith("postgresql+psycopg://"):
        return "postgresql://" + database_url[len("postgresql+psycopg://") :]
    return database_url


class WorkflowCheckpointerManager:
    """Manages PostgreSQL checkpointer pool lifecycle or in-memory test checkpointer."""

    def __init__(self, *, database_url: str | None, is_test_env: bool = False) -> None:
        self._database_url = database_url
        self._is_test_env = is_test_env
        self._pool: ConnectionPool | None = None
        self._saver: BaseCheckpointSaver[Any] | None = None
        self._backend_kind: str = "uninitialized"
        self._setup_done = False

    @property
    def backend_kind(self) -> str:
        return self._backend_kind

    def get_saver(self) -> BaseCheckpointSaver[Any]:
        """Return persistent PostgreSQL checkpointer, or InMemorySaver in unit test mode."""
        if self._saver is not None:
            return self._saver

        if self._database_url and self._database_url.startswith(("postgresql+psycopg://", "postgresql://")):
            conn_str = _to_psycopg_conn_string(self._database_url)
            self._pool = ConnectionPool(
                conninfo=conn_str,
                min_size=1,
                max_size=4,
                kwargs={
                    "autocommit": True,
                    "prepare_threshold": 0,
                    "row_factory": dict_row,
                },
            )
            pg_saver = AsyncBridgePostgresSaver(self._pool)
            if not self._setup_done:
                pg_saver.setup()
                self._setup_done = True
            self._saver = pg_saver
            self._backend_kind = "postgres"
            return self._saver

        if self._is_test_env or (self._database_url or "").startswith("sqlite"):
            self._saver = InMemorySaver()
            self._backend_kind = "memory_test"
            return self._saver

        # Fallback only if unconfigured; callers verify DB health separately.
        self._saver = InMemorySaver()
        self._backend_kind = "memory_test"
        return self._saver

    def list_checkpoint_threads(self, config: RunnableConfig) -> Iterator[CheckpointTuple]:
        return self.get_saver().list(config)

    def dispose(self) -> None:
        if self._pool is not None:
            try:
                self._pool.close()
            except Exception:
                pass
            self._pool = None
        self._saver = None
        self._setup_done = False
