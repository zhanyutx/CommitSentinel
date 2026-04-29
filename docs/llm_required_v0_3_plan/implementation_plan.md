# v0.3 Phase-by-Phase Implementation Plan

This is an implementation plan for a future coding pass. It intentionally does
not claim any v0.3 work is already complete.

The phases are ordered so quality can be measured early. Each phase should be
implemented as a small change set with focused tests. Default tests must not
require network access, live LLM credentials, or globally installed optional
tools.

## Phase 1: Evaluation Harness and Expected-Findings Manifest

### Goal

Create a real eval harness before changing evidence behavior, so v0.3 can prove
whether recall, precision, and routing improved.

### Likely Files

- `commitsentinel/eval/__init__.py`
- `commitsentinel/eval/manifest.py`
- `commitsentinel/eval/scoring.py`
- `commitsentinel/eval/runner.py`
- `tests/fixtures/v0_3/`
- `tests/test_v0_3_eval.py`
- Optional CLI entry in `commitsentinel/cli.py`

### Implementation Notes

Add expected-findings manifests for fixtures. The manifest should describe
expected category, file, symbol, severity floor, required evidence sources, and
whether Stage 2 should run. The scorer should normalize review reports and
produce case-level and aggregate metrics.

Start with existing v0.2 fixtures copied or referenced as v0.3 cases, then add
new fixtures only when the scorer is working.

### Acceptance Tests

- A manifest file validates with Pydantic.
- A synthetic report with one true positive, one false positive, and one missed
  expected finding produces correct TP/FP/FN counts.
- Eval JSON includes aggregate precision, recall, F1, evidence coverage, and
  Stage 2 routing accuracy.
- Default tests run without a live LLM.

### Suggested Command

```bash
.venv/bin/python -m pytest tests/test_v0_3_eval.py -q
```

## Phase 2: Stable Evidence IDs, Dedupe Keys, and Compression Budgets

### Goal

Make evidence easier to cite, dedupe, compress, and score.

### Likely Files

- `commitsentinel/models/evidence.py`
- `commitsentinel/graph/prompts.py`
- `commitsentinel/graph/nodes/evidence.py`
- `commitsentinel/tools/evidence_collectors.py`
- `tests/test_evidence.py`
- `tests/test_prompts.py`

### Implementation Notes

Add optional metadata fields with defaults:

- `evidence_id`
- `dedupe_key`
- `introduced_by_diff`
- richer location/span data if useful
- evidence compression metadata on `EvidenceBundle`

Create a compression helper that can produce reviewer-specific evidence slices
with max item and max character budgets. The prompt builders should use that
helper instead of only truncating raw model dumps.

### Acceptance Tests

- Existing evidence payloads still validate.
- Identical tool evidence from the same source/file/line/code gets a stable
  dedupe key.
- Prompt evidence slices prefer security evidence for the security reviewer and
  API/type evidence for the hallucination reviewer.
- Omitted evidence counts are recorded when budgets are exceeded.

### Suggested Command

```bash
.venv/bin/python -m pytest tests/test_evidence.py tests/test_prompts.py -q
```

## Phase 3: Changed-Symbol Extraction Improvements

### Goal

Improve `symbol_changes` so later collectors can reason about changed functions,
methods, classes, signatures, decorators, defaults, and public exports.

### Likely Files

- `commitsentinel/tools/symbol_collector.py`
- `commitsentinel/tools/evidence_collectors.py`
- `commitsentinel/graph/nodes/evidence.py`
- `tests/test_v0_3_symbol_evidence.py`

### Implementation Notes

Use Python `ast` and diff hunk line numbers to find changed AST nodes. When an
old file image is available, compare signatures, decorators, annotations, and
defaults. When it is not available, emit conservative post-image symbol changes
with lower confidence and a warning if needed.

Avoid ad hoc text parsing where `ast` can provide structure. Degrade on syntax
errors by adding bundle warnings.

### Acceptance Tests

- A signature-change fixture emits a `SymbolChange` with before/after signature
  when old content is available.
- A body-only change emits `body_changed`, not `signature_changed`.
- Deleted or unparsable files do not crash evidence collection.
- Symbol IDs are stable enough for eval matching across repeated runs.

