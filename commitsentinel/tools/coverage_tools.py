"""Test coverage helper utilities."""

from __future__ import annotations

import ast
from pathlib import Path

from pydantic import BaseModel, Field

from commitsentinel.diff.models import ChangedFile
from commitsentinel.subprocess_utils import command_exists, run_command


class FunctionSignature(BaseModel):
    name: str
    file: str | None = None
    line: int | None = None


class TestCoverageMap(BaseModel):
    covered: dict[str, list[str]] = Field(default_factory=dict)
    missing: list[str] = Field(default_factory=list)


class CoverageReport(BaseModel):
    executed: bool = False
    summary: str = ""
    warnings: list[str] = Field(default_factory=list)


class ErrorPathSignal(BaseModel):
    relevant: bool = False
    eligible: bool = False
    line: int | None = None
    function_names: list[str] = Field(default_factory=list)
    evidence: list[str] = Field(default_factory=list)
    rationale: str = ""


def extract_new_functions(diff_text: str) -> list[FunctionSignature]:
    functions: list[FunctionSignature] = []
    for line_number, line in enumerate(diff_text.splitlines(), start=1):
        if not line.startswith("+") or line.startswith("+++"):
            continue
        stripped = line[1:].strip()
        if stripped.startswith("def ") or stripped.startswith("async def "):
            try:
                parsed = ast.parse(line[1:])
            except SyntaxError:
                continue
            node = parsed.body[0]
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                functions.append(FunctionSignature(name=node.name, line=line_number))
    return functions


def find_existing_tests(project_root: str | Path, function_names: list[str]) -> TestCoverageMap:
    root = Path(project_root)
    test_files = [
        path
        for path in root.rglob("test_*.py")
        if path.is_file() and ".venv" not in path.parts and "__pycache__" not in path.parts
    ]
    coverage: dict[str, list[str]] = {name: [] for name in function_names}

    for path in test_files:
        try:
            content = path.read_text()
        except (OSError, UnicodeDecodeError):
            continue
        for name in function_names:
            if name in content:
                coverage[name].append(str(path))

    missing = [name for name, matches in coverage.items() if not matches]
    return TestCoverageMap(covered=coverage, missing=missing)


def is_test_file(path: str | Path) -> bool:
    normalized = str(path).replace("\\", "/")
    target = Path(normalized)
    lowered_parts = [part.lower() for part in target.parts]
    if any(part in {"tests", "test"} for part in lowered_parts):
        return True
    stem = target.stem.lower()
    return stem.startswith("test_") or stem.endswith("_test") or target.name == "conftest.py"


def is_support_glue_file(path: str | Path) -> bool:
    normalized = str(path).replace("\\", "/").lower()
    parts = [part for part in normalized.split("/") if part]
    if "__init__.py" == parts[-1] if parts else False:
        return True
    return any(
        part in {"compat", "compatibility", "adapter", "adapters", "shim", "wrappers", "vendor"}
        for part in parts
    )


def changed_function_names_from_file(changed_file: ChangedFile) -> list[str]:
    code = changed_file.full_new_content
    if not code:
        return []
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return []

    changed_lines = set(changed_file.added_line_numbers)
    names: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        end_lineno = getattr(node, "end_lineno", node.lineno)
        if any(node.lineno <= line <= end_lineno for line in changed_lines):
            names.append(node.name)
    return names


def assess_error_path_test_gap(changed_file: ChangedFile, coverage_map: TestCoverageMap) -> ErrorPathSignal:
    if (
        not changed_file.is_python
        or changed_file.is_deleted
        or is_test_file(changed_file.path)
        or is_support_glue_file(changed_file.path)
    ):
        return ErrorPathSignal(rationale="non_product_path")

    relevant_lines = [
        (line_number, line.strip())
        for line_number, line in zip(changed_file.added_line_numbers, changed_file.additions)
        if line.strip().startswith("raise ")
        or line.strip().startswith("except ")
        or line.strip().startswith("except:")
    ]
    if not relevant_lines:
        return ErrorPathSignal(rationale="no_error_path_delta")

    changed_functions = [
        name
        for name in changed_function_names_from_file(changed_file)
        if not name.startswith("_") and not name.startswith("test_")
    ]
    if not changed_functions:
        return ErrorPathSignal(relevant=True, rationale="no_public_surface")

    uncovered = [name for name in changed_functions if not coverage_map.covered.get(name)]
    if not uncovered:
        return ErrorPathSignal(relevant=True, function_names=changed_functions, rationale="existing_tests_found")

    non_empty_additions = [line.strip() for line in changed_file.additions if line.strip()]
    wrapper_like = (
        len(non_empty_additions) <= 6
        and len(relevant_lines) <= 2
        and all(line.startswith(("except", "raise")) for _, line in relevant_lines)
        and not any(
            line.startswith(("if ", "elif ", "for ", "while ", "match ", "return ", "await "))
            for line in non_empty_additions
        )
    )
    if wrapper_like:
        return ErrorPathSignal(
            relevant=True,
            line=relevant_lines[0][0],
            function_names=uncovered,
            evidence=[line for _, line in relevant_lines[:2]],
            rationale="thin_wrapper",
        )

    return ErrorPathSignal(
        relevant=True,
        eligible=True,
        line=relevant_lines[0][0],
        function_names=uncovered,
        evidence=[line for _, line in relevant_lines[:3]],
        rationale="public_error_path_without_tests",
    )


def run_coverage_check(project_root: str | Path) -> CoverageReport:
    if not command_exists("pytest"):
        return CoverageReport(warnings=["pytest not installed; coverage run skipped."])

    result = run_command(
        ["pytest", "--cov=.", "--cov-report=term"],
        cwd=project_root,
        timeout=180,
        check=False,
    )
    if result.returncode not in (0, 1):
        return CoverageReport(warnings=[result.stderr.strip() or "Coverage run failed."])

    stdout = result.stdout.strip()
    summary_line = ""
    for line in stdout.splitlines():
        if "TOTAL" in line:
            summary_line = line.strip()
    return CoverageReport(executed=True, summary=summary_line or "Coverage executed.")
