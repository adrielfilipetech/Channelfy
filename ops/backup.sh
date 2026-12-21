#!/bin/sh
set -eu
umask 077
cd /backups
name="channelfy-$(date +%F).dump"
tmp=".$name.$$.part"
trap 'rm -f "$tmp"' EXIT
export PGPASSWORD="$POSTGRES_PASSWORD"
pg_dump -h db -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc --no-owner -f "$tmp"
pg_restore -l "$tmp" >/dev/null
mv "$tmp" "$name"
# Daily copies for today and yesterday only. Snapshots in the database last 28 days.
find . \( -name 'channelfy-????-??-??.dump' -o -name 'youtrack-????-??-??.dump' \) -type f -mmin +2820 -delete
echo "Backup concluído: $name"
