"""Paperclip API client.

MVP auth: BOARD-level token (PAPERCLIP_BOARD_TOKEN). Agent-key scope was
insufficient for arbitrary-assignee issue creation; revisit later.

P2.3: bot creates issues assigned to Maya (CEO agent) via `create_issue`.
P2.4: bot polls her comments via `list_comments_after`.
"""

from __future__ import annotations

import logging
from typing import Any

import httpx

from .config import Settings

log = logging.getLogger(__name__)

_TITLE_MAX = 80


def _make_title(text: str) -> str:
    """Truncate text to <=80 chars, appending ellipsis if shortened."""
    text = text.strip()
    if len(text) <= _TITLE_MAX:
        return text
    return text[: _TITLE_MAX - 1] + "…"


class PaperclipClient:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._client = httpx.AsyncClient(
            base_url=settings.paperclip_url,
            headers={"Authorization": f"Bearer {settings.paperclip_board_token}"},
            timeout=httpx.Timeout(connect=5.0, read=15.0, write=5.0, pool=5.0),
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    async def create_issue_for_maya(self, text: str) -> dict[str, Any]:
        """POST issue assigned to Maya. Returns server response (id, identifier, ...).

        Raises httpx.HTTPStatusError on non-2xx, httpx.HTTPError on network failures.
        """
        payload = {
            "title": _make_title(text),
            "description": text,
            "assigneeAgentId": self._settings.maya_agent_id,
            "status": "todo",
            "priority": "medium",
        }
        url = f"/api/companies/{self._settings.paperclip_company_id}/issues"
        resp = await self._client.post(url, json=payload)
        resp.raise_for_status()
        return resp.json()

    def issue_url(self, identifier: str) -> str:
        """Build a Paperclip UI URL for a given issue identifier (e.g. 'PER-9')."""
        base = self._settings.paperclip_public_url.rstrip("/")
        return f"{base}/{self._settings.issue_prefix}/issues/{identifier}"

    async def list_comments_after(
        self, issue_id: str, *, after: str | None,
    ) -> list[dict[str, Any]]:
        """List comments on issue, optionally only those after the given comment id.

        Order: ascending (oldest first). Returns [] if none.
        Raises httpx.HTTPStatusError on non-2xx, httpx.HTTPError on network failures.
        """
        params: dict[str, str] = {"order": "asc"}
        if after is not None:
            params["after"] = after
        url = f"/api/issues/{issue_id}/comments"
        resp = await self._client.get(url, params=params)
        resp.raise_for_status()
        data = resp.json()
        if not isinstance(data, list):
            return []
        return data

    async def get_issue_status(self, issue_id: str) -> str:
        """Fetch issue's current status string. Empty string if missing."""
        url = f"/api/issues/{issue_id}"
        resp = await self._client.get(url)
        resp.raise_for_status()
        body = resp.json()
        if not isinstance(body, dict):
            return ""
        return str(body.get("status") or "")
