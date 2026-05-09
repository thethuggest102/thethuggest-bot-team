# Architecture — Personal Team

> The high-level architectural document. Version 2.0.

## What this is

**Personal Team** — a single Paperclip "company" of AI agents that fronts a personal Chief-of-Staff system for a single operator. One Telegram chat is the only inbox; voice or text in, agents triage, delegate, act, report back.

## Key architectural decisions

### 1. One company, not five

The original plan split life-domains across five separate Paperclip companies (Personal / Knowledge / Brand / Side-Project / Work). After two days of real use, this was collapsed into **one Personal Team** with role specialization inside it.

**Why:**
- Real-world tasks cross domains (a coach payment is finance + health; a contact is project + knowledge).
- The CEO orchestrator must see all specialists, otherwise context-matching breaks down.
- One skills repo, one vault, one UI — fewer points of failure.
- Cost: ~$200/month for one team vs $700+ for five.
- Operational simplicity: one docker stack, one backup, one monitoring scope.

**When to split into a separate company:**
- Real compliance boundary (e.g. work-related data with NDA / KYC / AML obligations) — the only justified case.
- *Not* for "feels cleaner" structural reasons.

### 2. Voice-first interface

Primary input is a Telegram voice message. Whisper STT → text → CEO triage. Text works equally well, but the design optimizes for voice: short messages, fast acknowledgment, proactive briefings off the critical path (morning, evening).

### 3. Insightful — not just factual — responses

The biggest failure mode for this kind of system is "too dumb, no value." So every agent reply must contain **at least one useful angle beyond the recorded fact**.

Bad: `recorded €40 in food.`

Good: `recorded. food is at 32% of the monthly cap with 60% of the month still ahead — slow down?`

This is encoded in a shared skill (`_shared/response-style.md`) applied to all agents.

### 4. Approvals — soft for capture, hard for outbound action

| Action | Approval |
|--------|----------|
| Record a fact in the vault | None |
| Draft an email or TG message | None |
| **Send email/TG/comment on user's behalf** | **Per-action approval** |
| **Move money (payments, card-on-file bookings)** | **Forbidden** |
| **Auto-post to public channels** | **Forbidden (drafts only)** |
| Create a calendar event | Per-action approval |
| Web search for research | None |

### 5. Persistent state via two git repos + the infra repo

Three git repositories form the source of truth:

- **`<your-username>/skills`** — markdown instructions for agents. Pulled on heartbeat, no agent restart required. This is the main tuning channel.
- **`<your-username>/vault`** — Obsidian vault. All agents write here (with per-folder permissions); the operator reads in Obsidian.
- **`<your-username>/cos-infra`** (this repo) — docker-compose, bot code, docs.

The system is **infrastructure-as-code** — recoverable from git in roughly an hour after total VPS loss.

## Stack

```
┌─────────────────────────────────────────┐
│              Telegram bot               │
└────────────────┬────────────────────────┘
                 │
                 ▼
┌─────────────────────────────────────────┐
│  cos-bot (Python, aiogram, VPS)         │
│  - Whisper STT                          │
│  - POST issue → Paperclip API           │
│  - 5s polling of CEO's comments         │
│  - Forward to TG                        │
└────────────────┬────────────────────────┘
                 │ HTTP (paperclip:3100)
                 ▼
┌─────────────────────────────────────────┐
│  Paperclip (Docker, VPS)                │
│  - Personal Team company                │
│  - 5 agents (CEO, CFO, PM, CHO, EA)     │
│  - Routines (cron heartbeats)           │
│  - Approvals engine                     │
│  - Skills sync from skills repo         │
└─────┬───────────────────────────────┬───┘
      │                               │
      ▼                               ▼
┌─────────────────┐         ┌─────────────────┐
│  Obsidian vault │         │  Anthropic API  │
│   (host mount)  │         │  (Opus/Sonnet)  │
└─────────────────┘         └─────────────────┘
```

**Data flow:**
- TG → cos-bot → Paperclip API → CEO agent
- CEO ↔ specialists via `@`-mention in Paperclip issues
- Agents ↔ vault on the host (read/write)
- Vault on VPS ↔ GitHub ↔ Obsidian on the operator's machine (via git)
- CEO's reply → cos-bot → TG (via 5s polling)

## What the system does

- Captures facts (expenses, workouts, ideas) → vault
- Decomposes projects into tasks
- Daily briefings, weekly reviews, monthly reports
- Drafts outbound writes (emails, TG, calendar) → user approval
- Knowledge curation (links, MOC building) — folded into the PM role
- Pattern detection over time (spending, habits, productivity)

## What the system does not do

- Send anything on the user's behalf without approval
- Move money
- Auto-post to public channels
- Cross compliance boundaries into work-related data
- Provide medical diagnoses (observations + safety routing only)
- Provide investment recommendations (tracking + factual analysis only)
- Persist sensitive data (passwords, KYC, card numbers)

## Operational principles

1. **Voice-first** — UI optimizes for voice
2. **Insightful, not just factual** — every reply carries at least one angle
3. **Skills as the tuning channel** — all team-shape changes go through PRs to the skills repo
4. **Reversibility** — terminate an agent only on explicit instruction
5. **Audit trail** — every action logged in Paperclip
6. **Cost control** — per-agent + company-wide caps with monitoring
7. **Vault is the single source of truth** — no parallel state stores

## Failure modes — how this dies

Knowing these helps you avoid them:

1. **Noise** — too many proactive pings; user mutes the chat
2. **Dumbness** — agents emit obvious insights; user stops reading
3. **No habit** — user forgets to write into TG; system stays empty
4. **Cost runaway** — burn-rate exceeds proportional value
5. **Trust break** — an agent mistakenly sends something on the user's behalf

Mitigations are encoded in the skill set and the per-agent budgets.
