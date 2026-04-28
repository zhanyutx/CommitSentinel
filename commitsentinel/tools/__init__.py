"""Static-analysis tool wrappers."""

from commitsentinel.tools.ast_tools import ASTReport, run_ast_analysis
from commitsentinel.tools.context_tools import (
    CodebaseContext,
    NamingReport,
    extract_naming_patterns,
    sample_codebase_context,
)
from commitsentinel.tools.coverage_tools import (
    CoverageReport,
    ErrorPathSignal,
    FunctionSignature,
    TestCoverageMap,
    assess_error_path_test_gap,
    changed_function_names_from_file,
    extract_new_functions,
    find_existing_tests,
    is_support_glue_file,
    is_test_file,
    run_coverage_check,
)
from commitsentinel.tools.evidence_collectors import (
    EvidenceCollectionResult,
    collect_api_compat_evidence,
    collect_pylint_evidence,
    collect_secret_evidence,
    collect_semgrep_evidence,
    collect_test_evidence,
)
from commitsentinel.tools.import_checker import ImportReport, check_imports
from commitsentinel.tools.pylint_tools import LintReport, execute_pylint
from commitsentinel.tools.secret_scanner import SecretsReport, scan_for_secrets
from commitsentinel.tools.semgrep_tools import SemgrepReport, run_semgrep
from commitsentinel.tools.signature_checker import (
    AttributeReport,
    SignatureReport,
    check_attribute_access,
    validate_function_signatures,
)

__all__ = [
    "ASTReport",
    "AttributeReport",
    "CodebaseContext",
    "CoverageReport",
    "ErrorPathSignal",
    "EvidenceCollectionResult",
    "FunctionSignature",
    "ImportReport",
    "LintReport",
    "NamingReport",
    "SecretsReport",
    "SemgrepReport",
    "SignatureReport",
    "TestCoverageMap",
    "assess_error_path_test_gap",
    "changed_function_names_from_file",
    "check_attribute_access",
    "check_imports",
    "collect_api_compat_evidence",
    "collect_pylint_evidence",
    "collect_secret_evidence",
    "collect_semgrep_evidence",
    "collect_test_evidence",
    "execute_pylint",
    "extract_naming_patterns",
    "extract_new_functions",
    "find_existing_tests",
    "is_support_glue_file",
    "is_test_file",
    "run_ast_analysis",
    "run_coverage_check",
    "run_semgrep",
    "sample_codebase_context",
    "scan_for_secrets",
    "validate_function_signatures",
]
