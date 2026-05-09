# cos-bot

Telegram → Paperclip proxy. Accepts voice/text from a single allowlisted user, transcribes voice via OpenAI Whisper, opens an issue in Paperclip assigned to a CEO-style agent ("Maya"), then polls her comments and forwards replies back to Telegram. Closes the loop in ~5 seconds.

## Architecture

```
[TG]  ──voice/text──→  [cos-bot]  ──issue──→  [Paperclip / Maya]
                          ↑                        │
                          └─────comments───────────┘
                              (5s polling)
```

- **Auth to Paperclip:** BOARD-level token (`PAPERCLIP_BOARD_TOKEN`). Agent-key scope was insufficient for arbitrary-assignee issue creation; revisit later.
- **Conversation model:** issue-per-message. Each TG message → new issue, assignee = Maya. Maya triages, may close or delegate. Bot picks up Maya's comments and forwards to TG.
- **Stateless via file:** `STATE_FILE` (default `/state/bot-state.json`) holds issue↔chat mapping and last-seen comment id. No database for MVP.
- **Allowlist:** only `ALLOWED_TG_USER_ID` is processed; everyone else is silently dropped (anti-abuse).

## Env (read from `infra/.env`)

| Var | Required | Note |
|---|---|---|
| `TG_BOT_TOKEN` | yes | from @BotFather |
| `ALLOWED_TG_USER_ID` | yes | TG user_id of the operator (use @userinfobot) |
| `PAPERCLIP_URL` | default `http://paperclip:3100` | docker network |
| `PAPERCLIP_PUBLIC_URL` | yes | external HTTPS URL (used to build issue links sent to TG) |
| `PAPERCLIP_BOARD_TOKEN` | yes | board admin token |
| `PAPERCLIP_COMPANY_ID` | yes | UUID of the Paperclip company |
| `PAPERCLIP_MAYA_AGENT_ID` | yes | UUID of the CEO agent that receives all incoming issues |
| `PAPERCLIP_ISSUE_PREFIX` | default `PER` | issue identifier prefix |
| `OPENAI_API_KEY` | optional | empty = STT disabled, voice rejected |
| `WHISPER_LANGUAGE` | default `ru` | improves Whisper accuracy for non-English voice |
| `LOG_LEVEL` | default `INFO` | |
| `STATE_FILE` | default `/state/bot-state.json` | mounted volume |
| `HEALTHZ_HOST` / `HEALTHZ_PORT` | defaults `0.0.0.0` / `8080` | docker internal |

## Build & run

```bash
# On the host where docker-compose lives:
docker compose -f infra/docker-compose.yml build cos-bot
docker compose -f infra/docker-compose.yml up -d cos-bot

docker logs -f arty-cos-bot

# Healthz probe (from inside container):
docker exec arty-cos-bot python -c \
  "import httpx; print(httpx.get('http://127.0.0.1:8080/healthz', timeout=3).text)"
```

## Local dev

```bash
cd bot/
uv venv && source .venv/bin/activate
uv pip install -e ".[dev]"
# Place .env at bot/.env or in cwd
python -m cos_bot
```

## Files

- `pyproject.toml` — uv-based, Python 3.12, hatchling backend
- `Dockerfile` — multi-stage builder + runtime; ffmpeg preinstalled (Whisper voice normalization)
- `src/cos_bot/`
  - `__main__.py` — entry; aiogram polling + uvicorn /healthz + comment poller, all concurrent
  - `config.py` — pydantic-settings from env
  - `handlers.py` — TG router with allowlist filter
  - `paperclip.py` — Paperclip httpx client
  - `poller.py` — background polling of Maya's comments + closure detection
  - `state.py` — atomic file-backed state (no DB)
  - `stt.py` — Whisper wrapper + ffmpeg ogg→wav normalization
  - `alerts.py` — admin alerts to TG with category-based dedupe
  - `health.py` — FastAPI /healthz
