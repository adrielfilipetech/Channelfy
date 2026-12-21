#!/bin/sh
# Run inside a disposable postgres:17-alpine container with /backups on tmpfs.
set -eu
cd /backups
[ -z "$(ls -A)" ] || exit 1
export POSTGRES_PASSWORD=test POSTGRES_USER=test POSTGRES_DB=test BACKUP_LIMIT=2
mkdir /tmp/mock-bin
export PATH=/tmp/mock-bin:$PATH
printf '#!/bin/sh\nfor arg do last=$arg; done\necho data > "$last"\n' > /tmp/mock-bin/pg_dump
printf '#!/bin/sh\nexit "$VALIDATION"\n' > /tmp/mock-bin/pg_restore
chmod +x /tmp/mock-bin/*
touch youtrack-2000-01-01.dump channelfy-2000-01-02.dump channelfy-2000-01-01-123456.dump
if VALIDATION=1 sh /ops/backup.sh; then exit 1; fi
test -f youtrack-2000-01-01.dump
test ! -e "channelfy-$(date +%F).dump"
VALIDATION=0 sh /ops/backup.sh
test ! -e youtrack-2000-01-01.dump
test -f channelfy-2000-01-02.dump
test -s "channelfy-$(date +%F).dump"
BACKUP_LIMIT=1 VALIDATION=0 sh /ops/backup.sh
test ! -e channelfy-2000-01-02.dump
test -f channelfy-2000-01-01-123456.dump
