"""Subprocess helpers used by diff and tool wrappers."""

from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
import sys

from commitsentinel.errors import ToolExecutionError


@dataclass(slots=True)
class CommandResult:
    command: list[str]
    returncode: int
    stdout: str
    stderr: str


def command_exists(executable: str) -> bool:
    return resolve_executable_path(executable) is not None


def resolve_executable_path(executable: str) -> str | None:
    candidate = Path(executable)
    if candidate.is_absolute() or candidate.parent != Path("."):
        resolved = candidate.expanduser().resolve()
        return str(resolved) if _is_executable(resolved) else None

    for candidate_dir in _candidate_executable_dirs():
        interpreter_sibling = candidate_dir / executable
        if _is_executable(interpreter_sibling):
            return str(interpreter_sibling)

    discovered = shutil.which(executable)
    return discovered if discovered else None


def run_command(
    command: list[str],
    *,
    cwd: str | Path | None = None,
    timeout: int = 30,
    check: bool = False,
) -> CommandResult:
    resolved_command = [resolve_executable_path(command[0]) or command[0], *command[1:]]
    try:
        completed = subprocess.run(
            resolved_command,
            cwd=str(cwd) if cwd else None,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except FileNotFoundError as exc:
        raise ToolExecutionError(f"Command not found: {command[0]}") from exc
    result = CommandResult(
        command=resolved_command,
        returncode=completed.returncode,
        stdout=completed.stdout,
        stderr=completed.stderr,
    )
    if check and completed.returncode != 0:
        rendered = " ".join(command)
        raise ToolExecutionError(
            f"Command failed ({completed.returncode}): {rendered}\n{completed.stderr.strip()}"
        )
    return result


def _is_executable(path: Path) -> bool:
    return path.is_file() and os.access(path, os.X_OK)


def _candidate_executable_dirs() -> list[Path]:
    executable_path = Path(sys.executable).expanduser()
    candidate_dirs: list[Path] = []
    for candidate_dir in (executable_path.parent, executable_path.resolve().parent):
        if candidate_dir not in candidate_dirs:
            candidate_dirs.append(candidate_dir)
    return candidate_dirs
