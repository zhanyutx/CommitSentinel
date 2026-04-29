# v0.3 Architecture Plan

This document describes the target architecture for the iteration after v0.2.
It assumes the v0.2 baseline is complete: LLM-required formal review,
`EvidenceBundle`, evidence collection before specialist reviewers, Ruff/Bandit
evidence, finding provenance fields, prompt contracts, escalation gate, bounded
Deep-Dive, and v0.2 fixtures.

The v0.3 goal is product hardening. The review engine should become more
measurable, more predictable, and richer in deterministic evidence without
changing the core responsibility split:

```text
Deterministic collectors -> compact evidence
LLM specialists/deep-dive -> bounded judgment
Verdict/report layer -> stable user contract
```

## Current Baseline

The current engine shape is:

```text
Diff Parsing
  -> evidence_collection
  -> Stage 1 specialist reviewers
  -> escalation_gate
  -> optional deep_dive
  -> human_in_the_loop
  -> verdict/report
```

Key modules already exist:

- `commitsentinel/models/evidence.py`
- `commitsentinel/tools/evidence_collectors.py`
- `commitsentinel/graph/nodes/evidence.py`
- `commitsentinel/graph/nodes/escalation.py`
- `commitsentinel/graph/agents/deep_dive.py`
- `commitsentinel/graph/prompts.py`
- `commitsentinel/models/findings.py`
- `commitsentinel/models/verdict.py`

v0.3 should extend these seams rather than introduce a second review engine.

## Target Flow

```text
User / CLI
  |
  v
Diff Parsing + DiffContext
  |
  v
Evidence Collection Layer
  |-- changed-symbol extractor
  |-- behavior_changes collector
  |-- callsite_impacts collector
  |-- source-to-sink security hint collector
  |-- test intent / test quality collector
  |-- existing tool collectors
  |-- optional pyright/mypy/pip-audit/radon/vulture collectors
  v
EvidenceBundle
  |
  v
Evidence Index + Compression Budgets
  |-- stable evidence IDs
  |-- dedupe keys
  |-- reviewer-specific slices
  |-- omitted-count metadata
  v
Stage 1 LLM Specialist Reviewers
  |
  v
Escalation Gate
  |-- trigger thresholds
  |-- focus files/symbols
  |-- routing rationale
  |
  | no
  v
Verdict Synthesis

  | yes
  v
Stage 2 Bounded Deep-Dive
  |
  v
Verdict Synthesis
  |
  v
Stable Report + Cost/Perf Metadata
```

The evaluation harness runs alongside this flow:

```text
Fixture patch + expected-findings manifest
  -> review/evidence run
  -> normalized report
  -> matcher/scorer
  -> aggregate JSON dashboard
```

## EvidenceBundle Evolution

The existing `EvidenceBundle` fields should remain compatible:

- `changed_files`
- `tool_evidence`
- `symbol_changes`
- `behavior_changes`
- `callsite_impacts`
- `test_signals`
- `warnings`

v0.3 should add metadata carefully, with defaults that keep old reports valid.
Recommended additions:

```python
class EvidenceLocation(BaseModel):
    file: str
    line: int | None = None
    end_line: int | None = None
    symbol: str | None = None

class EvidenceBudget(BaseModel):
    max_items: int
    max_chars: int
    omitted_count: int = 0
    omitted_by_category: dict[str, int] = {}

class EvidenceBundle(BaseModel):
    schema_version: str = "v0.3"
    evidence_ids: list[str] = []
    compression: dict[str, EvidenceBudget] = {}
    # existing fields remain
```

Individual evidence records should eventually have:

- `evidence_id`: stable within a run, deterministic for the same file/symbol/tool
  when possible.
- `dedupe_key`: stable grouping key for repeated tool messages.
- `introduced_by_diff`: whether the evidence is clearly tied to added/changed
  lines.
- `location`: optional richer location data.

These fields support reporting, eval matching, prompt citations, and dashboard
debugging. They should not be required for every collector in the first v0.3
phase.

## Changed-Symbol Extraction

The changed-symbol extractor should become the backbone for other collectors.
It should identify changed functions, methods, classes, constants, imports, and
public exports with enough context to support callsite and test analysis.

Recommended behavior:

- Parse Python post-images with `ast`.
- Use hunk line numbers to decide which AST nodes intersect changed lines.
- When old content is available from git or a fixture post/pre image, compare
  old and new signatures, decorators, return annotations, default values, and
  body-level control-flow summaries.
- Emit conservative `SymbolChange` entries with `change_type` such as
  `added`, `removed`, `body_changed`, `signature_changed`,
  `decorator_changed`, `default_changed`, `return_annotation_changed`, and
  `public_contract_changed`.

The extractor should degrade to warnings on syntax errors and should avoid
guessing when only a partial diff is available.

## Behavior Changes

`behavior_changes` should capture deterministic evidence that a reviewer can
reason over. It should not claim a bug by itself.

High-value v0.3 change types:

- `validation_weakened`: guard removed, condition broadened, or invalid input
  now accepted.
- `exception_swallowed`: broad or specific exception is caught and ignored,
  logged only, or converted to default success.
- `return_contract_changed`: return type/value shape changes, sentinel value
  changes, or `None` introduced on a path.
- `default_changed`: parameter or config default changes behavior.
- `public_api_signature_changed`: public function/method signature changes.
- `auth_or_permission_guard_changed`: authorization checks are removed,
  bypassed, or moved after a sensitive operation.
