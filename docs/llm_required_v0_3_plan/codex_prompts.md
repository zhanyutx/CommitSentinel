# Codex Prompts for v0.3 Implementation

These prompts are intended for future implementation passes. Use one prompt at a
time, run the requested tests, and inspect the diff before moving to the next
phase.

Each prompt preserves the v0.2 positioning: deterministic tools produce
evidence, and LLM reviewers make bounded judgments from that evidence.

---

## Prompt 1: Add v0.3 Evaluation Harness

```text
You are working in /root/CommitSentinel.

Goal: add a v0.3 evaluation harness with expected-findings manifests and JSON
scoring output. This is the first v0.3 implementation phase so later evidence
changes can be measured.

Please implement:
1. Add commitsentinel/eval/ with Pydantic models for fixture manifests, expected
   findings, normalized report findings, case results, and aggregate metrics.
2. Add scoring logic for TP/FP/FN, precision, recall, F1, evidence coverage, and
   Stage 2 routing accuracy.
3. Add tests/fixtures/v0_3/ with at least a small manifest that references
   existing v0.2-style cases or minimal new cases.
4. Add tests/test_v0_3_eval.py with synthetic report tests. Do not call a live
   LLM.
5. If adding a CLI command, keep it small and make JSON output deterministic.

Constraints:
- Do not require network access or external API keys.
- Do not treat tool-only/evidence-only output as a formal review verdict.
- Do not modify unrelated review behavior.

Acceptance:
- .venv/bin/python -m pytest tests/test_v0_3_eval.py -q passes.
- The scorer correctly reports one true positive, one false positive, and one
  false negative in a synthetic test.
- Aggregate JSON includes precision, recall, F1, evidence coverage, and Stage 2
  routing accuracy.

Finish by summarizing changed files, tests run, and known gaps.
```

---

## Prompt 2: Add Evidence IDs and Compression Budgets

```text
You are working in /root/CommitSentinel.

Goal: make EvidenceBundle evidence easier to cite, dedupe, compress, and score.

Please implement:
1. Extend commitsentinel/models/evidence.py with backward-compatible optional
   fields for evidence_id, dedupe_key, introduced_by_diff, and compression
   metadata. Keep defaults so old payloads still validate.
2. Add a helper that assigns stable evidence IDs and dedupe keys for tool
   evidence, symbol changes, behavior changes, callsite impacts, and test
   signals when possible.
3. Add reviewer-specific evidence compression. Security should prioritize
   security/dependency/source-to-sink evidence; hallucination should prioritize
   type/API/import/signature evidence; logic should prioritize behavior/symbol/
   callsite evidence; test coverage should prioritize behavior/test/callsite
   evidence.
4. Update prompt builders to use compressed reviewer-specific evidence slices
   and include omitted counts.
5. Add tests for backward compatibility, stable dedupe keys, budget omission,
   and reviewer-specific prioritization.

Constraints:
- Do not remove existing EvidenceBundle fields.
- Do not turn tool evidence into final issues.
- Keep prompt sizes bounded.

Acceptance:
- .venv/bin/python -m pytest tests/test_evidence.py tests/test_prompts.py -q passes.
- Existing v0.2 tests continue to pass.
- Prompt tests prove omitted counts are visible when evidence exceeds budget.

Finish by summarizing changed files, tests run, and known gaps.
```

---

## Prompt 3: Improve Changed-Symbol Extraction

```text
You are working in /root/CommitSentinel.

Goal: improve deterministic changed-symbol extraction so v0.3 can support
behavior, callsite, and test-quality evidence.

Please implement:
1. Add commitsentinel/tools/symbol_collector.py or an equivalent focused module.
2. Use ast parsing and changed hunk line numbers to identify changed functions,
   async functions, methods, classes, imports, constants, and public exports.
3. When old content is available, compare signatures, decorators, annotations,
   defaults, and simple body summaries. When old content is not available, emit
   conservative post-image symbol changes with lower confidence or warnings.
4. Wire the collector into evidence collection so EvidenceBundle.symbol_changes
   is populated.
5. Add tests/fixtures/v0_3/ symbol fixtures and tests/test_v0_3_symbol_evidence.py.

Constraints:
- Prefer ast over string parsing.
- Syntax errors, deleted files, and partial diffs must not crash review.
- Do not change LLM reviewer behavior except through richer evidence.

Acceptance:
- .venv/bin/python -m pytest tests/test_v0_3_symbol_evidence.py tests/test_evidence.py -q passes.
- Signature change, body-only change, and decorator/default changes are
  distinguishable in SymbolChange output.
- Existing v0.2 fixture tests continue to pass.

Finish by summarizing changed files, tests run, and known gaps.
```

