#!/bin/sh
# BeaconDeck portable installer for Linux (systemd optional)
set -eu

APP_DIR=/opt/stc-argb
CONF_DIR=/etc/stc-argb
STATE_DIR=/var/lib/stc-argb
UNIT_NAME=stc-argb-daemon.service
UNIT_DIR=/usr/lib/systemd/system
NO_START=0

case "${1:-}" in
    "") ;;
    --no-start) NO_START=1 ;;
    -h|--help)
        echo "Usage: sudo ./install.sh [--no-start]"
        echo "  --no-start   install files, enable the service, but do not start it (systemd)"
        exit 0
        ;;
    *)
        echo "unknown option: $1" >&2
        exit 2
        ;;
esac

if [ "$(id -u)" -ne 0 ]; then
    echo "error: please run as root: sudo $0" >&2
    exit 1
fi

SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)

if ! command -v python3 >/dev/null 2>&1; then
    echo "error: python3 (>= 3.7) is required" >&2
    exit 1
fi
if ! python3 -c 'import sys; raise SystemExit(0 if sys.version_info[:2] >= (3, 7) else 1)'; then
    echo "error: python3 >= 3.7 is required (found $(python3 --version 2>&1))" >&2
    exit 1
fi

echo "Installing BeaconDeck into $APP_DIR ..."
install -d -m 0755 "$APP_DIR" "$APP_DIR/web" "$CONF_DIR" "$STATE_DIR"

install -m 0644 "$SCRIPT_DIR/opt/stc-argb/argbd.py" "$APP_DIR/argbd.py"
install -m 0644 "$SCRIPT_DIR/opt/stc-argb/effects.py" "$APP_DIR/effects.py"
install -m 0644 "$SCRIPT_DIR/opt/stc-argb/hw.py" "$APP_DIR/hw.py"
install -m 0644 "$SCRIPT_DIR/opt/stc-argb/web/index.html" "$APP_DIR/web/index.html"
install -m 0644 "$SCRIPT_DIR/opt/stc-argb/web/style.css" "$APP_DIR/web/style.css"
install -m 0644 "$SCRIPT_DIR/opt/stc-argb/web/app.js" "$APP_DIR/web/app.js"
install -m 0644 "$SCRIPT_DIR/README.md" "$APP_DIR/README.md"
install -m 0644 "$SCRIPT_DIR/LICENSE" "$APP_DIR/LICENSE"
install -m 0644 "$SCRIPT_DIR/config.example.json" "$APP_DIR/config.example.json"
if [ -d "$SCRIPT_DIR/docs" ]; then
    rm -rf "$APP_DIR/docs"
    cp -a "$SCRIPT_DIR/docs" "$APP_DIR/docs"
fi

if [ ! -f "$CONF_DIR/config.json" ]; then
    install -m 0644 "$SCRIPT_DIR/config.example.json" "$CONF_DIR/config.json"
    echo "Created $CONF_DIR/config.json"
else
    echo "Keeping existing $CONF_DIR/config.json"
fi

SYSTEMD=0
if [ -d /run/systemd/system ] && command -v systemctl >/dev/null 2>&1; then
    SYSTEMD=1
fi

if [ "$SYSTEMD" = 1 ]; then
    install -d -m 0755 "$UNIT_DIR"
    install -m 0644 "$SCRIPT_DIR/systemd/$UNIT_NAME" "$UNIT_DIR/$UNIT_NAME"
    systemctl daemon-reload >/dev/null 2>&1 || true
    systemctl enable "$UNIT_NAME" >/dev/null 2>&1 || true
    if [ "$NO_START" = 0 ]; then
        if systemctl restart "$UNIT_NAME"; then
            echo "Service enabled and started: $UNIT_NAME"
        else
            echo "warning: failed to start $UNIT_NAME; check: systemctl status $UNIT_NAME" >&2
        fi
    else
        echo "Service installed and enabled (not started because of --no-start)."
    fi
    echo "Web console: http://<this-host-ip>:26666/  (local: http://127.0.0.1:26666/)"
else
    echo "systemd not detected: files installed under $APP_DIR, no service was registered."
    echo "Start manually as root:"
    echo "  python3 $APP_DIR/argbd.py --config $CONF_DIR/config.json --state-file $STATE_DIR/state.json"
fi