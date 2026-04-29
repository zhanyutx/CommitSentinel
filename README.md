# CommitSentinel

[中文说明](./README.zh-CN.md)

CommitSentinel is a local-first CLI for reviewing Python code changes with a LangGraph-native, LLM-required, evidence-driven specialist pipeline. It is built for AI-assisted development workflows and targets the failures that ordinary linting often misses: hallucinated APIs, logic regressions, insecure patterns, codebase inconsistency, and missing tests.

## Project Description

CommitSentinel sits between `git diff` and merge.

It ingests staged changes, a specific commit, or a patch file, reconstructs review context, runs a group of focused reviewers in parallel, and produces a structured verdict in Rich, Markdown, or JSON. The goal is not just to flag syntax or style issues, but to catch likely behavior, security, and integration problems before the change lands.

The supported runtime is intentionally narrow:

- `langgraph` is the only supported execution engine
- `crewai_impl/` remains in the repository only as legacy reference code
- Formal review requires a live LLM; tool-only mode is reserved for explicitly debugging evidence collectors

## Why CommitSentinel

AI-generated Python changes often look plausible while still being wrong in ways that are expensive to catch late:

- calling APIs that do not exist
- introducing subtle logic or edge-case regressions
- weakening security boundaries
- drifting away from surrounding project conventions
- changing behavior without updating tests

CommitSentinel is designed to make that review step local, repeatable, scriptable, and friendly to both humans and automation.

## Core Capabilities

- Reviews `--staged`, `--commit`, or `--diff` inputs from a single CLI
- Uses five specialist reviewers: logic, hallucination, security, consistency, and test coverage
- Runs on a native LangGraph `StateGraph` with fan-out, fan-in, durable resume support, conditional Stage 2 escalation, and bounded Deep-Dive review
- Collects deterministic evidence before LLM review through a shared `EvidenceBundle`
- Normalizes existing analyzer evidence plus optional Ruff and Bandit signals; tools provide evidence, not final authority
- Produces provenance-rich findings with confidence, source, evidence type, suggested fixes/tests, and uncertainty fields
- Requires a live LLM for formal review, with an explicit `--tool-only-debug` mode for evidence collector debugging
- Preserves deleted-file semantics so analyzers do not misreport normal deletions as tool failures
- Outputs Rich, Markdown, or JSON reports, including Stage 2 / Deep-Dive metadata when escalation runs
- Supports a human-in-the-loop checkpoint with stable `run_id` resume

## How It Works

1. CommitSentinel parses a staged diff, commit, or patch file into a normalized `DiffContext`.
2. It reconstructs full file context where possible so analyzers can inspect the real post-change file, not just added lines.
3. LangGraph collects deterministic evidence first, then fans out to five specialist review nodes in parallel.
4. Each specialist receives the shared evidence bundle and returns structured LLM findings with provenance.
5. An escalation gate decides whether high-risk, uncertain, cross-file, or convergent findings need bounded Stage 2 Deep-Dive.
6. A human review checkpoint can interrupt the run and later resume from disk-backed checkpoints.
7. A final verdict node scores, merges, and formats findings into a report.

## Installation

### Requirements

- Python `3.11` or `3.12`
- Git for `--staged` and `--commit` review modes
- Required for formal review: an OpenAI-compatible endpoint for live LLM review
- Optional review tools: `pylint`, `semgrep`, `ruff`, `bandit`, and `pytest` for local test signals

### Install From Source

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e .
```

### Optional Dependency Sets

| Extra | Purpose |
| --- | --- |
| `.[review-tools]` | Installs optional `pylint`, `semgrep`, `ruff`, and `bandit` analyzers |
| `.[test]` | Installs `pytest` and test helpers |
| `.[dev]` | Installs the full development dependency set for this repository |

## Quick Start

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e .[dev]

commitsentinel init
# Or start from the tracked safe example:
# cp commitsentinel.example.yaml commitsentinel.yaml
commitsentinel review --diff tests/fixtures/sample_diffs/sql_injection.patch --no-interactive
```

Review your local Git changes instead of a fixture patch:

```bash
commitsentinel review --staged
commitsentinel review --commit HEAD
```

Increase prompt diff context for a larger staged self-review without editing YAML:

```bash
commitsentinel review --staged --max-diff-lines 2000 --no-interactive
```

## Usage

### Common Commands

| Task | Command |
| --- | --- |
| Initialize config | `commitsentinel init` |
| Review staged changes | `commitsentinel review --staged` |
| Review a specific commit | `commitsentinel review --commit <sha>` |
| Review a patch file | `commitsentinel review --diff /path/to/file.patch` |
| Review a patch against a target repo | `commitsentinel review --diff /tmp/fix.patch --project-root /path/to/repo` |
| Save a stable run id | `commitsentinel review --staged --run-id my-run` |
| Resume an interrupted run | `commitsentinel resume my-run --project-root /path/to/repo` |
| Live LLM review | `commitsentinel review --staged --require-llm` |
| Debug evidence collectors without LLM | `commitsentinel review --staged --tool-only-debug` |
| Write a Markdown report | `commitsentinel review --staged --output-format markdown --output-file report.md` |
| DeepSeek V4 Flash live review | `commitsentinel deepseek-review --diff /tmp/fix.patch --no-interactive` |

