#!/usr/bin/env bash
# Бэкап базы данных через pg_dump внутри контейнера db.
# Запуск из корня репозитория: ./deploy/backup-db.sh [каталог_назначения]
# Восстановление: cat backups/file.dump | docker compose exec -T db pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --clean
set -euo pipefail
cd "$(dirname "$0")/.."
DEST="${1:-./backups}"
STAMP="$(date +%Y-%m-%d_%H%M%S)"
mkdir -p "$DEST"
FILE="$DEST/my_ai_search_${STAMP}.dump"
docker compose exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc' > "$FILE"
echo "Бэкап сохранён: $FILE ($(du -h "$FILE" | cut -f1))"
# Храним 14 последних бэкапов
ls -1t "$DEST"/my_ai_search_*.dump 2>/dev/null | tail -n +15 | xargs -r rm --