---

## Prompt 4: Add Behavior Change Evidence

```text
You are working in /root/CommitSentinel.

Goal: populate EvidenceBundle.behavior_changes with conservative deterministic
evidence for important review patterns.

Please implement:
1. Add commitsentinel/tools/behavior_collector.py.
2. Detect at least these patterns when supported by AST/diff evidence:
   validation_weakened, exception_swallowed, return_contract_changed,
   default_changed, public_api_signature_changed, auth_or_permission_guard_changed.
3. Wire the collector into evidence collection.
4. Update escalation rules so high-risk public behavior changes can trigger
   Stage 2 with clear trigger IDs and focus symbols.
5. Add tests/test_v0_3_behavior_evidence.py and focused fixtures.

Constraints:
- BehaviorChange is evidence, not a final Issue.
- Use lower confidence or warnings for ambiguous patterns.
- Style-only changes should not emit behavior changes.

Acceptance:
- .venv/bin/python -m pytest tests/test_v0_3_behavior_evidence.py tests/test_v0_2_escalation.py -q passes.
- validation_weakened and exception_swallowed fixtures populate behavior_changes.
- Public contract behavior changes trigger escalation with focus files/symbols.

Finish by summarizing changed files, tests run, and known gaps.
```

---

## Prompt 5: Add Callsite Impact Evidence

```text
You are working in /root/CommitSentinel.

Goal: populate EvidenceBundle.callsite_impacts by connecting changed public
symbols to likely local callers.

Please implement:
1. Add a bounded Python symbol index module for project files.
2. Add commitsentinel/tools/callsite_collector.py to map changed symbols and
   signature changes to likely callsites.
3. Exclude virtualenvs, caches, generated directories, and irrelevant large
   paths using config limits.
4. Wire callsite impacts into evidence collection and escalation focus logic.
5. Add tests/test_v0_3_callsite_impacts.py.

Constraints:
- Direct imports and direct function calls are enough for the first pass.
- Dynamic dispatch should be low confidence unless strongly supported.
- Large repos must respect max file/byte limits and emit warnings when capped.

Acceptance:
- .venv/bin/python -m pytest tests/test_v0_3_callsite_impacts.py tests/test_v0_2_escalation.py -q passes.
- The multi-file callsite fixture emits CallsiteImpact evidence.
- Escalation includes impacted caller files and changed symbols.

Finish by summarizing changed files, tests run, and known gaps.
```

---

## Prompt 6: Add Security Flow and Test Quality Signals

```text
You are working in /root/CommitSentinel.

Goal: add richer deterministic evidence for security reachability and meaningful
test coverage.

Please implement:
1. Add a lightweight security flow collector that identifies common sources,
   sinks, and sanitizers in changed Python paths. Emit ToolEvidence with category
   security_flow.
2. Add a test quality collector that inspects changed tests for assertions,
   negative cases, boundary cases, skip/xfail markers, broad mocks, and
   snapshot-only changes.
3. Wire both collectors into evidence collection.
4. Update prompt evidence slices so security_flow evidence reaches the security
   reviewer and test quality signals reach the test coverage reviewer.
5. Add tests/test_v0_3_security_flow.py and tests/test_v0_3_test_quality.py.

Constraints:
- Do not attempt full taint analysis.
- Do not call external services.
- Weak tests are evidence for LLM judgment, not automatic final findings.

Acceptance:
- .venv/bin/python -m pytest tests/test_v0_3_security_flow.py tests/test_v0_3_test_quality.py -q passes.
- SQL injection fixture includes source/sink/missing-sanitizer evidence.
- Sanitized query fixture avoids high-risk source-to-sink evidence.
- Snapshot-only test updates are marked as weak coverage for changed behavior.

Finish by summarizing changed files, tests run, and known gaps.
```

