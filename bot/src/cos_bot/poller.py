"""Background poller — forward Maya's comments + closure notifications to TG.

Runs as one of three concurrent tasks (alongside TG polling and healthz).
On each tick it:
  1. iterates active tracked issues from StateStore
  2. fetches new comments since last cursor
  3. forwards Maya's non-empty comments to the originating TG chat
     (reply_to_message_id = original TG message)
  4. checks if issue reached terminal status (done/cancelled);
     if yes — sends "PER-N closed (status)" + marks completed.
"""

from __future__ import annotations

import asyncio
import logging

import httpx
from aiogram import Bot
from aiogram.exceptions import TelegramAPIError

from .alerts import AlertSender
from .config import Settings
from .paperclip import PaperclipClient
from .state import StateStore, TrackedIssue

log = logging.getLogger(__name__)


def _strictly_after(comments: list[dict], anchor_id: str | None) -> list[dict]:
    """Return slice of `comments` strictly newer than `anchor_id`.

    `comments` is expected in ascending order. If `anchor_id` is None, returns
    all (no anchor → no filter). If `anchor_id` is in the list, returns the
    suffix after the anchor. If `anchor_id` is NOT in the list, returns the
    full list — assumes cursor is stale and we'd rather re-forward than miss
    new replies.
    """
    if anchor_id is None:
        return comments
    found = False
    out: list[dict] = []
    for c in comments:
        if found:
            out.append(c)
        elif c.get("id") == anchor_id:
            found = True
    return out if found else comments


# Final states — issue won't be touched again, stop polling.
TERMINAL_STATUSES = frozenset({"done", "cancelled"})

# Notable but transient — notify user once, keep polling
# (issue may resume to in_progress when blocker resolves).
NOTIFY_ONCE_STATUSES = frozenset({"blocked"})


class CommentPoller:
    def __init__(
        self,
        settings: Settings,
        pcp: PaperclipClient,
        state: StateStore,
        bot: Bot,
        alerter: AlertSender,
    ) -> None:
        self._settings = settings
        self._pcp = pcp
        self._state = state
        self._bot = bot
        self._alerter = alerter

    async def run(self) -> None:
        log.info(
            "comment poller start (interval=%ds, only-maya=%s)",
            self._settings.paperclip_poll_interval_sec,
            self._settings.maya_agent_id[:8],
        )
        while True:
            try:
                await self._tick()
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("poller tick failed; continuing")
                # Don't let alert send block the loop — fire-and-forget with timeout
                try:
                    await asyncio.wait_for(
                        self._alerter.critical("poller", "tick failed; check cos-bot logs"),
                        timeout=5.0,
                    )
                except (asyncio.TimeoutError, Exception):
                    log.exception("alerter inside poller failed")
            await asyncio.sleep(self._settings.paperclip_poll_interval_sec)

    async def _tick(self) -> None:
        for issue in self._state.active_issues():
            try:
                await self._poll_one(issue)
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("poller failed on %s; continuing", issue.identifier)

    async def _poll_one(self, issue: TrackedIssue) -> None:
        # 1. Fetch new comments since last cursor
        try:
            comments = await self._pcp.list_comments_after(
                issue.issue_id, after=issue.last_seen_comment_id,
            )
        except httpx.HTTPStatusError as e:
            log.warning(
                "comments fetch %s failed: HTTP=%s body=%s",
                issue.identifier, e.response.status_code, e.response.text[:200],
            )
            return
        except httpx.HTTPError as e:
            log.warning("comments fetch %s network error: %r", issue.identifier, e)
            return

        # Client-side dedup. Paperclip's `?after=<id>` filter has been
        # observed to INCLUDE the anchor comment in the response (off-by-one
        # in the upstream service.listComments — `gt(id, anchor.id)` doesn't
        # exclude the anchor row). So we walk the returned list ourselves
        # and only process strictly-after-anchor comments.
        # If anchor isn't in the list at all (cursor stale, anchor deleted,
        # or batch starts past it), we treat everything as new — better to
        # risk a re-forward than miss a legitimate Maya reply.
        comments = _strictly_after(comments, issue.last_seen_comment_id)

        for comment in comments:
            await self._handle_comment(issue, comment)

        # 2. Check terminal status (after comments — so closure-summary comment
        #    arrives in TG before the "closed" notification).
        try:
            status = await self._pcp.get_issue_status(issue.issue_id)
        except httpx.HTTPError as e:
            log.warning("status fetch %s failed: %r", issue.identifier, e)
            return

        if status in TERMINAL_STATUSES:
            text = "✓ задача закрыта" if status == "done" else "✗ задача отменена"
            await self._send(
                issue.tg_chat_id,
                text,
                reply_to=issue.tg_msg_id,
            )
            await self._state.mark_completed(issue.issue_id)
            return

        # Notify-once on transient-but-notable statuses (e.g. blocked).
        # We dedupe per-status: if it flips blocked→in_progress→blocked, we'll
        # notify again on the second blocked because last_notified_status was
        # cleared by intermediate non-notify state.
        if status in NOTIFY_ONCE_STATUSES and issue.last_notified_status != status:
            await self._send(
                issue.tg_chat_id,
                "⏸ задача заблокирована (продолжаю polling — может разблокируется)",
                reply_to=issue.tg_msg_id,
            )
            await self._state.set_notified_status(issue.issue_id, status)
        elif status not in NOTIFY_ONCE_STATUSES and issue.last_notified_status is not None:
            # Cleared the transient status — reset notified marker so a future
            # re-flip into a NOTIFY_ONCE status will re-announce.
            await self._state.set_notified_status(issue.issue_id, "")

    async def _handle_comment(self, issue: TrackedIssue, comment: dict) -> None:
        comment_id = comment.get("id")
        if not comment_id:
            return

        author_agent = comment.get("authorAgentId")
        body = (comment.get("body") or comment.get("markdown") or "").strip()

        if author_agent == self._settings.maya_agent_id and body:
            text = f"<b>Maya:</b>\n{body}"
            await self._send(issue.tg_chat_id, text, reply_to=issue.tg_msg_id, html=True)
            log.info(
                "forwarded comment %s on %s (len=%d)",
                comment_id[:8], issue.identifier, len(body),
            )

        # Always advance cursor (even for non-Maya / empty) so we don't re-process.
        await self._state.update_cursor(issue.issue_id, comment_id)

    async def _send(
        self, chat_id: int, text: str, *, reply_to: int | None, html: bool = False,
    ) -> None:
        try:
            kwargs: dict = {"reply_to_message_id": reply_to}
            if html:
                kwargs["parse_mode"] = "HTML"
            await self._bot.send_message(chat_id, text, **kwargs)
        except TelegramAPIError:
            log.exception("TG send failed (chat=%s, len=%d)", chat_id, len(text))
        except Exception:
            log.exception("TG send unexpected error (chat=%s)", chat_id)
