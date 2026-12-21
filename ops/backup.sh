#!/bin/sh
set -eu
umask 077
cd /backups
limit=${BACKUP_LIMIT:-2}
case "$limit" in
  0*|*[!0-9]*) echo "Invalid BACKUP_LIMIT" >&2; exit 1 ;;
esac
name="channelfy-$(date +%F).dump"
tmp=".$name.$$.part"
trap 'rm -f "$tmp"' EXIT
export PGPASSWORD="$POSTGRES_PASSWORD"
pg_dump -h db -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc --no-owner -f "$tmp"
pg_restore -l "$tmp" >/dev/null
mv "$tmp" "$name"
# Only validated daily dumps participate in rotation. Ignore manual exports.
for file in channelfy-*.dump youtrack-*.dump; do
    [ -f "$file" ] && [ ! -L "$file" ] || continue
    day=${file#*-}
    case "$day" in
        [0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9].dump)
            printf '%s %s\n' "$day" "$file" ;;
    esac
done | sort -k1,1r -k2,2 | {
    count=0
    while read -r day file; do
        count=$((count+1))
        if [ "$count" -gt "$limit" ]; then
            rm "$file"
        fi
    done
}
echo "Backup concluído: $name"
