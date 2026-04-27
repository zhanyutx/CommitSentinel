"""Codebase context sampling helpers."""

from __future__ import annotations

import ast
from collections import Counter
from pathlib import Path

from pydantic import BaseModel, Field


class SampledFile(BaseModel):
    path: str
    excerpt: str


class CodebaseContext(BaseModel):
    sampled_files: list[SampledFile] = Field(default_factory=list)


class NamingReport(BaseModel):
    dominant_function_style: str = "snake_case"
    dominant_class_style: str = "PascalCase"
    common_prefixes: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


def _iter_python_files(project_root: str | Path) -> list[Path]:
    root = Path(project_root)
    files = [
        path
        for path in root.rglob("*.py")
        if ".venv" not in path.parts and "__pycache__" not in path.parts
    ]
    return sorted(files)


def sample_codebase_context(project_root: str | Path, n_files: int = 5) -> CodebaseContext:
    sampled_files: list[SampledFile] = []
    for path in _iter_python_files(project_root)[:n_files]:
        try:
            excerpt = "\n".join(path.read_text().splitlines()[:60])
        except (OSError, UnicodeDecodeError):
            continue
        sampled_files.append(SampledFile(path=str(path), excerpt=excerpt))
    return CodebaseContext(sampled_files=sampled_files)


def extract_naming_patterns(project_root: str | Path) -> NamingReport:
    function_counter: Counter[str] = Counter()
    class_counter: Counter[str] = Counter()
    prefixes: Counter[str] = Counter()

    for path in _iter_python_files(project_root):
        try:
            tree = ast.parse(path.read_text())
        except (OSError, UnicodeDecodeError, SyntaxError):
            continue
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                style = "snake_case" if "_" in node.name or node.name.islower() else "camel_or_other"
                function_counter[style] += 1
                prefix = node.name.split("_", 1)[0]
                if prefix and prefix != node.name:
                    prefixes[prefix] += 1
            elif isinstance(node, ast.ClassDef):
                style = "PascalCase" if node.name[:1].isupper() else "other"
                class_counter[style] += 1

    return NamingReport(
        dominant_function_style=(function_counter.most_common(1)[0][0] if function_counter else "snake_case"),
        dominant_class_style=(class_counter.most_common(1)[0][0] if class_counter else "PascalCase"),
        common_prefixes=[name for name, _count in prefixes.most_common(5)],
    )
