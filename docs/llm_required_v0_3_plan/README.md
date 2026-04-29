# CommitSentinel LLM-Required v0.3 Product-Grade Plan

This folder plans the next iteration after v0.2. It is a plan, not a claim that
v0.3 has already been implemented.

v0.2 established the core product direction: formal reviews require a live LLM,
deterministic tools feed a shared `EvidenceBundle`, specialist prompts enforce
evidence-backed findings, and Stage 2 deep-dive runs only when an escalation gate
requires it.

v0.3 should make that system more product-grade. The focus is not adding more
reviewer personas. The focus is making deterministic evidence more complete,
making review quality measurable, controlling cost and latency, and stabilizing
the external report/config contract.

## Positioning

The product contract remains:

> Deterministic collectors provide compact, traceable evidence. The LLM performs
> bounded judgment over that evidence. Tools are evidence sources, not final
> authority.

This matters for v0.3 because stronger tools and richer static analysis can
increase both signal and noise. v0.3 should preserve human-readable provenance,
avoid turning every tool warning into a finding, and keep the final verdict tied
to cited evidence.

## v0.3 Themes

1. More complete deterministic evidence:
   - Populate `behavior_changes` for validation, exception, return, default, and
     public contract changes.
   - Populate `callsite_impacts` for changed symbols with local callers.
   - Improve changed-symbol extraction and stable symbol IDs.
   - Add lightweight source-to-sink security hints.
   - Add test intent and test quality signals, not just "test exists" signals.

2. Optional stronger tools:
   - Add Pyright or Mypy evidence for type/API compatibility.
   - Add dependency vulnerability evidence with pip-audit or a similar tool.
   - Treat Radon and Vulture as lower-priority optional signals.

3. Real evaluation harness:
   - Add expected-findings manifests for fixtures.
   - Score precision, recall, F1, evidence coverage, and Stage 2 routing.
   - Compare LLM-on, LLM-off/evidence-only, and regression-baseline runs.
   - Emit stable JSON output suitable for a dashboard.

4. Cost and performance controls:
   - Add evidence compression budgets with reviewer-specific slices.
   - Make Stage 2 routing thresholds configurable and observable.
   - Log token, latency, model, and approximate cost metadata without secrets.

5. Product hardening:
   - Document configuration and tool installation clearly.
   - Add CI matrix coverage for minimal and review-tools environments.
   - Add optional live-LLM smoke tests that are never required for default CI.
   - Stabilize report schema fields and compatibility expectations.

## Files

- `architecture_plan.md`: target v0.3 architecture and component boundaries.
- `implementation_plan.md`: phase-by-phase implementation plan with acceptance
  tests.
- `tooling_matrix.md`: deterministic collectors, optional tools, priorities,
  and integration policy.
- `codex_prompts.md`: copy-pasteable Codex prompts for each implementation
  phase.
- `evaluation_plan.md`: concrete fixture manifest, scoring, modes, and JSON
  dashboard plan.

## Recommended Implementation Order

1. Build the evaluation harness first so every later change can be measured.
2. Add stable evidence IDs, dedupe keys, and compression budgets.
3. Improve changed-symbol extraction.
4. Add `behavior_changes` and `callsite_impacts` collectors.
5. Add source-to-sink security hints and test intent/test quality signals.
6. Add optional Pyright/Mypy and dependency vulnerability collectors.
7. Add cost/performance logging and configurable Stage 2 thresholds.
8. Harden report/config docs and CI.

## Success Criteria

v0.3 should be considered ready when:

- The v0.3 fixture suite has expected-findings manifests and scored JSON output.
- `behavior_changes` and `callsite_impacts` are populated for representative
  fixtures that currently only produce baseline evidence.
- Optional tools degrade to warnings when missing and never block formal review
  unless explicitly configured as required.
- Review reports include stable schema/version metadata and cost/performance
  metadata without exposing credentials.
- Stage 2 routing is explainable with thresholds, trigger counts, and focus
  files/symbols.
- Default tests do not require network access, external API credentials, or live
  LLM calls.

## Non-Goals

- Do not replace LLM review with deterministic tools.
- Do not give the LLM arbitrary shell access.
- Do not require every optional tool for normal use.
- Do not turn v0.3 into a broad multi-language rewrite. Python remains the
  primary implementation target for this iteration.
