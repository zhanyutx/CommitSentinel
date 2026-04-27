# Security Policy

CommitSentinel is a local-first code review tool. Please do not include real API keys, tokens, private keys, or other credentials in issues, pull requests, examples, logs, or screenshots.

## Reporting a Vulnerability

If you find a security issue, please report it privately to the project maintainer instead of opening a public issue with exploit details or secrets.

## Secret Handling

- Keep `commitsentinel.yaml` local; it is ignored by git.
- Use `commitsentinel.example.yaml` as the tracked safe template.
- Prefer environment variables such as `COMMITSENTINEL_API_KEY` or `DEEPSEEK_API_KEY` for provider credentials.
- Rotate any credential that was accidentally committed or shared.
