#!/bin/sh
# Nightly backup. Clinical content inside stays encrypted; store LUMINA_DATA_KEYS somewhere else, never beside it.
set -eu
cd "$(dirname "$0")/.."
mkdir -p backups && chmod 700 backups
f="backups/lumina-$(date +%Y%m%d-%H%M).dump"
docker compose exec -T db pg_dump -U lumina -Fc lumina > "$f.part"
mv "$f.part" "$f"
find backups -name 'lumina-*.dump' -mtime +"${KEEP_DAYS:-14}" -delete
echo "Saved $f"
