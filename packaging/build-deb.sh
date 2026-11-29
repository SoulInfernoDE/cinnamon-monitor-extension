#!/bin/sh
# Builds build/cinnamon-monitor-extension_<version>_all.deb without debhelper.
set -e
VERSION="${1:?version}"
MAINTAINER="${DEB_MAINTAINER:-Soul Inferno DE <SoulInfernoDE@users.noreply.github.com>}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
STAGE="$ROOT/build/deb"

rm -rf "$STAGE"
make -C "$ROOT" install DESTDIR="$STAGE" >/dev/null
install -d "$STAGE/DEBIAN"
sed -e "s/@VERSION@/$VERSION/" -e "s/@MAINTAINER@/$MAINTAINER/" \
    "$ROOT/packaging/debian/control" > "$STAGE/DEBIAN/control"
for script in preinst postinst postrm; do
    install -m 755 "$ROOT/packaging/debian/$script" "$STAGE/DEBIAN/$script"
done
find "$STAGE" -name __pycache__ -prune -exec rm -rf {} +
echo "Installed-Size: $(du -k -s --apparent-size --exclude=DEBIAN "$STAGE" | cut -f1)" >> "$STAGE/DEBIAN/control.size"
sed -i -e "/^Priority:/r $STAGE/DEBIAN/control.size" "$STAGE/DEBIAN/control"
rm "$STAGE/DEBIAN/control.size"

dpkg-deb --root-owner-group --build "$STAGE" "$ROOT/build/cinnamon-monitor-extension_${VERSION}_all.deb"
