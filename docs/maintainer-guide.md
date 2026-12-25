# Maintainer guide

The repository owner sets the project direction and appoints maintainers. Maintainers triage issues, review contributions, and prepare releases. A maintainer makes the final decision on merges.

## Triage

Ensure new issues follow the repository templates in `.github/ISSUE_TEMPLATE/` (such as [issue_template.md](../.github/ISSUE_TEMPLATE/issue_template.md), `bug_report.yml`, `feature_request.yml`, or `documentation.yml`). Check for duplicates, clarify the problem and acceptance criteria, and label issues by area and difficulty (`good first issue`, intermediate, advanced). Discuss larger or security-sensitive proposals before assigning them.

## Review

Use the [pull request guide](pull-request-guide.md) to review scope, tests, documentation, and contributor notes. Ask for changes with specific reasons. Record architectural decisions in `docs/decisions.md` when appropriate.

## Releases

1. Review the changes since the previous release.
2. Run the documented project checks and record their results.
3. Update the version and release notes as appropriate.
4. Review the contents intended for publication, including third party attribution and private material.
5. Publish the release when the maintainer approves it.

## Mentoring

Give contributors a clear scope, a point of contact, and feedback on their first changes. For longer projects, agree on milestones and regular check ins.
