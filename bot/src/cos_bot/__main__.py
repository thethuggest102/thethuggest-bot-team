"""Entrypoint: run aiogram polling, uvicorn /healthz, and Paperclip comment poller concurrently.

All three die together on FIRST_EXCEPTION so docker restart-policy can pick us up.
"""

from __future__ import annotations

import asyncio
import logging

import uvicorn
from aiogram import Bot, Dispatcher

from .alerts import AlertSender
from .config import Settings
from .handlers import make_router
from .health import create_app
from .paperclip import PaperclipClient
from .poller import CommentPoller
from .state import StateStore
from .stt import WhisperSTT

log = logging.getLogger("cos_bot")


async def _run_bot(
    settings: Settings,
    pcp: PaperclipClient,
    state: StateStore,
    stt: WhisperSTT | None,
    alerter: AlertSender,
    bot: Bot,
) -> None:
    dp = Dispatcher()
    dp.include_router(make_router(settings, pcp, state, stt, alerter))
    log.info("TG polling start (allowed=%s)", settings.allowed_tg_user_id)
    await dp.start_polling(bot, handle_signals=False)


async def _run_health(settings: Settings) -> None:
    config = uvicorn.Config(
        create_app(),
        host=settings.healthz_host,
        port=settings.healthz_port,
        log_level=settings.log_level.lower(),
        access_log=False,
    )
    server = uvicorn.Server(config)
    log.info("healthz on %s:%s", settings.healthz_host, settings.healthz_port)
    await server.serve()


async def _amain() -> None:
    settings = Settings()  # type: ignore[call-arg]
    logging.basicConfig(
        level=settings.log_level,
        format="%(asctime)s %(levelname)s %(name)s — %(message)s",
    )
    log.info(
        "cos-bot starting | paperclip=%s voice=%s state=%s company=%s maya=%s poll=%ds",
        settings.paperclip_url,
        "on" if settings.voice_enabled else "off",
        settings.state_file,
        settings.paperclip_company_id[:8],
        settings.maya_agent_id[:8],
        settings.paperclip_poll_interval_sec,
    )

    state = StateStore(settings.state_file)
    pcp = PaperclipClient(settings)
    stt = WhisperSTT(settings) if settings.voice_enabled else None
    bot = Bot(token=settings.tg_bot_token)
    alerter = AlertSender(bot=bot, admin_chat_id=settings.allowed_tg_user_id)

    try:
        bot_task = asyncio.create_task(
            _run_bot(settings, pcp, state, stt, alerter, bot), name="tg-bot",
        )
        health_task = asyncio.create_task(_run_health(settings), name="healthz")
        poller = CommentPoller(settings, pcp, state, bot, alerter)
        poller_task = asyncio.create_task(poller.run(), name="poller")

        done, pending = await asyncio.wait(
            {bot_task, health_task, poller_task},
            return_when=asyncio.FIRST_EXCEPTION,
        )
        for t in pending:
            t.cancel()
        for t in done:
            if (exc := t.exception()) is not None:
                raise exc
    finally:
        await bot.session.close()
        await pcp.aclose()
        if stt is not None:
            await stt.aclose()


def run() -> None:
    """Entry for `python -m cos_bot` and `cos-bot` script."""
    try:
        asyncio.run(_amain())
    except KeyboardInterrupt:
        log.info("interrupted, exit")


if __name__ == "__main__":
    run()
