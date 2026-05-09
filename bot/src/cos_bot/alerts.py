"""Admin alert sender — push critical errors to user's TG chat.

Used to notify the operator when something the bot can't recover from happens
(Paperclip 5xx, Whisper unavailable, poller crash, etc). Dedupes by
category within a TTL window so a flapping endpoint doesn't spam TG.
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError

log = logging.getLogger(__name__)

_DEFAULT_DEDUPE_WINDOW_SEC = 300  # 5 min — same critical category alerted at most once per window


@dataclass
class AlertSender:
    bot: Bot
    admin_chat_id: int
    dedupe_window_sec: int = _DEFAULT_DEDUPE_WINDOW_SEC
    _last_sent: dict[str, float] = field(default_factory=dict)
    _lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    async def critical(self, category: str, detail: str) -> None:
        """Send an alert if not deduped. `category` is also the dedupe key."""
        async with self._lock:
            now = time.monotonic()
            last = self._last_sent.get(category, 0.0)
            if now - last < self.dedupe_window_sec:
                log.debug(
                    "alert deduped: category=%s last=%.0fs ago window=%ds",
                    category, now - last, self.dedupe_window_sec,
                )
                return
            self._last_sent[category] = now

        truncated = detail if len(detail) <= 400 else detail[:400] + "…"
        text = f"⚠️ cos-bot[{category}]:\n{truncated}"
        try:
            await self.bot.send_message(self.admin_chat_id, text)
            log.info("alert sent: category=%s", category)
        except TelegramAPIError:
            log.exception("alert send failed (TG side)")
        except Exception:
            log.exception("alert send failed (other)")
