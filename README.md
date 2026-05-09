# Personal Chief of Staff — AI agent team on Paperclip

A working pilot of a personal Chief-of-Staff system: a single Telegram chat is the only inbox; voice or text in, a five-agent team triages, delegates, acts, and reports back. End-to-end on a single VPS, ~$150–250/month in API costs.

This repo is the **infrastructure + bot code**. Two private peers complete the picture: a `skills` repo (markdown instructions per role) and a `vault` repo (Obsidian-style knowledge store the agents read/write).

## Why this is interesting

Most "AI assistant" demos are toys. This one solves the boring infrastructure problems that make multi-agent systems actually useful:

- **Voice-first interface.** Telegram voice → ffmpeg-normalized WAV → OpenAI Whisper → CEO triage. Latency budget < 30s end-to-end.
- **Issue-per-message conversation model.** Each TG message becomes a Paperclip issue assigned to the CEO agent. She triages, delegates, comments. The bot polls comments at 5 Hz and forwards them back to TG. No bespoke chat-state machine.
- **Empirically-discovered Paperclip patches.** When the upstream image was injecting an unreachable Tailscale URL into agent runs, we vendored a one-line patch with an explicit upgrade procedure (see `infra/paperclip-patches/`). When `?after=<commentId>` was off-by-one and including the anchor, we documented it and added client-side dedup (`bot/src/cos_bot/poller.py::_strictly_after`).
- **Hard auth boundary.** Only one Telegram user_id is processed; everyone else is silently dropped at the dispatcher level. Public surface is `:22` SSH only — Paperclip UI and Postgres live behind Tailscale, with a HTTPS reverse-proxy via Tailscale Serve.
- **Cost-aware design.** Per-agent and company-wide budget caps, with monitoring rules in `docs/architecture.md`. Targeted at $150–250/month total, not $700+ that a naive five-company split would have cost.
- **Reversibility built in.** `agent.terminate` is a one-way door in Paperclip — recreating an agent costs you re-PATCHing routine assignees, `reportsTo` of subordinates, bot config, etc. We turned that gotcha into a hard rule (see `docs/phase-2-lessons-learned.md`).

## Architecture

```
┌─────────────────────────────────────────┐
│              Telegram bot               │
└────────────────┬────────────────────────┘
                 │
                 ▼
┌─────────────────────────────────────────┐
│  cos-bot (Python, aiogram)              │
│  - Whisper STT (ffmpeg ogg→wav)         │
│  - POST issue → Paperclip API           │
│  - 5s polling of CEO's comments         │
│  - Forward to TG                        │
│  - File-backed state (no DB)            │
└────────────────┬────────────────────────┘
                 │ HTTP (paperclip:3100)
                 ▼
┌─────────────────────────────────────────┐
│  Paperclip (Docker)                     │
│  - Personal Team company                │
│  - 5 agents: CEO, CFO, PM, CHO, EA      │
│  - Routines (cron heartbeats)           │
│  - Approvals engine                     │
│  - Skills sync from external git repo   │
└─────┬───────────────────────────────┬───┘
      │                               │
      ▼                               ▼
┌─────────────────┐         ┌─────────────────┐
│  Obsidian vault │         │  Anthropic API  │
│   (host mount)  │         │  (Opus/Sonnet)  │
└─────────────────┘         └─────────────────┘
```

## The team

Five agents in one Paperclip "company" — one orchestrator + four specialists:

| Role | Persona | Model | Approvals | Notes |
|---|---|---|---|---|
| CEO / Orchestrator | Maya | Opus | none (delegation only) | Sole entry point from TG. Triages every message, delegates via `@`-mention. |
| CFO | (configurable) | Sonnet | none for capture | Tracks personal cashflow, recurring patterns, monthly reports. |
| PM + Knowledge | (configurable) | Sonnet | none | Project decomposition + vault link curation. |
| CHO (health) | (configurable) | Sonnet | none | Supplements + workout plan. Hard-bounded: no diagnoses, no Rx, safety-routes to a doctor on any symptom. |
| EA | (configurable) | Sonnet | **per-action** for every outbound write | Email triage / drafting / calendar — when integrations are live. Never auto-sends. |