### Input Modes

| Mode | When to use it | Notes |
| --- | --- | --- |
| `--staged` | Review what is about to be committed | Must run inside a Git repository |
| `--commit <sha>` | Audit an existing commit | Must run inside a Git repository |
| `--diff <file>` | Review an exported patch file | Works outside the target repo when `--project-root` is provided |

### Output and Exit Codes

- `0`: review passed
- `1`: review failed the configured threshold
- `2`: configuration, diff-loading, or runtime error

Available output formats:

- `rich`
- `markdown`
- `json`

## Configuration

Run `commitsentinel init` to generate a starter `commitsentinel.yaml`.

```yaml
llm:
  provider: "deepseek"
  base_url: "https://api.deepseek.com"
  api_key: "${DEEPSEEK_API_KEY}"
  model: "deepseek-v4-flash"
  structured_output_strategy: "auto"
  temperature: 0.1
  max_tokens: 4096

review:
  verdict_threshold: 4.0
  enable_human_in_loop: true
  require_live_llm: true
  allow_tool_only_debug: false
  output_format: "rich"
  output_file: null
  max_diff_lines: 600

tools:
  semgrep_ruleset: "p/default"
  pylint_enabled: true
  ruff_enabled: true
  bandit_enabled: true
  coverage_run_enabled: false
```

### Important Config Notes

- `COMMITSENTINEL_API_KEY` overrides the YAML API key at runtime
- `review.max_diff_lines` controls LLM prompt context, not the full local diff retained by analyzers
- `--max-diff-lines` is the recommended one-off override for large staged reviews
- `review.parallel_agents` still exists in the config model for backward compatibility, but no supported engine reads it
- `review.allow_tool_only_debug` is only for debugging evidence collectors and marks reports as incomplete
- `--engine crewai` is intentionally rejected; CommitSentinel is LangGraph-only

## LLM Modes

CommitSentinel formal review requires a live LLM.

- `--require-llm` is kept for existing scripts and now matches the default formal-review behavior
- `--tool-only-debug` runs local evidence collectors without a live LLM and marks the report as `tool-only-debug`; this is not a complete review
- `deepseek-review` loads DeepSeek credentials from environment variables and forces live review

### DeepSeek Shortcut

```bash
export DEEPSEEK_API_KEY="..."
export DEEPSEEK_BASE_URL="https://api.deepseek.com"
export DEEPSEEK_MODEL="deepseek-v4-flash"

commitsentinel deepseek-review \
  --diff tests/fixtures/sample_diffs/sql_injection.patch \
  --no-interactive
```

### Security and Secret Handling

- `commitsentinel.yaml` is local-only and ignored by git
- Use `commitsentinel.example.yaml` as the tracked safe template
- Do not commit real API keys into any config, docs, tests, shell history, bug reports, or shared transcripts
- Prefer environment variables such as `COMMITSENTINEL_API_KEY` or `DEEPSEEK_API_KEY`

## Development and Verification

### Clean Install Smoke Tests

```bash
bash scripts/verify_clean_install.sh minimal
bash scripts/verify_clean_install.sh review-tools
```

What they verify:

- `minimal` installs the repository into an isolated temporary virtual environment and runs a basic review flow
- `review-tools` ensures optional analyzers are installed and actually available to the review pipeline

### Run Tests

```bash
pytest
```

## Repository Layout

```text
commitsentinel/              Core CLI, diff parsing, graph runtime, models, reports, and tools
tests/                       Unit tests and sample diff fixtures
scripts/                     Helper scripts such as clean-install verification
crewai_impl/                 Archived prototype code kept only for historical reference
commitsentinel.example.yaml  Safe example config; copy to ignored commitsentinel.yaml for local use
```

## Documentation

- `docs/llm_required_v0_2_plan/`: v0.2 implementation notes for the completed LLM-required, evidence-driven review engine upgrade.
- `docs/llm_required_v0_3_plan/`: planning docs for the next product-grade iteration; this is a future plan, not completed implementation.
- README, inline help, tests, and `crewai_impl/README.md` remain the maintained public documentation surfaces.

## Project Status

CommitSentinel v0.2 is complete: formal reviews require live LLM judgment, deterministic collectors feed a shared evidence layer, findings carry provenance, and the LangGraph pipeline can escalate selected reviews into bounded Deep-Dive analysis. The repository still contains some legacy experimental files for historical context, but the supported production path is the native LangGraph engine exposed through the `commitsentinel` CLI.
