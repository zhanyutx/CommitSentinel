"""Regex-based secret scanning."""

from __future__ import annotations

import re

from pydantic import BaseModel, Field


SECRET_PATTERNS = {
    "api_key": re.compile(r"(?i)(api[_-]?key|token|secret)\s*[:=]\s*[\"'][A-Za-z0-9_\-]{10,}[\"']"),
    "aws_access_key": re.compile(r"AKIA[0-9A-Z]{16}"),
    "github_token": re.compile(r"ghp_[A-Za-z0-9]{36}"),
}


class SecretMatch(BaseModel):
    line: int
    secret_type: str
    preview: str


class SecretsReport(BaseModel):
    matches: list[SecretMatch] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


def scan_for_secrets(diff_text: str) -> SecretsReport:
    matches: list[SecretMatch] = []
    for line_number, line in enumerate(diff_text.splitlines(), start=1):
        if not line.startswith("+") or line.startswith("+++"):
            continue
        for secret_type, pattern in SECRET_PATTERNS.items():
            if pattern.search(line):
                matches.append(
                    SecretMatch(
                        line=line_number,
                        secret_type=secret_type,
                        preview=line[1:81],
                    )
                )
    return SecretsReport(matches=matches)
