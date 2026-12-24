#!/usr/bin/env bash
# Build a single Architecture:all .deb for BeaconDeck.
#
# Usage: VERSION=1.0.0 packaging/build-deb.sh
# Output: dist/beacondeck_<VERSION>_all.deb
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

VERSION="${VERSION:-$(sed -n 's/^VERSION = "\(.*\)"/\1/p' argbd/argbd.py)}"
if [ -z "$VERSION" ]; then
    echo "build-deb: cannot determine VERSION" >&2
    exit 1
fi
OUT="${OUT:-$ROOT/dist}"
mkdir -p "$OUT"

BUILD="$(mktemp -d)"
trap 'rm -rf "$BUILD"' EXIT
PKG="$BUILD/beacondeck_${VERSION}_all"
APPDIR="$PKG/opt/stc-argb"

install -d -m 0755 \
    "$APPDIR/web" \
    "$PKG/usr/lib/systemd/system" \
    "$PKG/usr/share/doc/beacondeck" \
    "$PKG/DEBIAN"

install -m 0644 argbd/argbd.py argbd/effects.py argbd/hw.py "$APPDIR/"
install -m 0644 argbd/web/index.html argbd/web/style.css argbd/web/app.js "$APPDIR/web/"
install -m 0644 README.md LICENSE STC-ARGB-notes.md "$APPDIR/"
cp -a docs "$APPDIR/docs"
install -m 0644 argbd/config.example.json "$APPDIR/config.example.json"
install -m 0644 argbd/stc-argb-daemon.service "$PKG/usr/lib/systemd/system/stc-argb-daemon.service"

chmod -R u=rwX,go=rX "$APPDIR" "$PKG/usr/lib/systemd/system" "$PKG/usr/share/doc"

install -m 0644 README.md "$PKG/usr/share/doc/beacondeck/README.md"
install -m 0644 argbd/config.example.json "$PKG/usr/share/doc/beacondeck/config.example.json"
install -m 0644 LICENSE "$PKG/usr/share/doc/beacondeck/copyright"

SIZE="$(du -sk "$PKG" | awk '{print $1}')"
sed -e "s/@VERSION@/${VERSION}/g" -e "s/@INSTALLED_SIZE@/${SIZE}/g" \
    packaging/deb/control.in > "$PKG/DEBIAN/control"
install -m 0755 packaging/deb/postinst packaging/deb/prerm packaging/deb/postrm "$PKG/DEBIAN/"

( cd "$PKG" && find . -path ./DEBIAN -prune -o -type f -print \
    | sed 's|^\./||' | LC_ALL=C sort | xargs md5sum > DEBIAN/md5sums )

DEB="$OUT/beacondeck_${VERSION}_all.deb"
rm -f "$DEB"
dpkg-deb --root-owner-group --build "$PKG" "$DEB" >/dev/null
echo "built: $DEB ($(du -h "$DEB" | cut -f1))"
( cd "$OUT" && sha256sum "beacondeck_${VERSION}_all.deb" )