"""Project-wide constants."""

DEFAULT_CONFIG_FILENAME = "commitsentinel.yaml"
ENV_API_KEY = "COMMITSENTINEL_API_KEY"
DEEPSEEK_ENV_API_KEY = "DEEPSEEK_API_KEY"
DEEPSEEK_ENV_BASE_URL = "DEEPSEEK_BASE_URL"
DEEPSEEK_ENV_MODEL = "DEEPSEEK_MODEL"
DEEPSEEK_DEFAULT_BASE_URL = "https://api.deepseek.com"
DEEPSEEK_DEFAULT_MODEL = "deepseek-v4-flash"
REVIEW_MODE_LIVE_LLM = "live-llm"
REVIEW_MODE_TOOL_ONLY_DEBUG = "tool-only-debug"
TOOL_ONLY_DEBUG_WARNING = (
    "TOOL-ONLY DEBUG MODE: no live LLM was used. This is not a complete review; "
    "use it only to debug evidence collectors."
)
