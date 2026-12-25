# Suggested contributor issues

These are candidates for the issue tracker. Check existing issues first, then open any candidate using the Markdown template ([issue_template.md](../.github/ISSUE_TEMPLATE/issue_template.md)) with its area, suggested level, proposed scope, acceptance criteria, and local-first security checklist.

## First contribution

Use the `good first issue` label for small tasks with clear instructions.

| Candidate | Acceptance criteria |
| --- | --- |
| Wire topbar System Notices bell in `AppShell.tsx` | Bell badge and popover list real pending approvals & failed scheduled runs with links to `Tasks` / `Activity` and Vitest coverage. |
| Replace deprecated `HTTP_422_UNPROCESSABLE_ENTITY` constants | All backend modules use `HTTP_422_UNPROCESSABLE_CONTENT` with zero `StarletteDeprecationWarning` in `pytest`. |
| Clarify Windows setup steps | A new contributor can identify each prerequisite and the directory for each command. |
| Add an ATLAS glossary | Explain projects, evidence, agents, and workflows with short examples. |
| Improve the Projects empty state | An empty workspace displays a clear next step. |

## Beginner

| Candidate | Acceptance criteria |
| --- | --- |
| Test chat error messages in the UI | Tests cover a failed response and verify the displayed message. |
| Improve Research loading feedback | Loading and empty results have distinct messages. |
| Document frontend commands | Describe development, typecheck, test, and build commands. |

## Intermediate

| Candidate | Acceptance criteria |
| --- | --- |
| Add non-secret JSON workspace export in `Settings` | `GET /api/v1/system/export` + Settings UI exports structured tasks/projects/decisions/artifacts with zero credential/path leaks and tests. |
| Cross-platform Linux/macOS launcher & `DATA_DIR` defaults | Portable `Settings.data_dir` default plus `scripts/dev.sh` and `scripts/check.sh` passing cleanly on Linux/macOS. |
| Add schedule history filters | Users can filter runs by status and clear the filter. Include tests. |
| Improve citation navigation | A citation opens the corresponding document location when available. |
| Cover interrupted chat streams | Partial responses show the correct status after a stream ends early. |

## Advanced

| Candidate | Acceptance criteria |
| --- | --- |
| Add allow-listed, harness-gated local MCP adapter | `stdio`-only MCP loader registers tools before `ToolRegistry.freeze()`, enforces `read_only` default, `payload_hash` approvals, timeouts, redaction, and security tests. |
| Build a local retrieval evaluation suite | Provide repeatable queries, relevance judgments, and a comparison report. |
| Improve workflow progress reporting | Show meaningful progress for paused and resumed runs with tests. |
| Create a local performance benchmark | Document repeatable chat and retrieval measurements and their limits. |

Break advanced work into milestones with a maintainer before assigning it.
