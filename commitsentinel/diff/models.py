"""Diff schemas."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field


class ChangedFile(BaseModel):
    path: str
    language: str
    old_path: str | None = None
    new_path: str | None = None
    change_type: Literal["added", "modified", "deleted"] = "modified"
    additions: list[str] = Field(default_factory=list)
    deletions: list[str] = Field(default_factory=list)
    added_line_numbers: list[int] = Field(default_factory=list)
    deleted_line_numbers: list[int] = Field(default_factory=list)
    full_new_content: str | None = None

    @property
    def is_python(self) -> bool:
        return self.language == "python"

    @property
    def is_deleted(self) -> bool:
        return self.change_type == "deleted"

    @property
    def exists_after(self) -> bool:
        return not self.is_deleted

    @property
    def has_post_image(self) -> bool:
        return self.exists_after and (self.full_new_content is not None or bool(self.additions))


class DiffContext(BaseModel):
    commit_hash: str | None = None
    commit_message: str | None = None
    changed_files: list[ChangedFile] = Field(default_factory=list)
    total_additions: int = 0
    total_deletions: int = 0
    raw_diff: str = ""
    review_diff: str = ""
    project_root: Path
    source: str = "staged"
    truncated: bool = False
    total_diff_lines: int = 0
    review_diff_lines: int = 0
    warnings: list[str] = Field(default_factory=list)
