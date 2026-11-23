#!/bin/sh
# install.sh — register dbus-warp3-smart as a Venus OS service.
#
# Run this once after copying the project to /data/dbus-warp3-smart/ and
# editing config.ini. It:
#   1. makes the run scripts executable
#   2. symlinks the service into /service so daemontools picks it up
#   3. appends an rc.local hook so the symlink survives a firmware upgrade
#
# Re-running it is safe (idempotent).

set -e

SCRIPT_DIR="$( cd "$( dirname "$0" )" && pwd )"
SERVICE_NAME="dbus-warp3-smart"
SERVICE_DIR="${SCRIPT_DIR}/service"
SERVICE_LINK="/service/${SERVICE_NAME}"
RC_LOCAL="/data/rc.local"

if [ ! -f "${SCRIPT_DIR}/config.ini" ]; then
    echo "ERROR: ${SCRIPT_DIR}/config.ini not found."
    echo "       Copy config.sample.ini to config.ini and edit it first."
    exit 1
fi

echo "Setting executable bits..."
chmod 755 "${SCRIPT_DIR}/dbus-warp3-smart.py"
# service/run uses the real install path, so copies in other folders work too
printf '#!/bin/sh\nexec 2>&1\nexec /usr/bin/python3 %s/dbus-warp3-smart.py\n' "${SCRIPT_DIR}" > "${SERVICE_DIR}/run"
chmod 755 "${SERVICE_DIR}/run"
chmod 755 "${SERVICE_DIR}/log/run"
chmod 755 "${SCRIPT_DIR}/install.sh" "${SCRIPT_DIR}/uninstall.sh" "${SCRIPT_DIR}/restart.sh" 2>/dev/null || true

# Venus OS firmware updates wipe /service. /data/rc.local is preserved, so
# restoring the symlink from there makes the install survive upgrades.
if [ ! -f "${RC_LOCAL}" ]; then
    echo "#!/bin/sh" > "${RC_LOCAL}"
    chmod 755 "${RC_LOCAL}"
fi

LINK_CMD="ln -sfn ${SERVICE_DIR} ${SERVICE_LINK}"
# drop the entry written by older versions (ln -sf without -n)
OLD_CMD="ln -sf ${SERVICE_DIR} ${SERVICE_LINK}"
if grep -Fxq "${OLD_CMD}" "${RC_LOCAL}"; then
    grep -Fxv "${OLD_CMD}" "${RC_LOCAL}" > "${RC_LOCAL}.tmp" || true
    cat "${RC_LOCAL}.tmp" > "${RC_LOCAL}"
    rm -f "${RC_LOCAL}.tmp"
fi
rm -f "${SERVICE_DIR}/service"

if ! grep -Fxq "${LINK_CMD}" "${RC_LOCAL}"; then
    echo "Adding service symlink to ${RC_LOCAL} (survives firmware updates)"
    echo "${LINK_CMD}" >> "${RC_LOCAL}"
fi

echo "Linking service into /service ..."
ln -sfn "${SERVICE_DIR}" "${SERVICE_LINK}"

echo
echo "NOTE: unofficial driver, use at your own risk. It controls charging and"
echo "      shows estimated values for a wallbox without meter. No warranty,"
echo "      no liability - see README.md."
echo
echo "Installed. daemontools will start the service shortly."
echo "Check it with:    svstat ${SERVICE_LINK}"
echo "Tail logs with:   tail -F ${SERVICE_DIR}/log/main/current | tai64nlocal"
