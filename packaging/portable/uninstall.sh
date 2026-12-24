#!/bin/sh
# BeaconDeck portable uninstaller for Linux
set -eu

APP_DIR=/opt/stc-argb
CONF_DIR=/etc/stc-argb
STATE_DIR=/var/lib/stc-argb
UNIT_NAME=stc-argb-daemon.service
UNIT_DIR=/usr/lib/systemd/system
PURGE=0

for arg in "$@"; do
    case "$arg" in
        --purge) PURGE=1 ;;
        -h|--help)
            echo "Usage: sudo ./uninstall.sh [--purge]"
            echo "  --purge   also remove $CONF_DIR and $STATE_DIR"
            exit 0
            ;;
        *)
            echo "unknown option: $arg" >&2
            exit 2
            ;;
    esac
done

if [ "$(id -u)" -ne 0 ]; then
    echo "error: please run as root: sudo $0" >&2
    exit 1
fi

if [ -d /run/systemd/system ] && command -v systemctl >/dev/null 2>&1; then
    systemctl stop "$UNIT_NAME" >/dev/null 2>&1 || true
    systemctl disable "$UNIT_NAME" >/dev/null 2>&1 || true
fi
rm -f "$UNIT_DIR/$UNIT_NAME"
if [ -d /run/systemd/system ] && command -v systemctl >/dev/null 2>&1; then
    systemctl daemon-reload >/dev/null 2>&1 || true
fi

rm -rf "$APP_DIR"
if [ "$PURGE" = 1 ]; then
    rm -rf "$CONF_DIR" "$STATE_DIR"
    echo "Removed BeaconDeck, config and state."
else
    echo "Removed BeaconDeck application files; kept $CONF_DIR and $STATE_DIR (use --purge to remove)."
fi