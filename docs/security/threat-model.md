# ATLAS Threat Model (Phase 14)

## 1. System Assets & Trust Boundaries
ATLAS is a single-user, local-first Windows workspace running on loopback (`127.0.0.1`):
- **Assets:** Local PostgreSQL database (`conversations`, `tasks`, `decisions`, `documents`, `action_plans`, `scheduled_jobs`), local uploaded/imported documents (`data/documents/`, `data/imports/`), OS credential store secrets (GitHub PAT, Google OAuth client secret & tokens), and local tool execution authority.
- **Trust Boundaries:**
  1. **Browser UI (`127.0.0.1:5173`) <-> FastAPI Backend (`127.0.0.1:8000`):** Protected by loopback-only binding, explicit single-origin CORS (`allow_credentials=False`), `LocalSecurityMiddleware` origin/Referer/`Sec-Fetch-Site` CSRF checks on state-changing requests, and defensive headers (`X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`).
  2. **Untrusted Content (Emails, Documents, GitHub Issues/PRs, Webpages) <-> LLM & Planner:** All retrieved/external text is treated strictly as data (`origin_untrusted=True`). Model outputs are untrusted proposals validated against Pydantic schemas and server-side policy.
  3. **Backend <-> Harness (`ToolRegistry` & `ToolExecutionService`):** Startup-frozen allow-list (`ToolRegistry.freeze()`), `extra="forbid"` input validation, single-use SHA-256 `payload_hash` approvals, and disabled-by-default `external_write` / `destructive` locks.
  4. **Backend <-> Local Filesystem & Secrets:** Allow-listed import roots (`data/imports/` or `DOCUMENT_IMPORT_ROOTS`), symlink rejection, file size caps, Windows Credential Manager (`keyring`), and log redaction (`RedactingLogFilter`).

---

## 2. Threats, Mitigations & Verification

| Threat | Attack / Failure Vector | Mitigation in ATLAS | Verification |
|---|---|---|---|
| **Prompt Injection** | Malicious email, PDF/DOCX, or GitHub PR instructs model to create/modify tasks or call external tools | Untrusted data never alters `ToolRegistry` or policy; `ActionPlannerService` & `evaluate_tool_policy` force explicit approval when `origin_untrusted=True` even if `harness_local_writes_auto_allowed=True` | `test_phase14_security.py` |
| **Unauthorized Tool Execution / Policy Bypass** | Model invents an arbitrary tool name (e.g. `shell_exec`) or passes extra fields | `ToolRegistry` freezes at startup; unknown tools rejected; `extra="forbid"` schemas; `external_write` and `destructive` disabled by default (`False`) | `test_harness_api.py`, `test_action_execution.py` |
| **Approval Replay & Payload Tampering** | Reusing an old `approval_id` or altering step arguments after user approval | Single-use approval state (`consumed_at`); canonical SHA-256 `payload_hash` checked at decision and execution; `PATCH` step edit invalidates prior approval | `test_action_execution.py`, `test_phase14_security.py` |
| **Local Browser CSRF / Cross-Origin Abuse** | Malicious webpage in user's browser sends `POST`/`DELETE` to `127.0.0.1:8000` | `LocalSecurityMiddleware` blocks `Sec-Fetch-Site: cross-site` and untrusted `Origin`/`Referer` with `403`; CORS restricted to `FRONTEND_ORIGIN` without credentials | `test_phase14_security.py`, `test_system_api.py` |
| **Credential Exfiltration / Accidental Commits** | Tokens leaked in `.env`, DB JSON, API responses, or logs | Tokens kept in Windows Credential Manager (`CredentialStore`); `RedactingLogFilter` scrubs GitHub PATs, Google OAuth tokens, Bearer headers, and DB passwords; `.gitignore` excludes `.env`, `data/`, `*.dump` | `test_phase14_security.py` |
| **Path Traversal & Symlink Escape** | Local import request targets `../../.env`, `C:\Windows\...`, oversized files, or symlink pointing outside import root | `_resolve_allowed_local_file` rejects symlinks explicitly, resolves canonical paths, checks `is_relative_to(allowed_root)`, and enforces `document_max_file_bytes` | `test_phase14_security.py` |
| **Database Corruption / Crash Mid-Write** | Process crash or timeout during write leaves partial/ambiguous state | `scripts/backup.ps1` + `scripts/restore.ps1` custom-format pg_dump/restore; startup `recover_interrupted_plans()` marks stuck `running` steps `outcome_unknown` requiring reconciliation | `test_action_execution.py`, live pg_restore check |
| **Dependency Outage / Rate Limit Loops** | Ollama offline, PostgreSQL offline, Google token revoked, or GitHub `429` crashes app or loops | `/health/ready` & `/api/v1/system/status` degrade cleanly; `503` without `DATABASE_URL` leakage; scheduler caps retries at 3 and applies 1-hour rate-limit cooldown | `test_phase14_security.py`, `test_system_api.py` |

---

## 3. Residual Risks (Explicitly Accepted for Local v1)
1. **Same-OS-User Local Access:** Any local process running under the user's Windows account can access local loopback ports (`127.0.0.1:8000`) or files in `DATA_DIR`. ATLAS assumes a trusted single-user Windows session.
2. **In-Text Prompt Injection Risk:** While untrusted text cannot bypass tool policy or register tools, quoted excerpts can still influence generated *read-only* prose summaries. Mitigation: ATLAS labels untrusted sources and separates verbatim excerpts from generated text.
3. **No Built-in TLS on Loopback:** Traffic between `127.0.0.1:5173` and `127.0.0.1:8000` is unencrypted loopback HTTP; users must never forward or expose these ports to a LAN or public tunnel.
