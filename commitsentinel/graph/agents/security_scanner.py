"""Security scanner agent."""

from __future__ import annotations

from statistics import mean

from commitsentinel.graph.contracts import ReviewInputs
from commitsentinel.graph.agents.base import invoke_structured_model, merge_warning_lists, summarize_diff_context
from commitsentinel.models.findings import SecretLeak, SecurityFindings, Severity, Vulnerability
from commitsentinel.tools import run_semgrep, scan_for_secrets


def _map_semgrep_severity(raw: str) -> Severity:
    normalized = raw.upper()
    if normalized == "ERROR":
        return Severity.HIGH
    if normalized in {"WARNING", "MEDIUM"}:
        return Severity.MEDIUM
    if normalized == "INFO":
        return Severity.INFO
    if normalized == "CRITICAL":
        return Severity.CRITICAL
    return Severity.LOW


def run_security_scanner(review_inputs: ReviewInputs) -> SecurityFindings:
    diff_context = review_inputs.diff_context
    vulnerabilities: list[Vulnerability] = []
    warnings: list[str] = []

    for changed_file in diff_context.changed_files:
        if not changed_file.is_python:
            continue
        report = run_semgrep(
            diff_context.project_root / changed_file.path,
            ruleset=review_inputs.config.tools.semgrep_ruleset,
            deleted=changed_file.is_deleted,
        )
        warnings.extend(report.warnings)
        vulnerabilities.extend(
            Vulnerability(
                file=changed_file.path,
                line=item.line,
                title=item.rule_id,
                description=item.message,
                severity=_map_semgrep_severity(item.severity),
                evidence=[item.rule_id, item.message],
            )
            for item in report.findings
        )

        for line_number, line in zip(changed_file.added_line_numbers, changed_file.additions):
            if "eval(" in line or "pickle.loads(" in line:
                vulnerabilities.append(
                    Vulnerability(
                        file=changed_file.path,
                        line=line_number,
                        title="unsafe_runtime_execution",
                        description="Suspicious use of eval/pickle on new code path.",
                        severity=Severity.CRITICAL,
                        evidence=[line.strip()],
                    )
                )
            if "SELECT " in line and ("%" in line or "f\"" in line or "f'" in line or "format(" in line):
                vulnerabilities.append(
                    Vulnerability(
                        file=changed_file.path,
                        line=line_number,
                        title="possible_sql_injection",
                        description="SQL query construction appears to interpolate input directly.",
                        severity=Severity.CRITICAL,
                        evidence=[line.strip()],
                    )
                )

    secrets_report = scan_for_secrets(diff_context.raw_diff)
    warnings.extend(secrets_report.warnings)
    base = SecurityFindings(
        vulnerabilities=vulnerabilities,
        secrets_detected=[
            SecretLeak(
                file="diff",
                line=item.line,
                secret_type=item.secret_type,
                preview=item.preview,
            )
            for item in secrets_report.matches
        ],
        confidence=round(
            min(1.0, 0.4 + (0.12 * (len(vulnerabilities) + len(secrets_report.matches)))),
            2,
        ),
        summary="Security review found vulnerability patterns or likely secret exposure."
        if vulnerabilities or secrets_report.matches
        else "No obvious security issues were detected from semgrep and secret scanning.",
        warnings=merge_warning_lists(diff_context.warnings, warnings),
    )

    prompt = (
        "You are the CommitSentinel Security Scanner.\n"
        "Review the diff and security tool evidence. Return JSON matching the SecurityFindings schema.\n\n"
        f"{summarize_diff_context(diff_context)}\n\n"
        f"Security evidence: {base.model_dump_json(indent=2)}"
    )
    llm_result = invoke_structured_model(
        review_inputs.llm,
        prompt,
        SecurityFindings,
        require_success=review_inputs.config.review.require_live_llm,
        failure_context="Security Scanner LLM call",
    )
    if llm_result.result is None:
        return base.model_copy(update={"warnings": merge_warning_lists(base.warnings, llm_result.warnings)})

    return SecurityFindings(
        vulnerabilities=[*base.vulnerabilities, *llm_result.result.vulnerabilities],
        secrets_detected=[*base.secrets_detected, *llm_result.result.secrets_detected],
        confidence=round(mean([base.confidence, llm_result.result.confidence]), 2),
        summary=llm_result.result.summary or base.summary,
        warnings=merge_warning_lists(base.warnings, llm_result.warnings, llm_result.result.warnings),
    )
