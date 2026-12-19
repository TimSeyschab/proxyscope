# ProxyScope agent instructions

- Work against `develop`; keep changes focused and preserve the architecture
  boundaries documented in `docs/architecture/README.md`.
- Python 3.13 and Poetry 2.x are required. Follow the established code style
  and test patterns. Use local mocks and synthetic data; never capture real
  credentials or traffic or contact real upstream targets for testing.
- Automated issue work requires the native Todo status and the explicit
  `ai-agent` label. Do not autonomously change security-sensitive proxy/TLS,
  certificate, credential or privacy behavior.
- Changes may span all application layers, tests, documentation, examples
  and schemas. Keep schema updates compatible and covered by tests; breaking
  schema changes require human review before implementation.
- Do not change dependencies, workflows, agent rules or build configuration;
  do not lower coverage or skip existing checks.

Validation (same checks as CI):

```sh
poetry install --no-interaction
poetry check
poetry run ruff format --check proxyscope tests scripts
poetry run ruff check proxyscope tests scripts
poetry run pyright
poetry run coverage run -m pytest tests -q
poetry run coverage report
poetry run coverage json -o coverage.json
poetry run python scripts/check_branch_coverage.py coverage.json
poetry build
```

Open draft PRs only, with the original issue linked and actual test results.
