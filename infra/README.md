# infra — Phase 0.5 (host bootstrap)

Brings a fresh Hetzner / DigitalOcean / generic-Ubuntu VPS to a state ready for `docker compose up`. After this you have:
- Hardened host (UFW, fail2ban, key-only SSH, unattended-upgrades)
- Tailscale in private mode (admin UIs reachable only over your tailnet)
- Docker + docker-compose plugin
- Postgres 16 in Docker with two databases (`paperclip`, `cos`)
- Compose scaffold ready for Paperclip (Phase 1) and the CoS bot (Phase 2)

## Prerequisites

1. **Create a VPS**
   - Recommended: ~4 vCPU / 8 GB RAM / 80–160 GB NVMe
   - Image: Ubuntu 24.04 LTS
   - Add your SSH public key during creation
   - Hostname suggestion: `cos-prod`

2. **Tailscale account** — free tier is sufficient (https://tailscale.com).

3. **Fork or clone this repo onto the VPS** at `/opt/arty-cos`.

## Step 1 — first SSH and bootstrap

```bash
ssh root@<VPS_IP>
git clone https://github.com/<your-username>/<repo>.git /opt/arty-cos
cd /opt/arty-cos/infra
bash bootstrap.sh
```

`bootstrap.sh` is idempotent. It:
- Updates the system + installs base tools
- Creates a non-root user `cos` with sudo NOPASSWD (key-only login)
- Hardens SSH (no root login, no password auth, MaxAuthTries=3)
- Configures UFW (only port 22 exposed; everything else only on `tailscale0`)
- Installs fail2ban with SSH jail
- Enables unattended-upgrades for security patches
- Installs Docker CE + compose plugin

Then log out of root and re-enter as `cos`:

```bash
ssh cos@<VPS_IP>
cd /opt/arty-cos/infra
```

## Step 2 — Tailscale

```bash
bash scripts/setup-tailscale.sh
```

This script will print a browser URL for authentication. After approving, note the tailnet hostname (e.g. `cos-prod.tail-XXXXX.ts.net`) — you'll need it in `.env`.

## Step 3 — environment variables

```bash
cp .env.example .env
nano .env
```

Fill at minimum:
- `POSTGRES_PASSWORD` — generate via `openssl rand -base64 32`
- `TAILSCALE_HOSTNAME` — the hostname from step 2
- `BETTER_AUTH_SECRET`, `PAPERCLIP_AGENT_JWT_SECRET` — `openssl rand -hex 32` each
- `PAPERCLIP_PUBLIC_URL`, `PAPERCLIP_ALLOWED_HOSTNAMES` — derived from `TAILSCALE_HOSTNAME`

API keys (Anthropic, OpenAI, TG bot) can be filled later as you light up phases 1–2.

## Step 4 — bring up Postgres

```bash
docker compose up -d postgres
docker compose logs -f postgres   # wait for "ready to accept connections"
```

Verify both databases were created:

```bash
docker compose exec postgres psql -U cos -l   # should show paperclip and cos
```

## Step 5 — final sanity checks

```bash
sudo ufw status verbose                # active, only :22 incoming
sudo systemctl status fail2ban         # active
tailscale status                       # peer machines visible
docker network ls | grep arty-cos      # network created
```

If all four are green, Phase 0.5 is closed — proceed to Paperclip (Phase 1).

## Layout

```
infra/
├── README.md               ◄── this file
├── bootstrap.sh            ◄── one-shot host setup
├── docker-compose.yml      ◄── postgres + paperclip + cos-bot stack
├── .env.example            ◄── env template
├── postgres/
│   └── init.sql            ◄── creates paperclip + cos DBs on first start
├── paperclip-patches/      ◄── bind-mount patches for upstream Paperclip image
│                              (see paperclip-patches/README.md)
└── scripts/
    ├── setup-tailscale.sh  ◄── interactive Tailscale install
    └── backup.sh           ◄── daily pg_dump of both DBs (cron-driven)
```

## Backups

`scripts/backup.sh` does `pg_dump` of both databases into `/var/backups/cos/` with 7-day rotation. Wire it into cron:

```cron
0 3 * * * /opt/arty-cos/infra/scripts/backup.sh >> /var/log/cos-backup.log 2>&1
```

For production-grade offsite backups, restic to a Hetzner Storage Box (~€3/month for 1 TB) is a low-friction next step.

## Security posture — what's load-bearing

- **SSH:** key-only, root login disabled, password auth disabled
- **Tailscale:** every admin interface (Paperclip UI, Postgres) reachable only via tailnet
- **UFW:** only `:22` exposed publicly; everything else on `tailscale0` or Docker internal
- **Postgres:** bound to `127.0.0.1` only — accessible via Docker network or SSH tunnel
- **Secrets:** `.env` is `.gitignore`d; never commit it

## Recovery

- `bootstrap.sh` is idempotent — re-running is safe.
- `docker compose down -v` will wipe volumes (including Postgres data). Only do this before any real data is loaded.
