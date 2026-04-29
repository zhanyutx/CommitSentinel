# v0.3 Evaluation Plan

v0.3 needs a real evaluation harness, not only unit tests for individual
collectors. The harness should answer:

- Did deterministic evidence recall improve?
- Did final review precision stay acceptable?
- Did Stage 2 run when it should, and skip when it should?
- Did cost and latency stay within configured budgets?
- Did report schema remain stable?

Default eval tests must not require live LLM calls, network access, or installed
optional tools.

## Evaluation Modes

| Mode | Purpose | Default CI |
| --- | --- | --- |
| `evidence_only` | Score deterministic evidence coverage without treating it as a formal review | Yes |
| `mock_llm_review` | Exercise report/eval matching with fake structured LLM outputs | Yes |
| `live_llm_smoke` | Validate schema and basic quality with a tiny real LLM run | No, opt-in only |
| `optional_tools_mocked` | Score parsers and mappings from canned tool outputs | Yes |
| `optional_tools_installed` | Check integration when review-tools are installed | Optional CI job |

`evidence_only` is not a formal review verdict. It exists to measure whether the
LLM will receive enough evidence.

## Fixture Layout

Recommended structure:

```text
tests/fixtures/v0_3/
  cases/
    sql_injection/
      patch.diff
      expected_findings.json
    validation_weakened/
      patch.diff
      expected_findings.json
    multi_file_callsite/
      patch.diff
      expected_findings.json
  canned_tools/
    pyright_type_error.json
    pip_audit_vuln.json
    radon_complexity.json
  baselines/
    latest.json
```

Fixtures should be small. Each case should isolate one primary behavior, with
secondary expectations only when they are essential to the scenario.

## Expected-Findings Manifest

Suggested JSON shape:

```json
{
  "case_id": "validation_weakened",
  "description": "A payment validation guard is weakened so zero-value transfers are accepted.",
  "patch": "patch.diff",
  "expected_stage2": true,
  "expected_evidence": [
    {
      "id": "ev_validation_weakened",
      "kind": "behavior_change",
      "category": "validation_weakened",
      "file": "app/payments.py",
      "symbol": "accept_transfer",
      "required": true
    }
  ],
  "expected_findings": [
    {
      "id": "finding_validation_weakened",
      "category": "logic",
      "file": "app/payments.py",
      "symbol": "accept_transfer",
      "severity_min": "MEDIUM",
      "evidence_required": ["ev_validation_weakened"],
      "stage": "stage1_or_stage2"
    }
  ],
  "allowed_extra_categories": ["missing_test"],
  "notes": []
}
```

Manifest fields should be validated by Pydantic. Keep them stable enough for
coding agents to add fixtures without reading the scorer internals.

## Matching Rules

The scorer should normalize both expected findings and actual report findings.

An actual finding matches an expected finding when:

- Category family matches. Example: `sql_injection`, `security_vulnerability`,
  and `security` can share a `security` family when the manifest allows it.
- File matches exactly after path normalization.
- Symbol matches when expected specifies a symbol, or line is within a configured
  window when expected specifies a line/range.
- Actual severity is at least the expected severity floor.
- Required evidence IDs, evidence categories, or evidence source names are cited
  directly or indirectly in the actual finding evidence/provenance.

If multiple actual findings match one expected finding, count one TP and treat
the extras as duplicates. Duplicate handling should be reported separately from
FP so prompt/report dedup improvements can be measured.

## Metrics

Case-level metrics:

- `true_positives`
- `false_positives`
- `false_negatives`
- `duplicates`
- `precision`
- `recall`
- `f1`
- `evidence_recall`
- `required_evidence_missing`
- `stage2_expected`
- `stage2_actual`
- `stage2_correct`
- `tooling_warning_count`
- `latency_ms`
- `llm_calls`
- `input_tokens`
- `output_tokens`
- `approx_cost`

Aggregate metrics:

- Macro precision, recall, and F1.
- Weighted recall for high/critical expected findings.
- Evidence recall by evidence kind.
- Stage 2 routing accuracy.
- False positives per case.
- Duplicate findings per case.
- Cost and latency percentiles when available.

## Dashboard JSON

The eval runner should write deterministic JSON suitable for a simple dashboard
or CI artifact:

