"""Whisper STT — TG voice/audio → text via OpenAI /v1/audio/transcriptions.

TG voice messages are Opus/.ogg. OpenAI Whisper officially supports
mp3/mp4/mpeg/mpga/m4a/wav/webm but NOT ogg, so we ffmpeg-normalize to WAV
16kHz mono before sending. ffmpeg is preinstalled in the runtime image
(see Dockerfile).
"""

from __future__ import annotations

import asyncio
import logging
from typing import Final

from openai import AsyncOpenAI

from .config import Settings

log = logging.getLogger(__name__)


class STTError(Exception):
    """Base STT failure."""


class VoiceTooLargeError(STTError):
    """Audio exceeds configured size cap."""


class FFmpegError(STTError):
    """ffmpeg subprocess returned non-zero or produced no output."""


class TranscriptionError(STTError):
    """OpenAI Whisper API call failed."""


_FFMPEG_ARGS: Final = (
    "ffmpeg",
    "-loglevel", "error",
    "-i", "pipe:0",
    "-ac", "1",          # mono
    "-ar", "16000",      # 16kHz (Whisper-friendly)
    "-f", "wav",
    "pipe:1",
)


class WhisperSTT:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        # Lazy client — instantiate only on first transcribe call.
        self._client: AsyncOpenAI | None = None

    def _get_client(self) -> AsyncOpenAI:
        if self._client is None:
            self._client = AsyncOpenAI(api_key=self._settings.openai_api_key)
        return self._client

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.close()

    async def transcribe(self, audio: bytes, mime: str = "audio/ogg") -> str:
        if len(audio) > self._settings.voice_max_bytes:
            raise VoiceTooLargeError(
                f"audio {len(audio)} bytes exceeds cap {self._settings.voice_max_bytes}"
            )

        wav = await self._to_wav(audio, mime=mime)
        if not wav:
            raise FFmpegError("ffmpeg produced empty output")

        log.info(
            "whisper transcribe | input=%d bytes (mime=%s) → wav=%d bytes | model=%s lang=%s",
            len(audio), mime, len(wav),
            self._settings.openai_whisper_model,
            self._settings.whisper_language,
        )

        client = self._get_client()
        try:
            resp = await client.audio.transcriptions.create(
                file=("voice.wav", wav, "audio/wav"),
                model=self._settings.openai_whisper_model,
                language=self._settings.whisper_language,
            )
        except Exception as e:  # openai.OpenAIError + others
            raise TranscriptionError(repr(e)) from e

        text = (resp.text or "").strip()
        return text

    @staticmethod
    async def _to_wav(audio: bytes, *, mime: str) -> bytes:
        """ffmpeg via stdin/stdout — convert any input audio to mono 16kHz WAV."""
        proc = await asyncio.create_subprocess_exec(
            *_FFMPEG_ARGS,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            stdout, stderr = await asyncio.wait_for(
                proc.communicate(input=audio),
                timeout=60.0,
            )
        except asyncio.TimeoutError:
            proc.kill()
            await proc.wait()
            raise FFmpegError("ffmpeg timed out (>60s)") from None

        if proc.returncode != 0:
            err_excerpt = stderr.decode("utf-8", errors="replace")[:500]
            raise FFmpegError(
                f"ffmpeg exit={proc.returncode}, stderr: {err_excerpt}"
            )
        return stdout
