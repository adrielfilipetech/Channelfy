#!/bin/sh
set -eu
# BusyBox crond uses the system timezone.
cp "/usr/share/zoneinfo/$TZ" /etc/localtime
echo '0 3 * * * /bin/sh /ops/backup.sh >>/proc/1/fd/1 2>>/proc/1/fd/2' > /etc/crontabs/root
exec crond -f -l 7 -L /dev/stdout
