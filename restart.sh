#!/bin/sh
# restart.sh - bounce the service after editing config.ini or the script.
SERVICE_LINK="/service/dbus-warp3-smart"
echo "Restarting ${SERVICE_LINK}..."
svc -t "${SERVICE_LINK}" || {
    echo "Failed - is the service installed? Try install.sh first."
    exit 1
}
echo "Done. Logs: tail -F ${SERVICE_LINK}/log/main/current | tai64nlocal"
