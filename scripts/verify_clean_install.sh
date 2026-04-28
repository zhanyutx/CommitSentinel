#!/usr/bin/env bash

set -euo pipefail

MODE="${1:-minimal}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
WORKDIR="$(mktemp -d)"
PATCH_PATH="${REPO_ROOT}/tests/fixtures/sample_diffs/clean.patch"
REPORT_PATH="${WORKDIR}/commitsentinel-report.json"

cleanup() {
  rm -rf "${WORKDIR}"
}

trap cleanup EXIT

case "${MODE}" in
  minimal|review-tools)
    ;;
  *)
    echo "Usage: $0 [minimal|review-tools]" >&2
    exit 2
    ;;
esac

python3 -m venv "${WORKDIR}/venv"
source "${WORKDIR}/venv/bin/activate"

export PIP_DISABLE_PIP_VERSION_CHECK=1
python -m pip install "${REPO_ROOT}"
if [[ "${MODE}" == "review-tools" ]]; then
  python -m pip install "${REPO_ROOT}[review-tools]"
fi

pushd "${WORKDIR}" >/dev/null
python -m commitsentinel --version
commitsentinel --version

# Clean-install smoke tests must not spend live LLM tokens or depend on external API availability.
# Use a dummy key plus explicit tool-only-debug mode to verify installation, CLI wiring, diff parsing,
# report generation, and optional analyzer availability without calling DeepSeek.
export DEEPSEEK_API_KEY="${DEEPSEEK_API_KEY:-SK-DUMMY}"
python -m commitsentinel review \
  --diff "${PATCH_PATH}" \
  --project-root "${REPO_ROOT}" \
  --no-interactive \
  --tool-only-debug \
  --output-format json \
  --output-file "${REPORT_PATH}"
popd >/dev/null

if [[ "${MODE}" == "review-tools" ]]; then
  python -c '
import json
import sys
from pathlib import Path

report = json.loads(Path(sys.argv[1]).read_text())
warnings = report.get("tooling_warnings", [])
blocked = [
    warning for warning in warnings
    if "pylint not found" in warning or "Semgrep not found" in warning
]
if blocked:
    raise SystemExit(
        "review-tools smoke unexpectedly reported missing optional analyzers:\n"
        + "\n".join(blocked)
    )
' "${REPORT_PATH}"
fi

echo "verify_clean_install: ${MODE} passed (tool-only-debug)"
