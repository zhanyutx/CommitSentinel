from __future__ import annotations

from pathlib import Path

import commitsentinel.subprocess_utils as subprocess_utils


def _make_executable(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\nexit 0\n")
    path.chmod(0o755)
    return path


def test_resolve_executable_path_prefers_active_interpreter_bin(monkeypatch, tmp_path: Path) -> None:
    venv_bin = tmp_path / "venv" / "bin"
    python_path = _make_executable(venv_bin / "python")
    pylint_path = _make_executable(venv_bin / "pylint")

    monkeypatch.setattr(subprocess_utils.sys, "executable", str(python_path))
    monkeypatch.setenv("PATH", "")

    assert subprocess_utils.resolve_executable_path("pylint") == str(pylint_path)
    assert subprocess_utils.command_exists("pylint") is True


def test_run_command_uses_resolved_executable_path(monkeypatch, tmp_path: Path) -> None:
    venv_bin = tmp_path / "venv" / "bin"
    python_path = _make_executable(venv_bin / "python")
    semgrep_path = _make_executable(venv_bin / "semgrep")
    captured: dict[str, object] = {}

    monkeypatch.setattr(subprocess_utils.sys, "executable", str(python_path))
    monkeypatch.setenv("PATH", "")

    class _CompletedProcess:
        returncode = 0
        stdout = "ok"
        stderr = ""

    def fake_run(command, **kwargs):
        captured["command"] = command
        return _CompletedProcess()

    monkeypatch.setattr(subprocess_utils.subprocess, "run", fake_run)

    result = subprocess_utils.run_command(["semgrep", "--version"])

    assert result.command[0] == str(semgrep_path)
    assert captured["command"][0] == str(semgrep_path)


def test_resolve_executable_path_prefers_symlinked_venv_bin(monkeypatch, tmp_path: Path) -> None:
    real_bin = tmp_path / "python-build" / "bin"
    real_python = _make_executable(real_bin / "python3")
    venv_bin = tmp_path / "venv" / "bin"
    venv_bin.mkdir(parents=True)
    (venv_bin / "python").symlink_to(real_python)
    pylint_path = _make_executable(venv_bin / "pylint")

    monkeypatch.setattr(subprocess_utils.sys, "executable", str(venv_bin / "python"))
    monkeypatch.setenv("PATH", "")

    assert subprocess_utils.resolve_executable_path("pylint") == str(pylint_path)
