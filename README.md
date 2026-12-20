# proxyscope

`proxyscope` is an HTTP/HTTPS debugging proxy with shared traffic processing
and optional runtime components.

## Capabilities

- HTTP forwarding, HTTPS tunnels, and optional TLS interception with a local CA.
- Traffic rules for static responses, header changes, and body rewrites.
- Mock scenarios backed by the shared traffic-rule engine.
- Application services for captured traffic, response editing, replay, and session export.
- Runtime events with optional persistent history.

The optional terminal UI inspects and exports traffic and edits the attached
runtime configuration. The CLI starts the proxy and accepts startup options.

## Install And Run

Development requires Python 3.13 or newer (below 4.0) and Poetry 2.x.
From the repository root:

```bash
poetry install
poetry run proxyscope --host 127.0.0.1 --port 8080
```

For available startup options, use the CLI help:

```bash
poetry run proxyscope --help
```

Point a client at the proxy:

```bash
curl -x http://127.0.0.1:8080 http://example.com/
```

Stop the CLI with Ctrl+C.

Enable the terminal UI in the runtime configuration, then start
the proxy normally:

```bash
poetry run proxyscope --config ./runtime-config.json
```

Add `tui` to `components.enabled` to activate the TUI. The Traffic tab shows
the latest 50 matching exchanges and their request and response details. Host,
method, status and text filters work together. Use **Export JSON** or **Export
HAR** to write all matching exchanges currently retained in the journal to the
path entered in the export field.

Below 110 columns or 28 lines, Traffic uses the full width for the list.
Press **Enter** for details, **r** for the request or **s** for the response,
and **Escape** to return to the same row. **Ctrl+F** opens the filters and
**Ctrl+E** opens export controls; **Escape** hides the controls again. Active
filters remain indicated above the list. The table shows relative paths and
queries; details and exports retain full URLs.

The other tabs show runtime events, logs, mockserver rules and configuration.
With a configuration file attached, use the JSON editor and **Ctrl+S** to save
settings, traffic rules and mock scenarios. Startup-only settings take effect
after a restart. Replay, session save/load, the old command prompt and shortcuts,
and dedicated rule and mockserver controls are deferred.

## Configuration

Load a JSON runtime configuration with `--config`:

```bash
poetry run proxyscope --config ./runtime-config.json
```

A minimal configuration is:

```json
{
  "schema_version": 2,
  "settings": {}
}
```

Ready-to-run files are available as
[minimal configuration](examples/runtime-config.minimal.json) and
[complete configuration](examples/runtime-config.maximal.json).

The supported format is `schema_version: 2`. Static responses belong to traffic
rules. Mock scenarios define their own static responses, which the mockserver
projects to runtime traffic rules.

`traffic_rules` and `event_store` are global runtime concerns and therefore
live at the configuration root. `components` only contains activation and
component-owned configuration payloads.

The [configuration package](proxyscope/application/configuration) defines the
runtime validation, defaults, and persistence. The machine-readable
[JSON Schema](schemas/runtime-config.schema.json) describes the canonical file
format. `components.configurations` reserves a JSON-object payload for each
component; each component owns the syntax of its own payload. Mockserver
scenarios belong in `components.configurations.mockserver`, as described by its
[component schema](proxyscope/components/mockserver/config.schema.json). See the
[traffic-rule tests](tests/application/traffic_rules/test_traffic_rule_service.py)
for executable examples. Changes made through services that save configuration
are persisted when a configuration path is attached.

For example, a mockserver scenario is configured as:

```json
{
  "components": {
    "configurations": {
      "mockserver": {
        "scenarios": [
          {
            "id": "offline",
            "name": "Offline API",
            "enabled": false,
            "responses": [
              {"id": "health", "method": "GET", "url": "https://api.example.test/health", "status": 503, "body": "offline"}
            ]
          }
        ]
      }
    }
  }
}
```

### Upgrade from version 1

The rewrite requires `schema_version: 2`. Version 1 and unversioned files fail
validation before startup and are left intact. Start from the
[minimal configuration](examples/runtime-config.minimal.json), copy the settings
you still need, and move legacy `policies` and `policy_shortcuts` to
`traffic_rules`. Changing the version number alone leaves the legacy fields
invalid.

For example, this version 1 static response shortcut:

```json
{
  "schema_version": 1,
  "settings": {},
  "policy_shortcuts": [
    {
      "name": "local-health",
      "match": "GET http://api.example.test/health",
      "respond": {"status": 204}
    }
  ]
}
```

becomes this version 2 traffic rule:

```json
{
  "schema_version": 2,
  "settings": {},
  "traffic_rules": [
    {
      "id": "local-health",
      "phase": "respond",
      "match": {"methods": ["GET"], "url": "http://api.example.test/health"},
      "action": {"type": "respond", "status": 204, "reason": "No Content"}
    }
  ]
}
```

Save the new configuration to a separate file and pass it to
`proxyscope --config`.

## HTTPS Interception

For TLS interception, the client must trust the generated root certificate at
`<mitm_certs_dir>/ca/mitm-ca.crt`. Certificate material is created when MITM is
initialized. Use `--mitm off` to run HTTPS tunnels without interception.

## Architecture

See [Architecture](docs/architecture/README.md) for module responsibilities,
dependency boundaries, request processing, and component integration.

## Development Checks

The test suite contains both unittest-style and pytest-style tests; use pytest
to run the complete suite. It is included in the Poetry development dependencies.

```bash
poetry run python -m pytest tests
poetry run ruff check proxyscope tests scripts
poetry run pyright
```

CI measures both statements and branches. The combined coverage and the separate
branch coverage must each reach 81%. Branch coverage checks decision outcomes;
it does not establish full condition coverage or MC/DC for compound expressions.
The tests include independent cases for compound conditions in request filters,
configuration validation, and response editing.

```bash
poetry run coverage run -m pytest tests -q
poetry run coverage report
poetry run coverage json -o coverage.json
poetry run python scripts/check_branch_coverage.py coverage.json
poetry run coverage html
```

The HTML report is written to `htmlcov/index.html`.

Architecture boundaries are checked in
[tests/architecture](tests/architecture). The
[CI workflow](.github/workflows/ci.yml) defines the automation currently in use.

## License

MIT, see [LICENSE](LICENSE).
