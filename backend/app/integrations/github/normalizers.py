"""Normalizers transforming GitHub REST payloads into canonical ATLAS records."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any


def parse_github_datetime(raw: str | None) -> datetime | None:
    """Parse an ISO-8601 GitHub timestamp into timezone-aware UTC datetime."""
    if not raw:
        return None
    normalized = raw.strip().replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(normalized)
        return dt.astimezone(UTC) if dt.tzinfo is not None else dt.replace(tzinfo=UTC)
    except ValueError:
        return None


def _stable_hash(payload: dict[str, Any]) -> str:
    canonical = json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _clip(text: str | None, limit: int = 280) -> str | None:
    if not text:
        return None
    collapsed = " ".join(text.split())
    if len(collapsed) <= limit:
        return collapsed
    return f"{collapsed[: limit - 3].rstrip()}..."


@dataclass(frozen=True, slots=True)
class NormalizedGitHubObject:
    """Normalized provider record ready for SourceRecord & ExternalObjectMap upsert."""

    object_type: str
    source_type: str
    external_id: str
    repository_full_name: str
    html_url: str
    title: str
    provider_updated_at: datetime | None
    content_hash: str
    metadata: dict[str, Any]


def normalize_repository(repo_json: dict[str, Any]) -> NormalizedGitHubObject:
    full_name = str(repo_json.get("full_name") or "").strip()
    updated_at = parse_github_datetime(
        repo_json.get("pushed_at") or repo_json.get("updated_at")
    )
    meta = {
        "repository": full_name,
        "repo_id": str(repo_json.get("id") or ""),
        "default_branch": repo_json.get("default_branch"),
        "private": bool(repo_json.get("private", False)),
        "open_issues_count": int(repo_json.get("open_issues_count") or 0),
        "owner": (repo_json.get("owner") or {}).get("login"),
        "description": _clip(repo_json.get("description")),
        "untrusted_origin": True,
    }
    return NormalizedGitHubObject(
        object_type="repository",
        source_type="github_repo",
        external_id=full_name,
        repository_full_name=full_name,
        html_url=str(repo_json.get("html_url") or f"https://github.com/{full_name}"),
        title=full_name,
        provider_updated_at=updated_at,
        content_hash=_stable_hash({"full_name": full_name, "meta": meta}),
        metadata=meta,
    )


def normalize_issue(full_name: str, issue_json: dict[str, Any]) -> NormalizedGitHubObject:
    number = int(issue_json.get("number") or 0)
    updated_at = parse_github_datetime(issue_json.get("updated_at"))
    labels = [
        str(lbl.get("name"))
        for lbl in (issue_json.get("labels") or [])[:10]
        if isinstance(lbl, dict) and lbl.get("name")
    ]
    meta = {
        "repository": full_name,
        "number": number,
        "state": str(issue_json.get("state") or "open"),
        "author": (issue_json.get("user") or {}).get("login"),
        "labels": labels,
        "excerpt": _clip(issue_json.get("body")),
        "created_at": issue_json.get("created_at"),
        "updated_at": issue_json.get("updated_at"),
        "untrusted_origin": True,
    }
    return NormalizedGitHubObject(
        object_type="issue",
        source_type="github_issue",
        external_id=f"{full_name}#issue-{number}",
        repository_full_name=full_name,
        html_url=str(issue_json.get("html_url") or f"https://github.com/{full_name}/issues/{number}"),
        title=f"[{full_name} #{number}] {str(issue_json.get('title') or '')[:220]}",
        provider_updated_at=updated_at,
        content_hash=_stable_hash({"ext": f"{full_name}#issue-{number}", "meta": meta}),
        metadata=meta,
    )


def normalize_pull_request(full_name: str, pr_json: dict[str, Any]) -> NormalizedGitHubObject:
    number = int(pr_json.get("number") or 0)
    updated_at = parse_github_datetime(pr_json.get("updated_at"))
    merged_at = pr_json.get("merged_at")
    raw_state = str(pr_json.get("state") or "open")
    effective_state = "merged" if merged_at else raw_state
    labels = [
        str(lbl.get("name"))
        for lbl in (pr_json.get("labels") or [])[:10]
        if isinstance(lbl, dict) and lbl.get("name")
    ]
    meta = {
        "repository": full_name,
        "number": number,
        "state": effective_state,
        "draft": bool(pr_json.get("draft", False)),
        "author": (pr_json.get("user") or {}).get("login"),
        "head_ref": (pr_json.get("head") or {}).get("ref"),
        "base_ref": (pr_json.get("base") or {}).get("ref"),
        "labels": labels,
        "excerpt": _clip(pr_json.get("body")),
        "updated_at": pr_json.get("updated_at"),
        "merged_at": merged_at,
        "untrusted_origin": True,
    }
    return NormalizedGitHubObject(
        object_type="pull_request",
        source_type="github_pr",
        external_id=f"{full_name}#pr-{number}",
        repository_full_name=full_name,
        html_url=str(pr_json.get("html_url") or f"https://github.com/{full_name}/pull/{number}"),
        title=f"[{full_name} PR #{number}] {str(pr_json.get('title') or '')[:215]}",
        provider_updated_at=updated_at,
        content_hash=_stable_hash({"ext": f"{full_name}#pr-{number}", "meta": meta}),
        metadata=meta,
    )


def normalize_commit(full_name: str, commit_json: dict[str, Any]) -> NormalizedGitHubObject:
    sha = str(commit_json.get("sha") or "")
    short_sha = sha[:12] if sha else "unknown"
    commit_inner = commit_json.get("commit") or {}
    author_info = commit_inner.get("author") or {}
    author_login = (commit_json.get("author") or {}).get("login") or author_info.get("name")
    commit_date = parse_github_datetime(author_info.get("date"))
    raw_msg = str(commit_inner.get("message") or "")
    first_line = raw_msg.splitlines()[0] if raw_msg else ""
    meta = {
        "repository": full_name,
        "sha": sha[:40],
        "short_sha": short_sha,
        "author": author_login,
        "committed_at": author_info.get("date"),
        "message": _clip(first_line, 240),
        "untrusted_origin": True,
    }
    return NormalizedGitHubObject(
        object_type="commit",
        source_type="github_commit",
        external_id=f"{full_name}@{short_sha}",
        repository_full_name=full_name,
        html_url=str(commit_json.get("html_url") or f"https://github.com/{full_name}/commit/{sha}"),
        title=f"[{full_name}@{short_sha[:7]}] {first_line[:220]}",
        provider_updated_at=commit_date,
        content_hash=_stable_hash({"ext": f"{full_name}@{short_sha}", "meta": meta}),
        metadata=meta,
    )
