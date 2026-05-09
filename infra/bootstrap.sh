#!/usr/bin/env bash
# bootstrap.sh — поднимает свежую Ubuntu 24.04 до состояния "готов к docker compose up"
# Идемпотентен: можно перезапускать.

set -euo pipefail

# ─── helpers ──────────────────────────────────────────────────────────────────
log()  { printf '\033[1;36m[bootstrap]\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m[warn]\033[0m %s\n' "$*"; }
die()  { printf '\033[1;31m[error]\033[0m %s\n' "$*" >&2; exit 1; }

# ─── preflight ────────────────────────────────────────────────────────────────
[[ $EUID -eq 0 ]] || die "Запускай под root: sudo bash bootstrap.sh"
. /etc/os-release
[[ "${ID:-}" == "ubuntu" && "${VERSION_ID:-}" == "24.04" ]] \
    || warn "Скрипт писался под Ubuntu 24.04, у тебя ${PRETTY_NAME:-?}. Продолжаю на свой страх."

# ─── 1. system update ─────────────────────────────────────────────────────────
log "Обновляю систему..."
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get upgrade -yqq
apt-get install -yqq \
    ca-certificates curl gnupg lsb-release \
    ufw fail2ban unattended-upgrades \
    git htop tmux jq vim ncdu

# ─── 2. non-root user `cos` ───────────────────────────────────────────────────
if id cos &>/dev/null; then
    log "User 'cos' уже существует, пропускаю."
else
    log "Создаю user 'cos'..."
    useradd -m -s /bin/bash -G sudo cos
    # Скопировать SSH-ключи root → cos (чтобы можно было сразу зайти)
    if [[ -f /root/.ssh/authorized_keys ]]; then
        mkdir -p /home/cos/.ssh
        cp /root/.ssh/authorized_keys /home/cos/.ssh/
        chown -R cos:cos /home/cos/.ssh
        chmod 700 /home/cos/.ssh
        chmod 600 /home/cos/.ssh/authorized_keys
        log "SSH-ключи root скопированы пользователю cos."
    else
        warn "/root/.ssh/authorized_keys не найден. Добавь ключи cos вручную."
    fi
    # Sudo без пароля (т.к. логин по ключу, password auth выключен)
    echo "cos ALL=(ALL) NOPASSWD:ALL" > /etc/sudoers.d/cos
    chmod 440 /etc/sudoers.d/cos
fi

# ─── 3. SSH lockdown ──────────────────────────────────────────────────────────
log "Жёсткие SSH-настройки..."
SSHD_CONF=/etc/ssh/sshd_config.d/99-arty-cos.conf
cat > "$SSHD_CONF" <<'EOF'
# arty-cos hardened SSH
PermitRootLogin no
PasswordAuthentication no
PubkeyAuthentication yes
KbdInteractiveAuthentication no
ChallengeResponseAuthentication no
X11Forwarding no
MaxAuthTries 3
LoginGraceTime 30
EOF
systemctl restart ssh

# ─── 4. UFW ───────────────────────────────────────────────────────────────────
log "Настраиваю UFW..."
ufw --force reset >/dev/null
ufw default deny incoming
ufw default allow outgoing
ufw allow 22/tcp comment 'SSH'
# Tailscale interface — всё разрешено (фактический доступ контролит ACL Tailscale)
ufw allow in on tailscale0
ufw --force enable

# ─── 5. fail2ban ──────────────────────────────────────────────────────────────
log "Настраиваю fail2ban..."
cat > /etc/fail2ban/jail.d/sshd.local <<'EOF'
[sshd]
enabled  = true
port     = ssh
backend  = systemd
maxretry = 3
findtime = 10m
bantime  = 1h
EOF
systemctl enable --now fail2ban
systemctl restart fail2ban

# ─── 6. unattended-upgrades ───────────────────────────────────────────────────
log "Включаю автообновления безопасности..."
dpkg-reconfigure -f noninteractive unattended-upgrades >/dev/null
cat > /etc/apt/apt.conf.d/52arty-cos-auto-upgrades <<'EOF'
APT::Periodic::Update-Package-Lists "1";
APT::Periodic::Unattended-Upgrade "1";
APT::Periodic::AutocleanInterval "7";
Unattended-Upgrade::Automatic-Reboot "false";
EOF

# ─── 7. Docker ────────────────────────────────────────────────────────────────
if command -v docker &>/dev/null; then
    log "Docker уже установлен, пропускаю."
else
    log "Устанавливаю Docker (official repo)..."
    install -m 0755 -d /etc/apt/keyrings
    curl -fsSL https://download.docker.com/linux/ubuntu/gpg | \
        gpg --dearmor -o /etc/apt/keyrings/docker.gpg
    chmod a+r /etc/apt/keyrings/docker.gpg
    echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.gpg] \
https://download.docker.com/linux/ubuntu $(lsb_release -cs) stable" \
        > /etc/apt/sources.list.d/docker.list
    apt-get update -qq
    apt-get install -yqq docker-ce docker-ce-cli containerd.io \
                         docker-buildx-plugin docker-compose-plugin
    systemctl enable --now docker
fi
# Добавляем cos в docker group
usermod -aG docker cos

# ─── 8. project dirs ──────────────────────────────────────────────────────────
log "Готовлю директории проекта..."
mkdir -p /opt/arty-cos
chown -R cos:cos /opt/arty-cos
mkdir -p /var/backups/cos
chown -R cos:cos /var/backups/cos

# ─── 9. summary ───────────────────────────────────────────────────────────────
cat <<'EOF'

╭──────────────────────────────────────────────────────────────╮
│                                                              │
│   Bootstrap завершён.                                        │
│                                                              │
│   Дальше:                                                    │
│     1. exit (выйти из root-сессии)                           │
│     2. ssh cos@<VPS_IP>                                      │
│     3. cd /opt/arty-cos/infra                                │
│     4. bash scripts/setup-tailscale.sh                       │
│     5. cp .env.example .env && nano .env                     │
│     6. docker compose up -d postgres                         │
│                                                              │
╰──────────────────────────────────────────────────────────────╯

EOF
