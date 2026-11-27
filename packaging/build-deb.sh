#!/bin/sh
# Build dist/snap-orphans_<version>_all.deb with plain dpkg-deb (no debhelper needed),
# plus dist/snap-orphans (the single-file release asset).
#   sh packaging/build-deb.sh
set -eu
umask 022

cd "$(dirname "$0")/.."
VERSION=$(python3 -c 'import snap_orphans; print(snap_orphans.__version__)')
MAINTAINER=${DEB_MAINTAINER:-"Saikat Roy <noreply@users.noreply.github.com>"}
OUT="$PWD/dist"
# Build in /tmp so file modes are right even if the repo is on NTFS/FAT.
WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT
ROOT="$WORK/snap-orphans_${VERSION}_all"

install -d "$ROOT/DEBIAN" "$ROOT/usr/bin" "$ROOT/usr/share/doc/snap-orphans"
install -m 0755 snap_orphans.py "$ROOT/usr/bin/snap-orphans"
sed -i '1s|.*|#!/usr/bin/python3|' "$ROOT/usr/bin/snap-orphans"
install -m 0644 README.md "$ROOT/usr/share/doc/snap-orphans/README.md"
gzip -9n -c CHANGELOG.md > "$ROOT/usr/share/doc/snap-orphans/changelog.gz"
chmod 0644 "$ROOT/usr/share/doc/snap-orphans/changelog.gz"
{
  echo "Format: https://www.debian.org/doc/packaging-manuals/copyright-format/1.0/"
  echo "Upstream-Name: snap-orphans"
  echo
  echo "Files: *"
  echo "License: MIT"
  sed 's/^$/./; s/^/ /' LICENSE
} > "$ROOT/usr/share/doc/snap-orphans/copyright"
chmod 0644 "$ROOT/usr/share/doc/snap-orphans/copyright"

cat > "$ROOT/DEBIAN/control" <<EOF
Package: snap-orphans
Version: $VERSION
Section: admin
Priority: optional
Architecture: all
Depends: python3 (>= 3.8), snapd
Maintainer: $MAINTAINER
Homepage: https://github.com/saikatnjm/snap-orphans
Description: find and safely remove unused snaps and leftovers
 snap-orphans reports the disk space snapd leaves behind: content runtimes
 nothing connects to any more, base snaps no installed snap uses, old disabled
 revisions, and the automatic snapshots made by "snap remove". It is read-only
 by default; "snap-orphans clean" previews, asks, and removes with the official
 snap command.
EOF

mkdir -p "$OUT"
dpkg-deb --root-owner-group --build "$ROOT" "$OUT/snap-orphans_${VERSION}_all.deb" >/dev/null
install -m 0755 "$ROOT/usr/bin/snap-orphans" "$OUT/snap-orphans"
echo "Built:"
ls -l "$OUT/snap-orphans_${VERSION}_all.deb" "$OUT/snap-orphans"
