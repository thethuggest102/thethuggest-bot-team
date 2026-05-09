"""File-backed state for issue tracking + comment cursor.

Tiny JSON file at STATE_FILE path. Atomic writes via tmp+rename so crash
mid-write doesn't corrupt state. Async-safe via internal lock.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import tempfile
from dataclasses import asdict, dataclass, field
from pathlib import Path

log = logging.getLogger(__name__)


@dataclass
class TrackedIssue:
    issue_id: str
    identifier: str
    tg_chat_id: int
    tg_msg_id: int
    last_seen_comment_id: str | None = None
    completed: bool = False
    # Last status we announced to TG (e.g. "blocked"). Used to avoid spamming
    # the same status notification every poll tick. None = never notified.
    last_notified_status: str | None = None


@dataclass
class _State:
    issues: dict[str, TrackedIssue] = field(default_factory=dict)


class StateStore:
    """JSON-file-backed state. Async-safe via internal lock; atomic writes."""

    def __init__(self, path: str) -> None:
        self._path = Path(path)
        self._lock = asyncio.Lock()
        self._state = self._load()

    def _load(self) -> _State:
        if not self._path.exists():
            log.info("state file %s not found, starting empty", self._path)
            return _State()
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
        except Exception:
            log.exception("failed to parse state file %s; starting empty", self._path)
            return _State()
        issues_raw = raw.get("issues", {}) if isinstance(raw, dict) else {}
        issues: dict[str, TrackedIssue] = {}
        for iid, rec in issues_raw.items():
            try:
                issues[iid] = TrackedIssue(**rec)
            except TypeError:
                log.warning("skipping malformed state record for %s: %r", iid, rec)
        log.info("state loaded: %d tracked issues from %s", len(issues), self._path)
        return _State(issues=issues)

    async def _save(self) -> None:
        data = {
            "issues": {iid: asdict(rec) for iid, rec in self._state.issues.items()},
        }
        await asyncio.to_thread(self._sync_write, data)

    def _sync_write(self, data: dict) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=self._path.parent,
            delete=False,
            suffix=".tmp",
        ) as tmp:
            json.dump(data, tmp, ensure_ascii=False, indent=2)
            tmp_name = tmp.name
        os.replace(tmp_name, self._path)

    async def register_issue(
        self,
        *,
        issue_id: str,
        identifier: str,
        tg_chat_id: int,
        tg_msg_id: int,
    ) -> None:
        async with self._lock:
            self._state.issues[issue_id] = TrackedIssue(
                issue_id=issue_id,
                identifier=identifier,
                tg_chat_id=tg_chat_id,
                tg_msg_id=tg_msg_id,
            )
            await self._save()
            log.info("state: registered %s (%s)", identifier, issue_id[:8])

    async def update_cursor(self, issue_id: str, last_comment_id: str) -> None:
        async with self._lock:
            issue = self._state.issues.get(issue_id)
            if issue is None:
                return
            if issue.last_seen_comment_id == last_comment_id:
                return
            issue.last_seen_comment_id = last_comment_id
            await self._save()

    async def mark_completed(self, issue_id: str) -> None:
        async with self._lock:
            issue = self._state.issues.get(issue_id)
            if issue is None or issue.completed:
                return
            issue.completed = True
            await self._save()
            log.info("state: marked %s completed", issue.identifier)

    async def set_notified_status(self, issue_id: str, status: str) -> None:
        """Record that we've notified TG about this status. Idempotent."""
        async with self._lock:
            issue = self._state.issues.get(issue_id)
            if issue is None or issue.last_notified_status == status:
                return
            issue.last_notified_status = status
            await self._save()

    def active_issues(self) -> list[TrackedIssue]:
        # Snapshot — caller reads safely without holding the lock.
        return [i for i in self._state.issues.values() if not i.completed]