- `side_effect_order_changed`: write, delete, network, or commit operation moves
  before validation or error handling.

Each item should cite the changed symbol, file/line, before/after summary, risk,
and confidence. Confidence should be lower when the collector only sees a local
AST pattern without callsite or test evidence.

## Callsite Impacts

`callsite_impacts` should connect changed symbols to local callers. This makes
Stage 2 more useful because the Deep-Dive can focus on actual usage instead of
scanning broadly.

Recommended approach:

- Build a lightweight project symbol index for Python files under the project
  root, excluding common generated, venv, and test cache directories.
- Index imports, from-import aliases, method calls, function calls, and direct
  attribute access.
- For each changed public symbol or signature change, find likely callsites.
- Emit a `CallsiteImpact` with caller file/line, changed symbol, usage snippet,
  risk, and confidence.
- Keep the index bounded by file count and byte size config limits.

This is an impact map, not proof of a bug. A callsite with incompatible arity is
stronger evidence than a callsite that merely references a changed function.

## Source-to-Sink Security Hints

v0.3 should add lightweight source-to-sink hints for common Python risks:

- Sources: request params, headers, cookies, env vars, CLI args, file uploads,
  deserialized JSON, database records treated as untrusted.
- Sinks: SQL string execution, shell execution, path/file access, template
  rendering, dynamic import/eval, deserialization, HTTP requests.
- Sanitizers: parameterized queries, escaping helpers, path normalization,
  allowlists, type/range validators.

The collector should emit a hint when a changed path plausibly connects a source
to a sink or removes a sanitizer. It should not attempt full taint analysis in
v0.3. Security reviewers must still confirm exploitability and severity.

## Test Intent and Test Quality Signals

The current test signal baseline can identify changed functions with no obvious
tests. v0.3 should add intent and quality signals:

- Test files changed with production files.
- Tests reference changed symbols directly or indirectly.
- Assertions added, removed, weakened, or replaced by broad snapshot updates.
- Negative/error-path tests added for validation and exception behavior changes.
- Parametrized boundary cases added for numeric, string, permission, and state
  transitions.
- Tests marked skip/xfail around changed behavior.
- Mocking that bypasses the behavior under review.

The output should remain `TestSignal` compatible, with more precise
`missing_scenarios` and `weak_assertions`.

## Optional Stronger Tools

Optional tools should feed `ToolEvidence` and should be disabled or degradable
when unavailable:

- Pyright or Mypy for type, import, and attribute compatibility.
- pip-audit or similar for dependency vulnerability evidence on dependency
  file changes.
- Radon for complexity deltas.
- Vulture for dead-code/refactor hints.

No optional tool should be treated as final authority. The report should show
tooling warnings and skipped-tool reasons without failing formal review unless
the user explicitly configures a tool as required.

## Evidence Compression

v0.2 prompts already compact evidence globally. v0.3 should make compression
explicit and reviewer-aware.

Recommended policy:

- Security reviewer gets security, source-to-sink, dependency, and relevant
  validation evidence first.
- Hallucination reviewer gets type/API/import/signature/callsite evidence first.
- Logic reviewer gets behavior, symbol, branch, exception, and callsite evidence
  first.
- Test reviewer gets behavior, symbol, callsite, coverage, and test quality
  evidence first.
- Consistency reviewer gets local pattern evidence and low-priority style/tool
  evidence.

Every compressed slice should record omitted counts by category so the LLM and
report can distinguish "no evidence" from "evidence omitted by budget."

## Escalation Routing

The v0.2 escalation gate is deterministic. v0.3 should make thresholds
configurable and more observable.

Recommended additional triggers:

- `behavior_changes` include high-risk public contract changes.
- `callsite_impacts` include incompatible signature or removed return handling.
- Source-to-sink hints exist without strong sanitizer evidence.
- Test intent signals show behavior changed with no matching negative/boundary
  tests.
- Evidence compression omitted high-priority evidence due to budget.
- Multiple medium-confidence signals converge on the same symbol.

Routing output should include trigger IDs, threshold values, observed values,
and focus files/symbols. This helps the eval harness score Stage 2 behavior.

## Report and Product Contracts

v0.3 reports should remain readable while adding stable machine fields:

```python
class VerdictReport(BaseModel):
    report_schema_version: str = "v0.3"
    run_metadata: RunMetadata
    cost_summary: CostSummary | None = None
    evidence_summary: EvidenceSummary
    # existing fields remain
```

Recommended metadata:

- model/provider names, never API keys.
- token counts and latency per LLM call when available.
- approximate cost if configured with public pricing data or user-provided
  non-secret rates.
- tool versions when available.
- report schema version.
- review mode.
- evidence counts by category and source.

Stable report contracts should be tested with JSON shape assertions rather than
fragile full snapshots.

## CI and Live-LLM Smoke Tests

Default CI should run without network, secrets, or live LLM calls:

- Unit tests.
- Fixture evidence tests.
- Eval harness tests with fake/mocked LLM.
- Optional-tool parser tests with canned JSON/text output.

Live-LLM smoke tests should be opt-in:

- Triggered by an environment flag such as `COMMITSENTINEL_LIVE_LLM_SMOKE=1`.
- Skipped when required API key environment variables are absent.
- Use a tiny fixture and assert schema validity, not exact wording.
- Never print secret values.
