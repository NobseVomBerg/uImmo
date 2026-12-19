#!/bin/sh
# Start script of the container.
#
# Docker creates the folder of a bind mount as root (Unraid: /mnt/user/appdata/...). If the
# container starts as root (the default), the data directory is handed to the app user once
# and the rights are dropped. A container started with --user skips that and starts directly.
#
# UIMMO_DEMO=1 creates the demo user and the made-up demo data on first start.
set -e

ARGS="--host 0.0.0.0 --port 8090"
if [ "${UIMMO_DEMO:-}" = "1" ]; then
    ARGS="$ARGS --demo"
fi

if [ "$(id -u)" = "0" ]; then
    if [ "$(stat -c %u /data)" != "1000" ]; then
        chown -R uimmo:uimmo /data
    fi
    # ARGS holds only the fixed words from above, never a value from the environment
    exec su -s /bin/sh uimmo -c "exec /usr/local/bin/python /app/main.py $ARGS"
fi

exec python /app/main.py $ARGS
