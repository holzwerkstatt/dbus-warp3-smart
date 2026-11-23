#!/bin/sh
# uninstall.sh — stop the service, remove the symlink, clean up rc.local.
# Files in /data/dbus-warp3-smart/ are NOT deleted; remove the directory
# manually after running this if you want a complete cleanup.

set -e

SCRIPT_DIR="$( cd "$( dirname "$0" )" && pwd )"
SERVICE_NAME="dbus-warp3-smart"
SERVICE_DIR="${SCRIPT_DIR}/service"
SERVICE_LINK="/service/${SERVICE_NAME}"
RC_LOCAL="/data/rc.local"

echo "Stopping ${SERVICE_NAME}..."
svc -d "${SERVICE_LINK}" 2>/dev/null || true
svc -d "${SERVICE_LINK}/log" 2>/dev/null || true

echo "Removing service symlink..."
rm -f "${SERVICE_LINK}"

if [ -f "${RC_LOCAL}" ]; then
    if grep -Fq "${SERVICE_DIR} ${SERVICE_LINK}" "${RC_LOCAL}"; then
        echo "Removing rc.local entry..."
        grep -Fv "${SERVICE_DIR} ${SERVICE_LINK}" "${RC_LOCAL}" > "${RC_LOCAL}.tmp" || true
        cat "${RC_LOCAL}.tmp" > "${RC_LOCAL}"
        rm -f "${RC_LOCAL}.tmp"
    fi
fi

echo "Done. Files in ${SCRIPT_DIR} were left in place."
