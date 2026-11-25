#!/bin/sh
set -eu
umask 077

deploy_dir=/opt/framedrama/deploy
backup_dir=/opt/framedrama/backups
timestamp=$(date -u +%Y%m%dT%H%M%SZ)

mkdir -p "$backup_dir"
cd "$deploy_dir"
docker compose -p framedrama exec -T db \
  pg_dump -U framedrama -d framedrama -Fc > "$backup_dir/database-$timestamp.dump"
find "$backup_dir" -type f -name 'database-*.dump' -mtime +6 -delete
