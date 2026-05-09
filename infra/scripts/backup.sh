#!/usr/bin/env bash
# backup.sh — pg_dump обеих БД с ротацией 7 дней.
# Запускать через cron, например ежедневно в 03:00:
#   crontab -e (под cos)
#   0 3 * * * /opt/arty-cos/infra/scripts/backup.sh >> /var/log/cos-backup.log 2>&1

set -euo pipefail

BACKUP_DIR=/var/backups/cos
RETENTION_DAYS=7
DATE=$(date +%Y-%m-%d_%H-%M)

mkdir -p "$BACKUP_DIR"

for DB in cos paperclip; do
    OUT="$BACKUP_DIR/${DB}_${DATE}.sql.gz"
    echo "[$(date -Iseconds)] Backing up $DB → $OUT"
    docker compose -f /opt/arty-cos/infra/docker-compose.yml exec -T postgres \
        pg_dump -U cos -d "$DB" --no-owner --clean --if-exists \
        | gzip > "$OUT"
done

# Ротация
find "$BACKUP_DIR" -name "*.sql.gz" -mtime +$RETENTION_DAYS -delete

echo "[$(date -Iseconds)] Backup done. Files in $BACKUP_DIR:"
ls -lh "$BACKUP_DIR" | tail -n 10
