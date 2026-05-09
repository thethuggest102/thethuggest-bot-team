#!/usr/bin/env bash
# setup-tailscale.sh — устанавливает Tailscale и поднимает в private mode.
# Запускать под пользователем cos (sudo внутри).

set -euo pipefail

log()  { printf '\033[1;36m[tailscale]\033[0m %s\n' "$*"; }
die()  { printf '\033[1;31m[error]\033[0m %s\n' "$*" >&2; exit 1; }

# ─── 1. install ───────────────────────────────────────────────────────────────
if command -v tailscale &>/dev/null; then
    log "Tailscale уже установлен ($(tailscale version | head -1))"
else
    log "Устанавливаю Tailscale..."
    curl -fsSL https://tailscale.com/install.sh | sudo sh
fi

# ─── 2. start daemon ──────────────────────────────────────────────────────────
sudo systemctl enable --now tailscaled

# ─── 3. interactive auth ──────────────────────────────────────────────────────
if tailscale status &>/dev/null && [[ $(tailscale status --json | jq -r .BackendState) == "Running" ]]; then
    log "Tailscale уже авторизован, пропускаю."
else
    log "Сейчас откроется URL для авторизации в браузере."
    log "Открой его, залогинься в Tailscale, подтверди добавление машины."
    log ""
    # --ssh: разрешить SSH через Tailscale (опционально, можно убрать)
    # --hostname: чистое имя машины в tailnet
    sudo tailscale up \
        --hostname=arty-cos-prod \
        --ssh \
        --accept-routes \
        --operator=cos
fi

# ─── 4. enable Tailscale Serve для HTTPS-проксирования ────────────────────────
# Это позволит позже одной командой выставить Paperclip UI наружу через HTTPS:
#   sudo tailscale serve --bg --https=443 --set-path=/ http://localhost:3100
# Сертификаты Tailscale выдаёт автоматически.

# ─── 5. summary ───────────────────────────────────────────────────────────────
TS_IP=$(tailscale ip -4)
TS_HOST=$(tailscale status --json | jq -r '.Self.DNSName' | sed 's/\.$//')

cat <<EOF

╭──────────────────────────────────────────────────────────────╮
│                                                              │
│   Tailscale готов.                                           │
│                                                              │
│   Tailnet IP:   $TS_IP
│   Tailnet host: $TS_HOST
│                                                              │
│   Запиши это в .env как TAILSCALE_HOSTNAME.                  │
│                                                              │
│   Проверка с локальной машины (после установки Tailscale     │
│   на твой ноут/телефон и логина в тот же tailnet):           │
│                                                              │
│     ping $TS_IP
│     ssh cos@$TS_HOST
│                                                              │
╰──────────────────────────────────────────────────────────────╯

EOF