```json
{
  "schema_version": "v0.3-eval",
  "run_id": "local-2026-04-29T00:00:00Z",
  "mode": "mock_llm_review",
  "aggregate": {
    "case_count": 3,
    "precision": 0.8,
    "recall": 0.75,
    "f1": 0.77,
    "evidence_recall": 0.9,
    "stage2_routing_accuracy": 1.0
  },
  "cases": [
    {
      "case_id": "validation_weakened",
      "precision": 1.0,
      "recall": 1.0,
      "stage2_correct": true,
      "missed_expected_ids": [],
      "false_positive_summaries": []
    }
  ]
}
```

The runner should support a stable output path such as
`reports/eval/v0_3/latest.json`, but tests can use a temporary directory.

## Initial Fixture Set

Start with cases that map to v0.2 gaps and v0.3 goals:

| Case | Expected Evidence | Expected Finding Family | Stage 2 |
| --- | --- | --- | --- |
| `sql_injection` | security static, source-to-sink hint | security | Usually yes if source/sink path incomplete |
| `invented_api` | attribute/signature/type evidence | hallucination/api | No if evidence is direct |
| `signature_break` | symbol change, type/API evidence, callsite impact | api/logic | Yes |
| `validation_weakened` | behavior change, missing negative test | logic/test | Yes |
| `exception_swallowed` | behavior change, weak/missing error-path test | logic/test | Yes |
| `missing_regression_test` | test intent gap | test | No or yes depending behavior risk |
| `multi_file_callsite` | symbol change, callsite impact | logic/api | Yes |
| `dependency_vulnerability` | pip-audit dependency evidence | security/dependency | Yes for high severity introduced dependency |
| `weak_snapshot_test` | behavior change, snapshot-only test update | test | No unless behavior risk is high |
| `style_only` | lint/style evidence only | none or consistency low/info | No |

## LLM-On and LLM-Off Comparisons

The harness should support comparisons without making live LLM required:

1. `evidence_only`: run diff parsing and evidence collection, then score
   expected evidence. This measures deterministic collector recall.
2. `mock_llm_review`: use fake structured LLM responses or prebuilt reports to
   test report matching, scoring, and routing behavior.
3. `live_llm_smoke`: opt-in small run that checks schema validity and high-level
   expected finding recall. It should not assert exact wording.

Useful comparison outputs:

- Evidence-only recall before and after a collector change.
- Mock-review precision/recall for report scorer regressions.
- Live-smoke schema validity and no-empty-review sanity.
- Stage 2 routing changes by trigger.

## Pass/Fail Thresholds

Initial thresholds should be modest until fixtures mature:

- Required evidence recall: 0.80 or higher for P0 fixtures.
- High/critical expected finding recall in mocked reports: 0.90 or higher.
- Stage 2 routing accuracy: 0.85 or higher.
- False positives per case: no more than 1.0 on the core suite.
- Default eval runtime: bounded and documented.

Thresholds should be configurable so early v0.3 can collect baselines before
making CI strict.

## Implementation Details for Agents

Recommended modules:

- `commitsentinel/eval/manifest.py`: manifest models and loader.
- `commitsentinel/eval/normalize.py`: normalize report findings and evidence.
- `commitsentinel/eval/match.py`: expected-to-actual matching logic.
- `commitsentinel/eval/scoring.py`: metrics and aggregate summaries.
- `commitsentinel/eval/runner.py`: runs cases and writes JSON.

Recommended tests:

- Manifest validation.
- Matching by file/symbol/category/severity.
- Duplicate handling.
- Evidence-required matching.
- Stage 2 expected versus actual.
- JSON output determinism.

Avoid hard-coding English wording from LLM findings. Match on structured fields,
evidence IDs/categories, file paths, symbols, severity floors, and stage metadata.

## Regression Workflow

For each v0.3 evidence change:

1. Run unit tests for the touched collector.
2. Run the eval harness in `evidence_only` mode.
3. Compare `latest.json` to the previous baseline.
4. Inspect any recall drop, false-positive increase, or Stage 2 routing change.
5. Update expected manifests only when the fixture expectation was wrong or the
   product contract intentionally changed.

Do not update baselines just to hide regressions.
