#!/bin/sh
# Create a private workspace for a manual update, outside the installation.
set -eu
umask 077
root="${HOME:?}/channelfy-maintenance"
label=${1:-update}
case "$label" in
    *[!a-zA-Z0-9_-]*) echo "Invalid maintenance label" >&2; exit 1 ;;
esac
[ ! -L "$root" ] || exit 1
mkdir -p "$root"
chmod 700 "$root"
mktemp -d "$root/$label.XXXXXXXX"
