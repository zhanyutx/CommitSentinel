"""Import validation helpers."""

from __future__ import annotations

import ast
import importlib.util
import sys
from pathlib import Path

from pydantic import BaseModel, Field


class ImportIssue(BaseModel):
    module: str
    line: int | None = None
    reason: str


class ImportReport(BaseModel):
    missing_modules: list[ImportIssue] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


def check_imports(
    code: str,
    project_root: str | Path,
    *,
    file_path: str | Path | None = None,
) -> ImportReport:
    if not code.strip():
        return ImportReport(warnings=["No code available for import validation."])

    paths_to_insert = [str(Path(project_root).resolve())]
    if file_path is not None:
        candidate = Path(file_path)
        if not candidate.is_absolute():
            candidate = Path(project_root).resolve() / candidate
        paths_to_insert.insert(0, str(candidate.resolve().parent))

    inserted_paths: list[str] = []
    for search_path in paths_to_insert:
        if search_path not in sys.path:
            sys.path.insert(0, search_path)
            inserted_paths.append(search_path)

    missing_modules: list[ImportIssue] = []
    try:
        tree = ast.parse(code)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if importlib.util.find_spec(alias.name) is None:
                        missing_modules.append(
                            ImportIssue(module=alias.name, line=node.lineno, reason="module not importable")
                        )
            elif isinstance(node, ast.ImportFrom):
                if node.level:
                    continue
                module = node.module or ""
                if module and importlib.util.find_spec(module) is None:
                    missing_modules.append(
                        ImportIssue(module=module, line=node.lineno, reason="module not importable")
                    )
    except SyntaxError as exc:
        return ImportReport(warnings=[f"Import analysis skipped due to syntax error: {exc.msg}"])
    finally:
        for inserted_path in inserted_paths:
            if inserted_path in sys.path:
                sys.path.remove(inserted_path)

    return ImportReport(missing_modules=missing_modules)
