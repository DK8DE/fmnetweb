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
#
# Aufruf: sudo bash build-svxlink.sh [TAG]   (Standard: 24.02)
set -euo pipefail
TAG="${1:-24.02}"
SRC=/usr/local/src/svxlink
LOG=/var/log/fmnetweb-svxlink-build.log
exec > >(tee "$LOG") 2>&1
echo "=== SvxLink $TAG bauen: $(date) ==="

export DEBIAN_FRONTEND=noninteractive
apt-get -o DPkg::Lock::Timeout=600 update -q
apt-get -o DPkg::Lock::Timeout=600 install -y -q \
  git cmake g++ make pkg-config groff \
  libsigc++-2.0-dev libgsm1-dev libpopt-dev tcl-dev \
  libgcrypt20-dev libssl-dev libspeex-dev libopus-dev \
  libasound2-dev libjsoncpp-dev libcurl4-openssl-dev libgpiod-dev

if [ -d "$SRC/.git" ]; then
  git -C "$SRC" fetch --tags -q
else
  rm -rf "$SRC"
  git clone -q https://github.com/sm0svx/svxlink.git "$SRC"
fi
git -C "$SRC" checkout -q "$TAG"
git -C "$SRC" reset --hard -q "$TAG"
echo "Quelle: $(git -C "$SRC" describe --tags)"
PATCH="$(cd "$(dirname "$0")" && pwd)/svxlink-nofilter.patch"
[ -f "$PATCH" ] || { echo "Patch fehlt: $PATCH"; exit 1; }
patch -d "$SRC" -p1 --forward < "$PATCH"

LIBDIR="/usr/lib/$(dpkg-architecture -qDEB_HOST_MULTIARCH)"
rm -rf "$SRC/src/build" && mkdir -p "$SRC/src/build" && cd "$SRC/src/build"
cmake -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX=/usr \
      -DSYSCONF_INSTALL_DIR=/etc -DLOCAL_STATE_DIR=/var \
      -DLIB_INSTALL_DIR="$LIBDIR" -DUSE_QT=OFF -DWITH_SYSTEMD=OFF ..

# Pi mit 1 GB RAM: höchstens 2 Compiler gleichzeitig
JOBS=$(( $(nproc) > 2 ? 2 : $(nproc) ))
make -j"$JOBS"
# make install setzt Eigentümer svxlink für Spool-Verzeichnisse
getent group svxlink >/dev/null || groupadd --system svxlink
getent passwd svxlink >/dev/null || useradd --system --gid svxlink --no-create-home \
    --home-dir /nonexistent --shell /usr/sbin/nologin svxlink
make install
ldconfig
/usr/bin/svxlink --version 2>&1 | head -1 || true
echo "=== fertig: $(date) ==="
