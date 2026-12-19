# AI issue automation

These GitHub Agentic Workflows use Codex via the OpenAI API; no Copilot
subscription is required.

## Enable

1. Review and merge the workflow PR into `develop`.
2. Set repository Actions secret `OPENAI_API_KEY` (or `CODEX_API_KEY`).
   API billing is separate from ChatGPT. Set a project budget and monitor usage.
3. Allow GitHub Actions to create pull requests in Settings → Actions → General.
   Keep approvals and branch protection enabled. The generated PR may require
   approval to run CI if GitHub's token recursion protection applies.
4. The Initialize agent label workflow creates `ai-agent` on merge. If needed,
   run that workflow manually from `develop`, or run:
   `gh label create ai-agent --color 7057ff --description "Maintainer authorizes AI coding on a Todo issue"`.
5. Run the triage workflow manually on the default branch to assess the existing
   backlog. It evaluates up to three issues per run, and also runs daily and on
   new or updated issues. Monitor Actions runs, reports, and cost.
   Optionally set `GH_AW_MODEL_AGENT_CODEX` and `GH_AW_MODEL_DETECTION_CODEX`
   as repository Actions variables to models accessible to your API project.

## Ticket lifecycle

- **Backlog:** triage evaluates completeness, priority, risks and complexity.
  It posts an assessment; only actionable issues move to **Todo**.
- **Todo:** a maintainer may add `ai-agent` to opt in to coding. It is separate
  from status and never added by triage. The previous
  `ready-for-implementation` label is not used or modified.
- A coding run checks the current native issue status, opt-in label, open state,
  and absence of human assignees before invoking Codex. Only one candidate is
  selected per run. It reacts to status changes and label additions and polls
  every six hours as a fallback (including changes made by GITHUB_TOKEN).
- **In progress:** the linked draft PR moves the issue automatically.
- **In review:** mark the linked PR ready for review after checking its tests.
- **Done:** merging the linked PR into the default branch closes the issue.
  No AI workflow grants itself merge permissions.
- For an unsuitable or failed task, the agent comments instead of producing
  a PR. Remove the opt-in label to pause automatic retries; remove it from any
  completed or deferred task before reopening. Check for related open PRs
  before manually retrying. Changing status/label during a running job is not
  an atomic cancellation; cancel the Actions run if authorization is withdrawn.

Native GitHub issue statuses are a preview API. Both workflows select issues
through a read-only REST job using API version `2026-03-10`, not the MCP
issue tools (which may omit planning status). Missing status is never treated
as eligible. No Project board or Projects token is needed. The selection job
excludes bot-authored issues and issues labeled `agentic-workflows`. Scheduled
triage skips issues with an existing bot assessment; issue edit/reopen events
can trigger reassessment. No candidate means Codex is skipped.

Safe outputs require a successful agent run and successful threat detection.
Before publication, a separate REST check confirms the selected issues are
still eligible and validates the requested comment/status targets and coding
PR link against the selected issue numbers. This is a conservative batch gate:
if one selected triage issue is no longer eligible, publication is blocked.
This check is not atomic with the subsequent API writes; cancel running jobs
when revoking authorization.

The coding agent may propose changes throughout `proxyscope/`, `tests/`,
`docs/`, `examples/`, `schemas/` and `README.md`. This allows fixes spanning
application, adapters, contracts and components. The safe-output allowlist
limits PR changes, not repository reads. Protected files remain blocked except
README; dependencies, CI workflows and agent instructions cannot be changed.

The agent instructions prohibit autonomous changes to security-sensitive
proxy behavior and breaking schema changes. These semantic restrictions
are not path-based enforcement: the maintainer must review the draft PR,
especially changes to networking, certificate handling and configuration.
The existing CI validation checks remain required.

## Dependency caching

CI and the Coding Agent use separate exact-key Poetry package-download caches.
The keys include OS, architecture, Python, Poetry, and the dependency manifests.
Poetry 2.3.2 matches the version that generated poetry.lock. The cache paths
contain package artifacts/metadata only; virtual environments are not cached.
CI only publishes a cache on pushes to develop/main, before tests. The coding
workflow warms and saves its isolated cache on develop before Codex starts, then
reuses downloads inside the sandbox. It does not publish agent-modified files
back into that cache. Both flows still execute poetry install on every run.
Triage and label initialization do not install project dependencies.

## Maintenance

Install the gh-aw CLI version used for compilation:

```sh
gh extension install github/gh-aw@v1.4.8
gh aw compile
```

Commit both Markdown sources and generated lock files; never edit a lock file
by hand. Workflows are separated to avoid giving triage code-write permission.
