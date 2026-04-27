"""Git diff ingestion and normalization."""

from __future__ import annotations

import re
from pathlib import Path

from commitsentinel.diff.models import ChangedFile, DiffContext
from commitsentinel.errors import DiffSourceError
from commitsentinel.subprocess_utils import run_command

DIFF_HEADER_RE = re.compile(r"^diff --git a/(.+) b/(.+)$")
HUNK_RE = re.compile(r"^@@ -(?P<old>\d+)(?:,\d+)? \+(?P<new>\d+)(?:,\d+)? @@")


def detect_language(path: str) -> str:
    if path.endswith(".py"):
        return "python"
    if path.endswith((".yml", ".yaml")):
        return "yaml"
    if path.endswith(".md"):
        return "markdown"
    if path.endswith(".json"):
        return "json"
    return "text"


def _load_git_diff(project_root: Path, *, staged: bool, commit: str | None) -> tuple[str, str | None, str | None]:
    if staged:
        result = run_command(["git", "diff", "--staged"], cwd=project_root, check=True)
        return result.stdout, None, None

    if commit is None:
        raise DiffSourceError("A commit hash is required when staged=False")

    diff_result = run_command(["git", "show", "--format=", commit], cwd=project_root, check=True)
    message_result = run_command(["git", "show", "-s", "--format=%s", commit], cwd=project_root, check=True)
    return diff_result.stdout, commit, message_result.stdout.strip()


def _truncate_diff(
    raw_diff: str,
    *,
    max_diff_lines: int,
    source: str,
) -> tuple[str, bool, int, int, list[str]]:
    lines = raw_diff.splitlines()
    total_lines = len(lines)
    if len(lines) <= max_diff_lines:
        return raw_diff, False, total_lines, total_lines, []

    retained_lines = max_diff_lines
    omitted_lines = total_lines - retained_lines
    rerun_hint = f"Re-run with `--max-diff-lines {total_lines}`"
    if source == "staged":
        rerun_hint += " for a fuller staged self-review"
    rerun_hint += " or raise `review.max_diff_lines` in config."
    warning = (
        f"Diff exceeded review.max_diff_lines={max_diff_lines} "
        f"(source={source}, total_lines={total_lines}, retained_lines={retained_lines}, omitted_lines={omitted_lines}). "
        "Local analyzers still received the full diff, but LLM-facing prompt context used only the retained prefix. "
        f"{rerun_hint}"
    )
    return "\n".join(lines[:retained_lines]), True, total_lines, retained_lines, [warning]


def _read_new_content(project_root: Path, path: str | None) -> str | None:
    if not path:
        return None
    candidate = project_root / path
    if not candidate.exists() or not candidate.is_file():
        return None
    try:
        return candidate.read_text()
    except (OSError, UnicodeDecodeError):
        return None


def parse_diff_text(
    raw_diff: str,
    *,
    project_root: Path,
    source: str,
    max_diff_lines: int,
    commit_hash: str | None = None,
    commit_message: str | None = None,
) -> DiffContext:
    review_diff, truncated, total_diff_lines, review_diff_lines, warnings = _truncate_diff(
        raw_diff,
        max_diff_lines=max_diff_lines,
        source=source,
    )

    changed_files: list[ChangedFile] = []
    current_file: ChangedFile | None = None
    old_line = 0
    new_line = 0

    for raw_line in raw_diff.splitlines():
        header_match = DIFF_HEADER_RE.match(raw_line)
        if header_match:
            old_path = header_match.group(1)
            new_path = header_match.group(2)
            current_file = ChangedFile(
                path=new_path,
                old_path=old_path,
                new_path=new_path,
                language=detect_language(new_path),
            )
            changed_files.append(current_file)
            continue

        if current_file is None:
            continue

        hunk_match = HUNK_RE.match(raw_line)
        if hunk_match:
            old_line = int(hunk_match.group("old"))
            new_line = int(hunk_match.group("new"))
            continue

        if raw_line.startswith("--- "):
            marker = raw_line[4:]
            if marker == "/dev/null":
                current_file.change_type = "added"
                current_file.old_path = None
            elif marker.startswith("a/"):
                current_file.old_path = marker[2:]
            continue

        if raw_line.startswith("+++ "):
            marker = raw_line[4:]
            if marker == "/dev/null":
                current_file.change_type = "deleted"
                current_file.new_path = None
                current_file.path = current_file.old_path or current_file.path
            elif marker.startswith("b/"):
                current_file.new_path = marker[2:]
                if current_file.change_type != "deleted":
                    current_file.path = current_file.new_path
            continue

        if raw_line.startswith("+"):
            current_file.additions.append(raw_line[1:])
            current_file.added_line_numbers.append(new_line)
            new_line += 1
            continue

        if raw_line.startswith("-"):
            current_file.deletions.append(raw_line[1:])
            current_file.deleted_line_numbers.append(old_line)
            old_line += 1
            continue

        if raw_line.startswith(" "):
            old_line += 1
            new_line += 1

    for changed_file in changed_files:
        if changed_file.exists_after:
            changed_file.full_new_content = _read_new_content(project_root, changed_file.new_path or changed_file.path)

    return DiffContext(
        commit_hash=commit_hash,
        commit_message=commit_message,
        changed_files=changed_files,
        total_additions=sum(len(item.additions) for item in changed_files),
        total_deletions=sum(len(item.deletions) for item in changed_files),
        raw_diff=raw_diff,
        review_diff=review_diff,
        project_root=project_root,
        source=source,
        truncated=truncated,
        total_diff_lines=total_diff_lines,
        review_diff_lines=review_diff_lines,
        warnings=warnings,
    )


def build_diff_context(
    *,
    project_root: str | Path,
    staged: bool = False,
    commit: str | None = None,
    diff_path: str | None = None,
    max_diff_lines: int = 600,
) -> DiffContext:
    selected = [bool(staged), bool(commit), bool(diff_path)]
    if sum(selected) != 1:
        raise DiffSourceError("Exactly one of --staged, --commit, or --diff must be provided.")

    project_root_path = Path(project_root).resolve()
    if diff_path:
        patch_path = Path(diff_path).expanduser().resolve()
        if not patch_path.exists():
            raise DiffSourceError(f"Diff file not found: {patch_path}")
        raw_diff = patch_path.read_text()
        return parse_diff_text(
            raw_diff,
            project_root=project_root_path,
            source="patch",
            max_diff_lines=max_diff_lines,
        )

    raw_diff, commit_hash, commit_message = _load_git_diff(
        project_root_path,
        staged=staged,
        commit=commit,
    )
    source = "staged" if staged else "commit"
    return parse_diff_text(
        raw_diff,
        project_root=project_root_path,
        source=source,
        max_diff_lines=max_diff_lines,
        commit_hash=commit_hash,
        commit_message=commit_message,
    )