---

## Prompt 7: Add Optional Type, Dependency, Complexity, and Dead-Code Tools

```text
You are working in /root/CommitSentinel.

Goal: add optional stronger tool evidence while keeping default runs robust.

Please implement:
1. Add config fields for pyright_enabled, mypy_enabled, pip_audit_enabled,
   radon_enabled, and vulture_enabled. Keep conservative defaults.
2. Implement either Pyright or Mypy first as a type/API evidence collector.
   Prefer structured output when available.
3. Implement pip-audit evidence for dependency file changes or explicit config.
4. Add Radon and Vulture as low-priority optional collectors only if the change
   stays focused; otherwise leave clear TODOs and tests for config only.
5. Add parser tests using canned outputs and missing-tool tests using mocks.

Constraints:
- Missing optional tools should produce warnings, not review failures.
- Do not scan dependencies on every code-only diff by default.
- Do not convert optional tool output directly into final Issues.
- Do not require network access in tests.

Acceptance:
- .venv/bin/python -m pytest tests/test_v0_3_optional_tools.py tests/test_config.py -q passes.
- Canned type-checker and pip-audit outputs become ToolEvidence.
- Existing review-tools tests still pass.

Finish by summarizing changed files, tests run, and known gaps.
```

---

## Prompt 8: Add Cost, Performance, and Stage 2 Routing Controls

```text
You are working in /root/CommitSentinel.

Goal: make review cost, latency, evidence budgets, and Stage 2 routing observable
and configurable.

Please implement:
1. Add config for evidence budgets and Stage 2 thresholds.
2. Capture LLM call metadata when available: provider, model, structured output
   strategy, token counts, latency, and approximate cost. Never log API keys.
3. Add report models for run metadata, evidence summary, and cost summary.
4. Update JSON/Markdown/Rich reports with concise metadata.
5. Update escalation decisions to include trigger IDs, threshold values,
   observed values, and focus files/symbols.
6. Add tests for no-secret metadata, budget effects, and threshold routing.

Constraints:
- Default behavior should remain compatible with v0.2 routing unless config is
  changed.
- Do not make exact token/cost fields required when a provider does not return
  usage.
- Do not print credentials in logs, warnings, reports, or test fixtures.

Acceptance:
- .venv/bin/python -m pytest tests/test_v0_3_cost_perf.py tests/test_v0_3_escalation_thresholds.py -q passes.
- Report JSON includes schema version, evidence summary, and cost/perf metadata.
- Stage 2 threshold tests can force or suppress borderline escalation.

Finish by summarizing changed files, tests run, and known gaps.
```

---

## Prompt 9: Harden Product Docs, Config, CI, and Report Contracts

```text
You are working in /root/CommitSentinel.

Goal: harden the product surface for v0.3.

Please implement:
1. Update README.md and README.zh-CN.md to document LLM-required review,
   tool-only debug mode, v0.3 evidence collectors, optional tools, and eval
   harness usage.
2. Add or update docs/configuration.md and docs/report_schema.md with config
   defaults, environment variables, report fields, and compatibility notes.
3. Add report schema contract tests that assert stable JSON shape without
   overfitting to wording.
4. Add CI matrix coverage if this repo has CI: minimal install, review-tools
   install, and optional live-LLM smoke test gated by environment flags.
5. Ensure live-LLM smoke tests skip cleanly when credentials are absent.

Constraints:
- Do not include secrets or local credential values.
- Do not make live LLM calls in default CI.
- Keep docs accurate about what is implemented versus planned.

Acceptance:
- .venv/bin/python -m pytest tests/test_v0_3_report_contract.py tests/test_config.py -q passes.
- README/config docs describe all new config fields.
- Live-LLM smoke test is opt-in and skipped by default.

Finish by summarizing changed files, tests run, and known gaps.
```
