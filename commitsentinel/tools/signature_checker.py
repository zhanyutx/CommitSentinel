"""Static signature and attribute validation."""

from __future__ import annotations

import ast
import importlib
import inspect
import sys
from pathlib import Path

from pydantic import BaseModel, Field


class SignatureProblem(BaseModel):
    symbol: str
    line: int | None = None
    reason: str
    signature: str | None = None


class SignatureReport(BaseModel):
    problems: list[SignatureProblem] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class AttributeProblem(BaseModel):
    symbol: str
    line: int | None = None
    reason: str


class AttributeReport(BaseModel):
    problems: list[AttributeProblem] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


def _resolve_imports(
    tree: ast.AST,
    project_root: str | Path,
    *,
    file_path: str | Path | None = None,
) -> dict[str, object]:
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

    resolved: dict[str, object] = {}
    try:
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    name = alias.asname or alias.name.split(".")[0]
                    try:
                        resolved[name] = importlib.import_module(alias.name)
                    except Exception:
                        continue
            elif isinstance(node, ast.ImportFrom):
                if node.level or not node.module:
                    continue
                try:
                    module = importlib.import_module(node.module)
                except Exception:
                    continue
                for alias in node.names:
                    try:
                        resolved[alias.asname or alias.name] = getattr(module, alias.name)
                    except AttributeError:
                        continue
    finally:
        for inserted_path in inserted_paths:
            if inserted_path in sys.path:
                sys.path.remove(inserted_path)

    return resolved


def _bind_placeholder_signature(target: object, call: ast.Call) -> tuple[bool, str | None]:
    try:
        signature = inspect.signature(target)
    except (TypeError, ValueError):
        return True, None

    positional = [object() for _ in call.args]
    keywords = {kw.arg: object() for kw in call.keywords if kw.arg}
    try:
        signature.bind_partial(*positional, **keywords)
        return True, str(signature)
    except TypeError as exc:
        return False, f"{signature} | {exc}"


def validate_function_signatures(
    code: str,
    project_root: str | Path,
    *,
    file_path: str | Path | None = None,
) -> SignatureReport:
    if not code.strip():
        return SignatureReport(warnings=["No code available for signature validation."])

    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        return SignatureReport(warnings=[f"Signature validation skipped due to syntax error: {exc.msg}"])

    resolved = _resolve_imports(tree, project_root, file_path=file_path)
    problems: list[SignatureProblem] = []

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue

        target = None
        symbol = None
        if isinstance(node.func, ast.Name):
            symbol = node.func.id
            target = resolved.get(symbol)
        elif isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name):
            base = resolved.get(node.func.value.id)
            symbol = f"{node.func.value.id}.{node.func.attr}"
            if base is not None:
                target = getattr(base, node.func.attr, None)

        if target is None or symbol is None:
            continue

        ok, signature_message = _bind_placeholder_signature(target, node)
        if not ok:
            problems.append(
                SignatureProblem(
                    symbol=symbol,
                    line=getattr(node, "lineno", None),
                    reason="Call signature appears incompatible with imported target.",
                    signature=signature_message,
                )
            )

    return SignatureReport(problems=problems)


def check_attribute_access(
    code: str,
    project_root: str | Path,
    *,
    file_path: str | Path | None = None,
) -> AttributeReport:
    if not code.strip():
        return AttributeReport(warnings=["No code available for attribute validation."])

    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        return AttributeReport(warnings=[f"Attribute validation skipped due to syntax error: {exc.msg}"])

    resolved = _resolve_imports(tree, project_root, file_path=file_path)
    problems: list[AttributeProblem] = []

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            continue
        if not isinstance(node.func.value, ast.Name):
            continue
        base_name = node.func.value.id
        base = resolved.get(base_name)
        if base is None:
            continue
        if not hasattr(base, node.func.attr):
            problems.append(
                AttributeProblem(
                    symbol=f"{base_name}.{node.func.attr}",
                    line=getattr(node, "lineno", None),
                    reason="Imported object does not expose this attribute.",
                )
            )

    return AttributeReport(problems=problems)
