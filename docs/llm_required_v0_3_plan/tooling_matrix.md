# v0.3 Tooling and Evidence Matrix

CommitSentinel v0.3 should expand deterministic evidence without changing the
authority model. Tools and static collectors produce evidence. The LLM reviewer
decides whether that evidence supports a finding under the prompt contract.

## Integration Policy

1. Every collector returns normalized evidence or warnings.
2. Missing optional tools degrade to warnings unless explicitly configured as
   required.
3. Tool output is not a final finding by itself.
4. Evidence must retain source, category, location, confidence, and raw rule/code
   identifiers when available.
5. Collectors should prefer changed files and impacted files over whole-repo
   scans.
6. Default tests should mock external tool execution or parse canned output.

## Existing v0.2 Evidence Sources

| Source | Current Role | v0.3 Role | Priority |
| --- | --- | --- | --- |
| Pylint | Python lint/logic signal | Keep as lower-priority quality evidence | P2 |
| Ruff | Fast lint evidence | Keep for syntax, undefined names, import, bugbear-style evidence | P1 |
| Semgrep | Security evidence | Keep and enrich with rule metadata where available | P1 |
| Bandit | Python security evidence | Keep for Python sink/risk evidence | P1 |
| Secret scanner | Added-line secret hints | Keep as high-priority secret exposure evidence | P0 |
| Import/signature/attribute checkers | API compatibility evidence | Keep and combine with symbol/callsite evidence | P0 |
| Static test coverage signals | Missing test references | Extend into test intent and test quality signals | P0 |

## New Deterministic Collectors

| Collector | Output | Trigger | LLM Value | Priority |
| --- | --- | --- | --- | --- |
| Changed-symbol extractor | `symbol_changes` | Python changed files | Names the changed API surface and supports all downstream collectors | P0 |
| Behavior collector | `behavior_changes` | Changed symbols and AST summaries | Gives logic/test/security reviewers concrete before/after behavior evidence | P0 |
| Callsite collector | `callsite_impacts` | Public symbol or signature changes | Shows likely impacted local callers and focuses Stage 2 | P0 |
| Security flow hints | `ToolEvidence(category="security_flow")` | Source/sink/sanitizer patterns in changed paths | Helps security reviewer reason about reachability | P1 |
| Test quality collector | `test_signals` | Production and test files changed together | Distinguishes meaningful tests from weak or unrelated test edits | P1 |
| Evidence compressor | Prompt evidence slices | Every review | Controls prompt cost and records omitted evidence | P0 |

## Optional Stronger Tools

| Tool | Evidence Category | Default | Trigger | Notes |
| --- | --- | --- | --- | --- |
| Pyright | type, api_compat, import | Optional, recommended first type checker | Python changed files or config enabled | JSON output is convenient for parsing. Strong value for hallucinated API and signature drift. |
| Mypy | type, api_compat | Optional alternative or complement | Python changed files or config enabled | Common in Python projects. Text output parsing is more brittle unless using structured output options. |
| pip-audit | dependency_security | Optional | Dependency file changed or explicit config | Do not scan on every small code diff by default. Evidence only, not final CVE verdict. |
| Radon | complexity, maintainability | Optional low priority | Changed Python files | Useful for complexity deltas. Should rarely affect severity directly. |
| Vulture | dead_code, refactor_risk | Optional low priority | Refactor/delete-heavy diffs | Can be noisy. Use as weak evidence unless corroborated. |
| deptry | dependency_hygiene | Optional low priority | Dependency/config diffs | Useful for missing/unused dependency hints. |

## Suggested Config Shape

This is a planning sketch, not current config:

```yaml
tools:
  semgrep_ruleset: "p/default"
  pylint_enabled: true
  ruff_enabled: true
  bandit_enabled: true
  coverage_run_enabled: false

  pyright_enabled: false
  mypy_enabled: false
  pip_audit_enabled: false
  radon_enabled: false
  vulture_enabled: false

  optional_tools_required: false
  max_tool_runtime_seconds: 30
  max_indexed_files: 1000
  max_indexed_bytes: 5000000

evidence:
  max_prompt_items_per_reviewer: 40
  max_prompt_chars_per_reviewer: 16000
  include_omitted_counts: true
  stable_evidence_ids: true

stage2:
  enabled: true
  max_focus_files: 8
  max_focus_symbols: 12
  callsite_impact_threshold: 1
  behavior_change_threshold: 1
  medium_signal_convergence_threshold: 2
```

## Tool Priority by Reviewer

| Reviewer | Highest-Value Evidence | Lower-Priority Evidence |
| --- | --- | --- |
| `logic_auditor` | behavior changes, symbol changes, callsite impacts, exception/control-flow evidence | style lint, generic complexity |
| `hallucination_hunter` | import/signature/attribute, Pyright/Mypy, changed symbols, callsite arity evidence | style lint |
| `security_scanner` | Semgrep, Bandit, secret scanner, source-to-sink hints, dependency CVEs | generic complexity |
| `consistency_checker` | local code pattern samples, naming patterns, repeated repo conventions | most security/type evidence |
| `test_coverage_assessor` | behavior changes, callsite impacts, test quality signals, coverage/test references | style lint |
| `deep_dive` | focus symbol evidence, callsite impacts, convergent signals, Stage 1 conflicts | unrelated low-priority tool noise |

## Parser and Degraded-Mode Requirements

Each optional tool wrapper should have tests for:

- tool missing
- timeout
- invalid output
- valid empty output
- valid finding output
- deleted file or non-Python file behavior where applicable

The evidence collection node should catch unexpected collector failures and turn
them into warnings. A collector failure should not crash a formal review unless
the user explicitly configured that tool as required.

## Severity Mapping Guidance

Tool severity should be mapped conservatively:

- Secret exposure, code execution, and direct injection sinks may map to
  `critical` evidence when tied to added lines.
- Type/API incompatibility likely to fail at runtime maps to `high` or `medium`
  evidence depending on confidence and callsite proof.
- Complexity, dead code, style, and maintainability tools usually map to `low`
  or `info` evidence.
- Dependency CVE severity should preserve upstream severity in evidence but the
  LLM must consider whether the diff introduced or upgraded the dependency.

## Tools Not Recommended for v0.3

- Commercial hosted review APIs without a clear product integration story.
- Whole-repo heavyweight analyzers that cannot be bounded by changed files or
  config limits.
- Tools that require network access in default tests.
- Any collector that needs secrets or local credential values in docs, fixtures,
  or test logs.
