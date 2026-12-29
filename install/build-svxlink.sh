#!/bin/bash
# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Frank, DF6AX (https://df6ax.de)
#
# Baut SvxLink von github.com/sm0svx/svxlink für FMNetWeb.
# Raspberry Pi OS bookworm liefert nur 19.09 ohne Talkgroups und
# NodeInfo, deshalb wird die im FM-Funknetz übliche Version aus dem Quellcode
# gebaut. Nur der Teil svxlink (Node) wird benötigt.
# Für den UDP-Ton von FMNetWeb entfallen die festen Sprachfilter bei 300 Hz
# und um 5 kHz. Hochpass und Tiefpass stellt der Browser ein.
# Ein vorhandener Bau bleibt erhalten. Unveränderte Quellen behalten ihre
# Zeitstempel, damit ein Update nur die geänderten Dateien neu übersetzt.
#
# Aufruf: sudo bash build-svxlink.sh [TAG]   (Standard: 24.02)
set -euo pipefail
TAG="${1:-24.02}"
SRC=/usr/local/src/svxlink
BUILD="$SRC/src/build"
STAMP="$SRC/src/.fmnetweb-build.stamp"
LOG=/var/log/fmnetweb-svxlink-build.log
BUILD_PACKAGES=(
  git patch cmake g++ make pkg-config groff dpkg-dev
  libsigc++-2.0-dev libgsm1-dev libpopt-dev tcl-dev
  libgcrypt20-dev libssl-dev libspeex-dev libopus-dev
  libasound2-dev libjsoncpp-dev libcurl4-openssl-dev libgpiod-dev
)
exec > >(tee "$LOG") 2>&1
echo "=== SvxLink $TAG bauen: $(date) ==="

packages_installed() {
    local pkg status
    for pkg in "$@"; do
        status="$(dpkg-query -W -f='${db:Status-Abbrev}' "$pkg" 2>/dev/null || true)"
        [[ $status == ii* ]] || return 1
    done
}

source_files() {
    find "$SRC/src" -path "$BUILD" -prune -o -type f \( \
        -name '*.c' -o -name '*.cpp' -o -name '*.h' -o -name '*.hpp' \
        -o -name 'CMakeLists.txt' -o -name '*.cmake' \
    \) -print0
}

write_stamp() {
    local file hash mtime
    {
        echo "# fmnetweb-svxlink-build $TAG"
        while IFS= read -r -d '' file; do
            hash="$(sha256sum "$file" | awk '{print $1}')"
            mtime="$(stat -c %Y "$file")"
            printf '%s %s %s\n' "$hash" "$mtime" "${file#"$SRC"/}"
        done < <(source_files)
    } > "$STAMP"
}

restore_source_mtimes() {
    local saved_tag hash mtime rel now
    [ -f "$STAMP" ] || return 1
    read -r _ _ saved_tag < "$STAMP" || return 1
    [ "$saved_tag" = "$TAG" ] || return 1
    while read -r hash mtime rel; do
        [ -n "${rel:-}" ] || continue
        [ -f "$SRC/$rel" ] || continue
        now="$(sha256sum "$SRC/$rel" | awk '{print $1}')"
        if [ "$now" = "$hash" ]; then
            touch -d "@$mtime" "$SRC/$rel"
        fi
    done < <(tail -n +2 "$STAMP")
}

export DEBIAN_FRONTEND=noninteractive
if packages_installed "${BUILD_PACKAGES[@]}"; then
    echo "Bau-Pakete sind vorhanden"
else
    apt-get -o DPkg::Lock::Timeout=600 update -q
    apt-get -o DPkg::Lock::Timeout=600 install -y -q "${BUILD_PACKAGES[@]}"
fi

if [ -d "$SRC/.git" ]; then
  git -C "$SRC" fetch --tags -q
else
  rm -rf "$SRC"
  git clone -q https://github.com/sm0svx/svxlink.git "$SRC"
fi
git -C "$SRC" checkout -q "$TAG"
git -C "$SRC" reset --hard -q "$TAG"
echo "Quelle: $(git -C "$SRC" describe --tags)"
# svxlink-gcc16.patch: Ohne das fehlende const bricht g++ 16 (Kali) den Bau ab.
PATCH_DIR="$(cd "$(dirname "$0")" && pwd)"
for PATCH in "$PATCH_DIR/svxlink-nofilter.patch" "$PATCH_DIR/svxlink-gcc16.patch"; do
    [ -f "$PATCH" ] || { echo "Patch fehlt: $PATCH"; exit 1; }
    patch -d "$SRC" -p1 --forward < "$PATCH"
done

# Ohne Merkliste (Bau vor Build 34) stimmen die Zeitstempel noch: git und patch
# haben nur die geänderten Dateien angefasst.
LIBDIR="/usr/lib/$(dpkg-architecture -qDEB_HOST_MULTIARCH)"
INCREMENTAL=0
if [ -f "$BUILD/CMakeCache.txt" ]; then
    INCREMENTAL=1
fi
if [ "$INCREMENTAL" -eq 1 ]; then
    echo "SvxLink wird auf dem vorhandenen Baustand weitergebaut"
fi
configure() {
  cd "$BUILD"
  cmake -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX=/usr \
        -DSYSCONF_INSTALL_DIR=/etc -DLOCAL_STATE_DIR=/var \
        -DLIB_INSTALL_DIR="$LIBDIR" -DUSE_QT=OFF -DWITH_SYSTEMD=OFF ..
}
if [ "$INCREMENTAL" -eq 1 ]; then
    configure || INCREMENTAL=0
fi
if [ "$INCREMENTAL" -eq 1 ]; then
    restore_source_mtimes || true
fi

# Pi mit 1 GB RAM: höchstens 2 Compiler gleichzeitig
JOBS=$(( $(nproc) > 2 ? 2 : $(nproc) ))
# Schon vor dem Bau merken: Nach einem Abbruch geht es dort weiter.
write_stamp
if [ "$INCREMENTAL" -eq 1 ] && ! make -j"$JOBS"; then
    echo "Weiterbauen fehlgeschlagen"
    INCREMENTAL=0
fi
if [ "$INCREMENTAL" -eq 0 ]; then
    echo "SvxLink wird vollständig gebaut"
    cd "$SRC"
    rm -rf "$BUILD"
    mkdir -p "$BUILD"
    configure
    make -j"$JOBS"
fi
# make install setzt Eigentümer svxlink für Spool-Verzeichnisse
getent group svxlink >/dev/null || groupadd --system svxlink
getent passwd svxlink >/dev/null || useradd --system --gid svxlink --no-create-home \
    --home-dir /nonexistent --shell /usr/sbin/nologin svxlink
make install
ldconfig
/usr/bin/svxlink --version 2>&1 | head -1 || true
echo "=== fertig: $(date) ==="
