"""Aiogram handlers — TG → bot.

Scope:
- `/start`, `/ping` — small smoke commands
- text → POST issue to Maya (CEO agent) via Paperclip → reply with PER-N + URL
- voice/audio → Whisper transcribe → SAME pipeline as text (with prefix
  '🎤 transcribed: "..."' so user can verify the transcription)
- non-text/voice → fallback message
- allowlist: only ALLOWED_TG_USER_ID processed; others silently dropped
"""

from __future__ import annotations

import io
import logging

import httpx
from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import Message

from .alerts import AlertSender
from .config import Settings
from .paperclip import PaperclipClient
from .state import StateStore
from .stt import (
    FFmpegError,
    TranscriptionError,
    VoiceTooLargeError,
    WhisperSTT,
)

log = logging.getLogger(__name__)


def make_router(
    settings: Settings,
    pcp: PaperclipClient,
    state: StateStore,
    stt: WhisperSTT | None,
    alerter: AlertSender,
) -> Router:
    """Build the main router. Allowlist applied at the message level."""
    r = Router(name="cos-bot")

    @r.message(F.from_user.id != settings.allowed_tg_user_id)
    async def deny(msg: Message) -> None:
        # Silent ignore — anti-abuse.
        log.info(
            "drop unauthorized: from_id=%s username=%s text=%r",
            msg.from_user.id if msg.from_user else None,
            msg.from_user.username if msg.from_user else None,
            (msg.text or msg.caption or "")[:80],
        )

    @r.message(Command("start"))
    async def cmd_start(msg: Message) -> None:
        voice_status = "voice on" if stt is not None else "voice off (no OPENAI_API_KEY)"
        await msg.answer(f"CoS bot online. Text and voice → Maya. {voice_status}.")

    @r.message(Command("ping"))
    async def cmd_ping(msg: Message) -> None:
        await msg.answer("pong")

    @r.message(F.text)
    async def text_to_maya(msg: Message) -> None:
        await _dispatch_to_maya(
            settings, pcp, state, alerter, msg,
            text=(msg.text or "").strip(),
            transcribed=False,
        )

    @r.message(F.voice | F.audio)
    async def voice_to_maya(msg: Message) -> None:
        if stt is None:
            await msg.answer(
                "voice not configured — OPENAI_API_KEY is empty. Text only."
            )
            return

        media = msg.voice or msg.audio
        if media is None:
            return

        file_size = media.file_size or 0
        if file_size > settings.voice_max_bytes:
            mb = file_size // 1_000_000
            cap_mb = settings.voice_max_bytes // 1_000_000
            await msg.answer(
                f"voice too large ({mb} MB > {cap_mb} MB cap). "
                "Send text or shorter audio."
            )
            return

        # Download from TG to bytes
        try:
            buf = io.BytesIO()
            await msg.bot.download(media, destination=buf)
            audio_bytes = buf.getvalue()
        except Exception:
            log.exception("TG download failed for voice/audio")
            await msg.answer("voice download from TG failed; see cos-bot logs")
            return

        # Transcribe
        mime = (getattr(media, "mime_type", None) or "audio/ogg")
        try:
            text = await stt.transcribe(audio_bytes, mime=mime)
        except VoiceTooLargeError:
            await msg.answer("voice too large; send text or shorter audio")
            return
        except FFmpegError as e:
            log.error("ffmpeg conversion failed: %s", e)
            await alerter.critical("ffmpeg", str(e)[:200])
            await msg.answer("voice transcription failed (ffmpeg); see cos-bot logs")
            return
        except TranscriptionError as e:
            log.error("Whisper transcribe failed: %s", e)
            # Don't alert on insufficient_quota — that's a known billing class
            # the user has to fix in OpenAI dashboard, no point spamming TG.
            err_repr = str(e)
            if "insufficient_quota" not in err_repr:
                await alerter.critical("whisper", err_repr[:200])
            await msg.answer("voice transcription failed (Whisper); see cos-bot logs")
            return
        except Exception:
            log.exception("STT unexpected error")
            await alerter.critical("stt-unexpected", "see logs for traceback")
            await msg.answer("voice transcription failed; see cos-bot logs")
            return

        if not text:
            await msg.answer("empty audio (silence?), please send text")
            return

        await _dispatch_to_maya(
            settings, pcp, state, alerter, msg,
            text=text,
            transcribed=True,
        )

    @r.message()
    async def fallback(msg: Message) -> None:
        await msg.answer("Only text and voice are accepted.")

    return r


async def _dispatch_to_maya(
    settings: Settings,
    pcp: PaperclipClient,
    state: StateStore,
    alerter: AlertSender,
    msg: Message,
    *,
    text: str,
    transcribed: bool,
) -> None:
    """Shared pipeline: text → POST issue → register in state → TG reply.

    Used by both text_to_maya and voice_to_maya. `transcribed=True` adds the
    "🎤 transcribed: <text>" prefix to the TG reply so the user can sanity-check
    the Whisper output.
    """
    text = text.strip()
    if not text:
        await msg.answer("empty message, nothing to send")
        return

    try:
        issue = await pcp.create_issue_for_maya(text)
    except httpx.HTTPStatusError as e:
        log.error(
            "Paperclip POST failed: HTTP=%s body=%s",
            e.response.status_code,
            e.response.text[:500],
        )
        # 5xx = Paperclip side bug — alert. 4xx = our payload issue —
        # log only, don't spam TG (we'll find it in next deploy).
        if e.response.status_code >= 500:
            await alerter.critical(
                "paperclip-5xx",
                f"POST issue HTTP {e.response.status_code}: {e.response.text[:150]}",
            )
        await msg.answer("error; see cos-bot logs")
        return
    except httpx.HTTPError as e:
        log.error("Paperclip POST network error: %r", e)
        await alerter.critical("paperclip-network", repr(e)[:200])
        await msg.answer("error; see cos-bot logs")
        return
    except Exception:
        log.exception("Paperclip POST unexpected error")
        await alerter.critical("paperclip-unexpected", "see logs for traceback")
        await msg.answer("error; see cos-bot logs")
        return

    identifier = issue.get("identifier")
    issue_id = issue.get("id")
    if not identifier or not issue_id:
        log.error("Paperclip POST returned missing fields: %r", issue)
        await msg.answer("error; see cos-bot logs")
        return

    try:
        await state.register_issue(
            issue_id=issue_id,
            identifier=identifier,
            tg_chat_id=msg.chat.id,
            tg_msg_id=msg.message_id,
        )
    except Exception:
        log.exception(
            "state.register_issue failed for %s — TG reply still sent, "
            "but comment forwarding will not work for this issue",
            identifier,
        )

    url = pcp.issue_url(identifier)
    log.info(
        "issue created: %s id=%s tg_chat=%s tg_msg=%s voice=%s text_len=%d",
        identifier, issue_id, msg.chat.id, msg.message_id, transcribed, len(text),
    )

    if transcribed:
        body = f'🎤 transcribed: "{text}"\n\nsent to Maya → {identifier}\n{url}'
    else:
        body = f"sent to Maya → {identifier}\n{url}"
    await msg.answer(body)