### Suggested Command

```bash
.venv/bin/python -m pytest tests/test_v0_3_symbol_evidence.py tests/test_evidence.py -q
```

## Phase 4: `behavior_changes` Collector

### Goal

Populate deterministic behavior evidence for high-value review patterns.

### Likely Files

- `commitsentinel/tools/behavior_collector.py`
- `commitsentinel/tools/evidence_collectors.py`
- `commitsentinel/graph/nodes/evidence.py`
- `tests/test_v0_3_behavior_evidence.py`
- `tests/fixtures/v0_3/behavior_*.patch`

### Implementation Notes

Start with conservative AST-backed patterns:

- validation guard removed or weakened
- exception swallowed or converted to success/default
- return contract changed
- default value changed
- public signature changed
- permission/auth guard moved or removed
- side-effect operation moved before validation

Each `BehaviorChange` should include file, symbol, line, change type, before/after
summary, risk, and confidence. If a pattern is uncertain, emit lower confidence
or a warning rather than a high-confidence behavior change.

### Acceptance Tests

- `validation_weakened` fixture emits a validation behavior change.
- `exception_swallowed` fixture emits an exception behavior change.
- Public signature fixture emits a public contract behavior change and triggers
  escalation.
- Style-only fixtures do not emit behavior changes.

### Suggested Command

```bash
.venv/bin/python -m pytest tests/test_v0_3_behavior_evidence.py tests/test_v0_2_escalation.py -q
```

## Phase 5: `callsite_impacts` Collector

### Goal

Connect changed symbols to likely local callers so Stage 2 can focus on concrete
impact paths.

### Likely Files

- `commitsentinel/tools/callsite_collector.py`
- `commitsentinel/tools/symbol_index.py`
- `commitsentinel/tools/evidence_collectors.py`
- `commitsentinel/graph/nodes/evidence.py`
- `tests/test_v0_3_callsite_impacts.py`

### Implementation Notes

Build a bounded Python symbol index for project files. Exclude virtualenvs,
cache directories, generated directories, and tests when production impact is
being scored. Use AST import and call nodes to map changed symbols to likely
callers.

Start with direct imports and direct function calls. Treat method dispatch and
dynamic attribute access as lower confidence unless there is strong local
evidence.

### Acceptance Tests

- The multi-file callsite fixture emits at least one `CallsiteImpact`.
- Signature-incompatible callsites receive higher risk text than simple usage
  references.
- Large repositories respect file-count/byte-count limits and emit warnings
  instead of scanning unboundedly.
- Escalation focus files/symbols include impacted callers.

### Suggested Command

```bash
.venv/bin/python -m pytest tests/test_v0_3_callsite_impacts.py tests/test_v0_2_escalation.py -q
```

## Phase 6: Source-to-Sink Security Hints and Test Quality Signals

### Goal

Add richer deterministic evidence for two high-value reviewer questions:
"Is this security issue reachable?" and "Do the tests actually cover the changed
behavior?"

### Likely Files

- `commitsentinel/tools/security_flow_collector.py`
- `commitsentinel/tools/test_quality_collector.py`
- `commitsentinel/tools/evidence_collectors.py`
- `tests/test_v0_3_security_flow.py`
- `tests/test_v0_3_test_quality.py`

### Implementation Notes

Security flow should be a lightweight hint collector, not full taint analysis.
Track common source, sanitizer, and sink patterns inside changed functions and
nearby call paths.

Test quality should inspect changed test files and report whether assertions,
negative cases, boundary cases, skips, xfails, broad mocks, or snapshot-only
updates match the changed behavior.

### Acceptance Tests

- SQL injection fixture includes source, sink, and missing sanitizer evidence.
- Sanitized query fixture does not emit a high-risk source-to-sink hint.
- Test-only snapshot update is marked as weak coverage for a behavior change.
- Adding a negative validation test reduces or removes the matching missing test
  scenario.

### Suggested Command

```bash
.venv/bin/python -m pytest tests/test_v0_3_security_flow.py tests/test_v0_3_test_quality.py -q
```

## Phase 7: Optional Stronger Tool Collectors

### Goal