The org chart, escalation rules, and per-agent budget rationale live in `docs/architecture.md`.

## Stack

- **Host:** Ubuntu 24.04 on a 4 vCPU / 8 GB VPS (Hetzner CPX31 or equivalent)
- **Runtime:** Docker + docker-compose
- **Auth perimeter:** Tailscale + Tailscale Serve for HTTPS; `:22` is the only public listener
- **Postgres 16** for the bot's persistence + Paperclip auth (Paperclip itself uses an embedded sqlite/json store inside its volume)
- **Paperclip** (`ghcr.io/paperclipai/paperclip`) — orchestration control plane; pinned by digest, with a vendored 1-line patch
- **CoS bot:** Python 3.12, aiogram 3, OpenAI SDK (Whisper), pydantic-settings, FastAPI for `/healthz`, uvicorn

## Repo layout

```
.
├── bot/                       Python Telegram ↔ Paperclip proxy bot
│   ├── src/cos_bot/           Source package (handlers, poller, paperclip client, stt, state, alerts)
│   ├── Dockerfile             Multi-stage; ffmpeg in runtime image
│   ├── pyproject.toml
│   └── README.md              Bot-specific docs (env, build, run)
├── infra/                     Host-level setup
│   ├── bootstrap.sh           Idempotent VPS hardening (UFW, fail2ban, SSH lockdown, Docker)
│   ├── docker-compose.yml     Postgres + Paperclip + cos-bot stack
│   ├── .env.example           Env template (no secrets)
│   ├── postgres/init.sql      Creates `paperclip` and `cos` databases on first start
│   ├── scripts/
│   │   ├── setup-tailscale.sh Interactive Tailscale install + tailnet hostname print
│   │   └── backup.sh          Daily pg_dump with 7-day rotation
│   ├── paperclip-patches/     Bind-mount patches for upstream Paperclip image
│   │   ├── README.md          Why + upgrade procedure
│   │   ├── index.js           Patched copy (1-line override of PAPERCLIP_RUNTIME_API_URL)
│   │   ├── index.js.upstream  Pristine upstream copy (for diffing on upgrade)
│   │   └── UPSTREAM-SHA.txt
│   └── README.md              Phase 0.5 (host bootstrap) walkthrough
└── docs/
    ├── architecture.md        Architectural decisions, principles, failure modes
    ├── paperclip-api-notes.md Reverse-engineered Paperclip API surface (no published OpenAPI spec)
    └── phase-2-lessons-learned.md   Ten gotchas hit while shipping P2 — silent failures, off-by-ones, Bash quoting cascades
```

## Status

Built incrementally over a few weeks, in production for the operator's daily use. Phase 2 (Telegram round-trip with Whisper) is shipped; Phase 3 (production polish, auto-commit of vault, full ops monitoring) is the current direction.

Two repos that complete the system are intentionally not public: a private `skills` repo (operator's per-role agent instructions, somewhat sensitive) and a `vault` repo (the actual knowledge content). Their *shapes* are described in `docs/architecture.md`; this repo gives you everything needed to stand up your own version.

## Trying it

You'll need: a VPS, a Tailscale account, a Paperclip license, an Anthropic API key, an OpenAI API key (for Whisper), a Telegram bot token, and your own TG `user_id` for the allowlist.

The walkthrough in `infra/README.md` takes a fresh Ubuntu host to a running stack. The bot-specific env and run instructions are in `bot/README.md`. Reading order to understand the design: `docs/architecture.md` → `docs/paperclip-api-notes.md` → `docs/phase-2-lessons-learned.md`.

## License

MIT — see `LICENSE`.
