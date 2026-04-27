"""Durable LangGraph checkpoint and run metadata helpers."""

from __future__ import annotations

from collections import defaultdict
from contextlib import ExitStack
from datetime import UTC, datetime
import json
from pathlib import Path
import threading
from typing import Any, Literal

from pydantic import BaseModel, Field

from commitsentinel.errors import ConfigurationError, EngineUnavailableError

try:  # pragma: no cover - import failure is exercised through engine availability paths.
    from langgraph.checkpoint.base import BaseCheckpointSaver
    from langgraph.checkpoint.memory import InMemorySaver, PersistentDict
except ImportError:  # pragma: no cover - import failure is exercised through engine availability paths.
    BaseCheckpointSaver = object  # type: ignore[assignment]
    InMemorySaver = object  # type: ignore[assignment]
    PersistentDict = None  # type: ignore[assignment]


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


class LangGraphRunRecord(BaseModel):
    run_id: str
    thread_id: str
    engine: Literal["langgraph"] = "langgraph"
    project_root: str
    interactive: bool
    status: Literal["running", "interrupted", "completed", "failed"]
    created_at: str = Field(default_factory=_utc_now)
    updated_at: str = Field(default_factory=_utc_now)
    latest_interrupt: dict[str, Any] | None = None
    last_error: str | None = None


class DurableInMemorySaver(InMemorySaver):
    """File-backed variant of LangGraph's memory saver."""

    def __init__(self, directory: Path) -> None:
        if PersistentDict is None:  # pragma: no cover - exercised only when runtime is broken.
            raise EngineUnavailableError("langgraph is required for durable checkpoint support.")
        BaseCheckpointSaver.__init__(self)
        self.directory = directory
        self.directory.mkdir(parents=True, exist_ok=True)

        self.storage = PersistentDict(lambda: defaultdict(dict), filename=str(self.directory / "storage.pkl"))
        self.writes = PersistentDict(dict, filename=str(self.directory / "writes.pkl"))
        self.blobs = PersistentDict(filename=str(self.directory / "blobs.pkl"))
        self.stack = ExitStack()
        self._io_lock = threading.RLock()

        for store in (self.storage, self.writes, self.blobs):
            file_path = Path(store.filename)
            if file_path.exists():
                store.load()
            self.stack.enter_context(store)

    def __enter__(self) -> "DurableInMemorySaver":
        self.stack.__enter__()
        return self

    def __exit__(self, exc_type, exc_value, traceback) -> bool | None:
        return self.stack.__exit__(exc_type, exc_value, traceback)

    async def __aenter__(self) -> "DurableInMemorySaver":
        self.stack.__enter__()
        return self

    async def __aexit__(self, exc_type, exc_value, traceback) -> bool | None:
        return self.stack.__exit__(exc_type, exc_value, traceback)

    def _sync(self) -> None:
        self.storage.sync()
        self.writes.sync()
        self.blobs.sync()

    def put(self, config, checkpoint, metadata, new_versions):
        with self._io_lock:
            result = super().put(config, checkpoint, metadata, new_versions)
            self._sync()
            return result

    def put_writes(self, config, writes, task_id, task_path: str = "") -> None:
        with self._io_lock:
            super().put_writes(config, writes, task_id, task_path)
            self._sync()

    def delete_thread(self, thread_id: str) -> None:
        with self._io_lock:
            super().delete_thread(thread_id)
            self._sync()


class LangGraphRunStore:
    def __init__(self, project_root: Path) -> None:
        self.project_root = project_root.resolve()
        self.base_dir = self.project_root / ".commitsentinel" / "langgraph-runs"

    def run_dir(self, run_id: str) -> Path:
        return self.base_dir / run_id

    def metadata_path(self, run_id: str) -> Path:
        return self.run_dir(run_id) / "metadata.json"

    def checkpoint_dir(self, run_id: str) -> Path:
        return self.run_dir(run_id) / "checkpoint"

    def run_exists(self, run_id: str) -> bool:
        run_dir = self.run_dir(run_id)
        return run_dir.exists() and any(run_dir.iterdir())

    def build_checkpointer(self, run_id: str):
        saver = DurableInMemorySaver(self.checkpoint_dir(run_id))
        return saver

    def create_run(self, *, run_id: str, interactive: bool) -> LangGraphRunRecord:
        if self.run_exists(run_id):
            raise ConfigurationError(
                f"LangGraph run `{run_id}` already exists under {self.base_dir}; use `commitsentinel resume {run_id}` instead."
            )
        record = LangGraphRunRecord(
            run_id=run_id,
            thread_id=run_id,
            project_root=str(self.project_root),
            interactive=interactive,
            status="running",
        )
        self.save_record(record)
        return record

    def load_run(self, run_id: str) -> LangGraphRunRecord:
        path = self.metadata_path(run_id)
        if not path.exists():
            raise ConfigurationError(
                f"LangGraph run `{run_id}` was not found under {self.base_dir}. "
                "Pass the same `--project-root` that was used for the original review."
            )
        try:
            return LangGraphRunRecord.model_validate_json(path.read_text())
        except OSError as exc:
            raise ConfigurationError(f"Failed to read LangGraph run metadata: {path}") from exc

    def save_record(self, record: LangGraphRunRecord) -> None:
        path = self.metadata_path(record.run_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = record.model_dump(mode="json")
        payload["updated_at"] = _utc_now()
        temp_path = path.with_suffix(".tmp")
        temp_path.write_text(json.dumps(payload, indent=2, sort_keys=True))
        temp_path.replace(path)

    def update_run(
        self,
        run_id: str,
        *,
        status: Literal["running", "interrupted", "completed", "failed"],
        interactive: bool | None = None,
        latest_interrupt: dict[str, Any] | None = None,
        last_error: str | None = None,
    ) -> LangGraphRunRecord:
        record = self.load_run(run_id)
        updated = record.model_copy(
            update={
                "interactive": interactive if interactive is not None else record.interactive,
                "status": status,
                "latest_interrupt": latest_interrupt,
                "last_error": last_error,
            }
        )
        self.save_record(updated)
        return updated
