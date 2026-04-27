"""AST-based analysis helpers."""

from __future__ import annotations

import ast

from pydantic import BaseModel, Field


class ASTReport(BaseModel):
    functions: list[str] = Field(default_factory=list)
    classes: list[str] = Field(default_factory=list)
    branch_count: int = 0
    exception_handlers: int = 0
    returns: int = 0
    warnings: list[str] = Field(default_factory=list)


def run_ast_analysis(code: str) -> ASTReport:
    if not code.strip():
        return ASTReport(warnings=["No Python content available for AST analysis."])

    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        return ASTReport(warnings=[f"AST parse failed: {exc.msg}"])

    functions: list[str] = []
    classes: list[str] = []
    branch_count = 0
    exception_handlers = 0
    returns = 0

    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            functions.append(node.name)
        elif isinstance(node, ast.ClassDef):
            classes.append(node.name)
        elif isinstance(node, (ast.If, ast.For, ast.AsyncFor, ast.While, ast.Match, ast.Try)):
            branch_count += 1
        elif isinstance(node, ast.ExceptHandler):
            exception_handlers += 1
        elif isinstance(node, ast.Return):
            returns += 1

    return ASTReport(
        functions=sorted(set(functions)),
        classes=sorted(set(classes)),
        branch_count=branch_count,
        exception_handlers=exception_handlers,
        returns=returns,
    )
