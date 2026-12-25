# Contributing to ATLAS

Thank you for helping improve ATLAS. Contributions to code, documentation, tests, and examples are welcome.

## Get started

1. Read the [README](README.md), [architecture](docs/architecture.md), and [roadmap](docs/roadmap.md).
2. Follow the local setup instructions in the README.
3. Look for an existing issue before opening one. Start with a `good first issue` if you are new.
4. Use one of the repository's GitHub issue templates when opening a new issue:
   - [Bug report](.github/ISSUE_TEMPLATE/bug_report.yml) for reproducible defects
   - [Feature request](.github/ISSUE_TEMPLATE/feature_request.yml) for new capabilities
   - [Documentation improvement](.github/ISSUE_TEMPLATE/documentation.yml) for docs fixes
   - [General / Contributor Issue (Markdown)](.github/ISSUE_TEMPLATE/issue_template.md) for scoped contributor tasks (specify area, difficulty level, acceptance criteria, and the local-first/security checklist)

## Fork and create a branch

1. Fork the ATLAS repository on GitHub.
2. Clone your fork to your computer.
3. Create a branch in your fork for the issue you are working on.

Replace `YOUR-USERNAME` with your GitHub username.

```powershell
git clone https://github.com/YOUR-USERNAME/Atlas.git
cd Atlas
git switch -c fix/short-description
```

## Work on a change

- Keep each pull request focused on one change.
- Follow the existing Python and TypeScript conventions.
- Keep ATLAS local first and avoid paid services or required cloud dependencies.
- Add or update tests for behavior changes. Update the relevant documentation when behavior or setup changes.
- Use fictional examples and keep personal material out of contributions.
- Follow the [AI usage rules](AI_POLICY.md) and [code of conduct](CODE_OF_CONDUCT.md).

## Verify and submit

Run the relevant checks before opening a pull request. The README describes the project checks, and on Windows `scripts/check.ps1` runs the configured suite.

Commit your changes on your branch and push it to your fork. For example, replace the file path and branch name with your own.

```powershell
git add path/to/changed-file
git commit -m "Describe the change"
git push -u origin fix/short-description
```

On GitHub, open a pull request from your fork's branch to the original ATLAS repository's default branch using [PULL_REQUEST_TEMPLATE.md](.github/PULL_REQUEST_TEMPLATE.md). Complete every section (`Summary`, `Related issue`, `Verification`, `Review checklist`, and `AI assistance`), link the issue when one exists, and report only the checks you actually ran. See the [pull request guide](docs/pull-request-guide.md) for review expectations.

By submitting a contribution, you agree to contribute it under the terms of the [Apache License 2.0](LICENSE), unless you clearly identify separately licensed material for maintainer review.
