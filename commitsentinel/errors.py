"""Custom error types for CommitSentinel."""


class CommitSentinelError(Exception):
    """Base project error."""


class ConfigurationError(CommitSentinelError):
    """Raised when config loading or validation fails."""


class DiffSourceError(CommitSentinelError):
    """Raised when diff input resolution fails."""


class ToolExecutionError(CommitSentinelError):
    """Raised when an external tool fails unexpectedly."""


class EngineUnavailableError(CommitSentinelError):
    """Raised when an execution engine dependency is unavailable."""


class LiveLLMRequiredError(CommitSentinelError):
    """Raised when a command requires a real LLM call and it cannot be completed."""