Add optional evidence from type checkers and dependency/security tools without
making default runs brittle.

### Likely Files

- `commitsentinel/config.py`
- `pyproject.toml`
- `commitsentinel/tools/pyright_tools.py` or `commitsentinel/tools/mypy_tools.py`
- `commitsentinel/tools/pip_audit_tools.py`
- `commitsentinel/tools/radon_tools.py`
- `commitsentinel/tools/vulture_tools.py`
- `commitsentinel/tools/evidence_collectors.py`
- `tests/test_v0_3_optional_tools.py`

### Implementation Notes

Prefer one type checker as the first implementation path. Pyright has convenient
JSON output; Mypy is common in Python projects. The plan can support both, but
the first PR should not implement both unless it stays small.

Dependency vulnerability scanning should only run when dependency files change
or when explicitly requested. Radon and Vulture should be low-priority optional
signals and should not drive high-severity findings by themselves.

### Acceptance Tests

- Missing optional tools produce warnings and do not fail review.
- Canned Pyright or Mypy output parses into type/API `ToolEvidence`.
- Canned pip-audit output parses into dependency/security `ToolEvidence`.
- Tool config defaults are documented and validated.

### Suggested Command

```bash
.venv/bin/python -m pytest tests/test_v0_3_optional_tools.py tests/test_config.py -q
```

## Phase 8: Cost, Performance, and Stage 2 Routing Controls

### Goal

Make review cost, latency, evidence budgets, and Stage 2 routing observable and
configurable.

### Likely Files

- `commitsentinel/config.py`
- `commitsentinel/llm.py`
- `commitsentinel/graph/prompts.py`
- `commitsentinel/graph/nodes/escalation.py`
- `commitsentinel/models/verdict.py`
- `commitsentinel/report/json_formatter.py`
- `tests/test_v0_3_cost_perf.py`
- `tests/test_v0_3_escalation_thresholds.py`

### Implementation Notes

Add config for evidence budgets and escalation thresholds. Collect per-call LLM
metadata when available: model, provider, token counts, latency, structured
output strategy, and approximate cost. Never log API keys or raw credential
values.

Stage 2 routing should report observed values and thresholds, not only a prose
reason.

### Acceptance Tests

- Report JSON includes cost/perf metadata with no secrets.
- Evidence budget config changes prompt slice size in a deterministic test.
- Stage 2 threshold config can force or suppress a borderline trigger.
- Existing v0.2 escalation behavior remains compatible at default settings.

### Suggested Command

```bash
.venv/bin/python -m pytest tests/test_v0_3_cost_perf.py tests/test_v0_3_escalation_thresholds.py -q
```

## Phase 9: Product Hardening, Config Docs, and Report Stability

### Goal

Make v0.3 usable and supportable as a product surface.

### Likely Files

- `README.md`
- `README.zh-CN.md`
- `docs/configuration.md`
- `docs/report_schema.md`
- `.github/workflows/` if the repository uses GitHub Actions
- `tests/test_v0_3_report_contract.py`

### Implementation Notes

Document review modes, required LLM behavior, tool-only debug semantics,
optional tools, environment variables, config defaults, and report schema. Add
JSON shape tests for stable fields. Add CI coverage for minimal dependencies and
review-tools dependencies.

Live-LLM smoke tests must be opt-in and skipped by default.

### Acceptance Tests

- Report schema contract tests pass.
- Default config template includes v0.3 options without secret values.
- Minimal CI test command passes without review-tools installed.
- Review-tools CI test command passes with optional tools installed or mocked.
- Live-LLM smoke test skips cleanly when credentials are absent.

### Suggested Command

```bash
.venv/bin/python -m pytest tests/test_v0_3_report_contract.py tests/test_config.py -q
```

## Recommended Commit Split

1. `test: add v0.3 evaluation harness`
2. `feat: add evidence ids and compression budgets`
3. `feat: improve changed symbol evidence`
4. `feat: collect behavior change evidence`
5. `feat: collect callsite impact evidence`
6. `feat: add security flow and test quality evidence`
7. `feat: add optional type and dependency evidence tools`
8. `feat: log review cost and routing thresholds`
9. `docs: document v0.3 config and report contracts`
