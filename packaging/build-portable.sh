#!/usr/bin/env bash
# Build the portable "binary" tarball for non-deb Linux systems.
#
# Usage: VERSION=1.0.0 packaging/build-portable.sh
# Output: dist/beacondeck-<VERSION>-linux-any.tar.gz
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

VERSION="${VERSION:-$(sed -n 's/^VERSION = "\(.*\)"/\1/p' argbd/argbd.py)}"
if [ -z "$VERSION" ]; then
    echo "build-portable: cannot determine VERSION" >&2
    exit 1
fi
OUT="${OUT:-$ROOT/dist}"
mkdir -p "$OUT"

BUILD="$(mktemp -d)"
trap 'rm -rf "$BUILD"' EXIT
STAGE="$BUILD/beacondeck-${VERSION}"

install -d -m 0755 "$STAGE/opt/stc-argb/web" "$STAGE/systemd" "$STAGE/docs"

install -m 0644 argbd/argbd.py argbd/effects.py argbd/hw.py "$STAGE/opt/stc-argb/"
install -m 0644 argbd/web/index.html argbd/web/style.css argbd/web/app.js "$STAGE/opt/stc-argb/web/"
install -m 0644 README.md LICENSE STC-ARGB-notes.md "$STAGE/"
cp -a docs/. "$STAGE/docs/"
install -m 0644 argbd/config.example.json "$STAGE/config.example.json"
install -m 0644 argbd/stc-argb-daemon.service "$STAGE/systemd/stc-argb-daemon.service"
chmod -R u=rwX,go=rX "$STAGE"
install -m 0755 packaging/portable/install.sh packaging/portable/uninstall.sh "$STAGE/"

TARBALL="$OUT/beacondeck-${VERSION}-linux-any.tar.gz"
rm -f "$TARBALL"
tar -C "$BUILD" --sort=name --mtime='UTC 2026-01-01' --owner=0 --group=0 --numeric-owner \
    -czf "$TARBALL" "beacondeck-${VERSION}"
echo "built: $TARBALL ($(du -h "$TARBALL" | cut -f1))"
( cd "$OUT" && sha256sum "beacondeck-${VERSION}-linux-any.tar.gz" )