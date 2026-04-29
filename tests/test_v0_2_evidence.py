from __future__ import annotations

from pathlib import Path

import pytest

import commitsentinel.tools.evidence_collectors as evidence_collectors
from commitsentinel.config import DEFAULT_CONFIG
from commitsentinel.diff.parser import parse_diff_text
from commitsentinel.graph.nodes.evidence import build_evidence_bundle
from commitsentinel.models.evidence import EvidenceBundle
from commitsentinel.tools.semgrep_tools import SemgrepReport


FIXTURE_DIR = Path(__file__).resolve().parent / "fixtures" / "v0_2"


def _config_without_external_collectors():
    return DEFAULT_CONFIG.model_copy(
        update={
            "tools": DEFAULT_CONFIG.tools.model_copy(
                update={
                    "pylint_enabled": False,
                    "ruff_enabled": False,
                    "bandit_enabled": False,
                    "coverage_run_enabled": False,
                }
            ),
        }
    )


def _materialize_patch_post_images(raw_diff: str, project_root: Path) -> None:
    """Write tiny fixture post-images so parser-loaded full_new_content is available."""
    current_path: str | None = None
    current_lines: list[str] = []
    in_hunk = False
    deleted = False

    def flush_current_file() -> None:
        nonlocal current_path, current_lines
        if current_path is None:
            return
        target = project_root / current_path
        target.parent.mkdir(parents=True, exist_ok=True)
        text = "\n".join(current_lines)
        target.write_text(f"{text}\n" if text else "")
        current_path = None
        current_lines = []

    for line in raw_diff.splitlines():
        if line.startswith("diff --git "):
            flush_current_file()
            in_hunk = False
            deleted = False
            continue
        if line.startswith("+++ "):
            marker = line[4:]
            if marker == "/dev/null":
                deleted = True
                current_path = None
            elif marker.startswith("b/"):
                current_path = marker[2:]
            continue
        if line.startswith("@@ "):
            in_hunk = True
            continue
        if not in_hunk or current_path is None or deleted:
            continue
        if line.startswith("+") and not line.startswith("+++"):
            current_lines.append(line[1:])
        elif line.startswith(" "):
            current_lines.append(line[1:])

    flush_current_file()


def _build_fixture_bundle(
    fixture_name: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> EvidenceBundle:
    raw_diff = (FIXTURE_DIR / fixture_name).read_text()
    _materialize_patch_post_images(raw_diff, tmp_path)
    diff_context = parse_diff_text(
        raw_diff,
        project_root=tmp_path,
        source="patch",
        max_diff_lines=200,
    )
    monkeypatch.setattr(
        evidence_collectors,
        "run_semgrep",
        lambda *_args, **_kwargs: SemgrepReport(),
    )
    return build_evidence_bundle(diff_context, _config_without_external_collectors())


def test_sql_injection_fixture_produces_security_evidence(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    bundle = _build_fixture_bundle("sql_injection.patch", tmp_path, monkeypatch)

    assert bundle.changed_files == ["app/users.py"]
    assert any(
        item.source == "security_static"
        and item.category == "security"
        and item.symbol == "possible_sql_injection"
        and item.severity == "critical"
        for item in bundle.tool_evidence
    )


def test_invented_api_fixture_produces_api_compat_evidence(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    bundle = _build_fixture_bundle("invented_api.patch", tmp_path, monkeypatch)

    assert any(
        item.source == "attribute_checker"
        and item.category == "api_compat"
        and item.symbol == "secrets.generate_token"
        for item in bundle.tool_evidence
    )


def test_signature_break_fixture_produces_signature_evidence(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    bundle = _build_fixture_bundle("signature_break.patch", tmp_path, monkeypatch)

    assert any(
        item.source == "signature_checker"
        and item.category == "api_compat"
        and item.symbol == "sqrt"
        and "incompatible" in item.message
        for item in bundle.tool_evidence
    )


def test_validation_weakened_fixture_has_static_test_signal_baseline(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    bundle = _build_fixture_bundle("validation_weakened.patch", tmp_path, monkeypatch)

    # Phase 10.1 baseline: behavior_changes is not populated yet, so this eval
    # locks the deterministic static coverage-gap signal for the changed validator.
    assert bundle.behavior_changes == []
    assert any(
        signal.symbol == "accept_transfer"
        and signal.file == "app/payments.py"
        and "No existing tests reference this changed function." in signal.missing_scenarios
        for signal in bundle.test_signals
    )


def test_exception_swallowed_fixture_has_error_path_test_signal_baseline(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    bundle = _build_fixture_bundle("exception_swallowed.patch", tmp_path, monkeypatch)

    # Phase 10.1 baseline: swallowed-exception behavior is represented by the
    # existing static test signal until behavior_changes is implemented.
    assert bundle.behavior_changes == []
    assert any(
        signal.symbol == "parse_timeout"
        and "Changed public error-path behavior lacks obvious targeted tests."
        in signal.missing_scenarios
        and "except ValueError:" in signal.weak_assertions
        for signal in bundle.test_signals
    )


def test_missing_regression_test_fixture_produces_test_signal(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    bundle = _build_fixture_bundle("missing_regression_test.patch", tmp_path, monkeypatch)

    assert any(
        signal.symbol == "calculate_refund_amount"
        and signal.file == "app/refunds.py"
        and "No existing tests reference this changed function." in signal.missing_scenarios
        for signal in bundle.test_signals
    )


def test_multi_file_callsite_impact_fixture_tracks_changed_files_baseline(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    bundle = _build_fixture_bundle("multi_file_callsite_impact.patch", tmp_path, monkeypatch)

    assert bundle.changed_files == ["v02_pricing.py", "v02_orders.py"]
    # Phase 8/9 baseline: callsite impact expansion is not implemented yet.
    assert bundle.callsite_impacts == []
