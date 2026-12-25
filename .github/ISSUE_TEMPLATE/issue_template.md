---
name: General / Contributor Issue (Markdown)
about: Structured Markdown template for proposing features, tasks, or improvements across ATLAS
title: "[Scope] "
labels: ["enhancement"]
---

## Summary & Problem
Describe the problem, missing capability, or improvement clearly.

## Target Area & Difficulty
- **Area:** `Frontend` / `Backend` / `Security` / `Docs` / `CI`
- **Suggested Level:** `Beginner (good first issue)` / `Intermediate` / `Advanced`

## Proposed Scope & Files Involved
- List expected changes, endpoints, UI views, or module paths (e.g. `backend/app/...`, `frontend/src/...`).

## Acceptance Criteria
- [ ] Clear user-visible or API behavior implemented cleanly (no placeholders or fabricated UI state)
- [ ] Automated tests added or updated (`pytest` / `vitest`)
- [ ] Relevant documentation updated (`README.md`, `docs/`, etc.) if behavior changes

## ATLAS Local-First & Security Checklist
- [ ] Zero paid APIs, cloud databases, or external telemetry added
- [ ] Loopback-only (`127.0.0.1`) and OS Credential Store / `.gitignore` secret hygiene respected
- [ ] Untrusted input cannot alter harness tool policies, schemas, or approvals
- [ ] Verified locally (`.\scripts\check.ps1` passes with zero errors)
