#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Frank, DF6AX (https://df6ax.de)
# FMNetWeb – Installation, Update und Deinstallation
#
#   Installieren/Aktualisieren:  curl -fsSL https://df6ax.de/fmnetweb/install.sh | sudo bash
#                         oder:  sudo bash install.sh [--port N] [--noninteractive]
#   Deinstallieren:              sudo bash install.sh --uninstall
#   Automatisches Update:        /opt/fmnetweb/update.sh ruft
#                                FMNW_LOCAL_PACKAGE=<paket> install.sh --update --noninteractive
#                                auf (Paket bereits per Prüfsumme geprüft)
#
# Ein erneuter Lauf ist ein Update: Programm und Server-Zertifikat werden
# erneuert, Konfiguration und Zertifikats-Stelle (CA) bleiben erhalten.
# Schlägt ein Update fehl, läuft die bisherige Version weiter.
#
# --noninteractive liest die Werte für eine Erstinstallation aus den
# Umgebungsvariablen FMNW_CALL (Rufzeichen) und FMNW_KEY (Reflektor-Passwort).
# Ein Web-Passwort wird nicht abgefragt; es kann später in den Einstellungen
# der Weboberfläche gesetzt werden.
# Optional setzt FMNW_WEBPW bei der Erstinstallation ein Web-Passwort.
#
# Sicherheit: Der Dienstbenutzer fmnetweb darf in /etc/fmnetweb nur eigene
# Dateien anlegen/ersetzen (Sticky-Bit). Der Installer schreibt dort als root
# nur in das root-eigene tls/ und verweigert die Arbeit bei symbolischen Links.
# Die Konfiguration schreibt er als Benutzer fmnetweb.
set -euo pipefail

# Wird von make-release.sh mit der Programmversion abgeglichen.
INSTALLER_VERSION="2.3.0"

BASE_URL="${FMNW_BASE_URL:-https://df6ax.de/fmnetweb}"
BASE_URL="${BASE_URL%/}"

APP_DIR=/opt/fmnetweb
ETC_DIR=/etc/fmnetweb
TLS_DIR=$ETC_DIR/tls
DATA_DIR=/var/lib/fmnetweb
CONFIG=$ETC_DIR/config.json
SVC=fmnetweb
SVC_USER=fmnetweb
SERVICE_FILE=/etc/systemd/system/$SVC.service
UNIT_DIR=/etc/systemd/system
# Update-Mechanismus (update.sh + systemd-Units, siehe install/update.sh)
UPDATE_UNITS=(fmnetweb-update-check.service fmnetweb-update-check.timer
              fmnetweb-update-check.path fmnetweb-update-install.service
              fmnetweb-update-install.path fmnetweb-update-rearm.service)
UPDATE_ENABLE=(fmnetweb-update-check.service fmnetweb-update-check.timer
               fmnetweb-update-check.path fmnetweb-update-install.path
               fmnetweb-network.path fmnetweb-power.path)
NETWORK_UNITS=(fmnetweb-network.service fmnetweb-network.path)
POWER_UNITS=(fmnetweb-power.service fmnetweb-power.path)
TMPFILES_CONF=/etc/tmpfiles.d/fmnetweb.conf
UPDATE_LOG=/var/log/fmnetweb-update.log
RUN_DIR=/run/fmnetweb
FALLBACK_PORT=8443
APT_PACKAGES=(python3 python3-venv libopus0 openssl avahi-daemon curl ca-certificates iproute2 util-linux binutils)
TLS_FILES=(ca.key ca.crt server.key server.crt)

MODE=install
PORT_ARG=""
NONINTERACTIVE=0
UPDATE_ONLY=0      # --update: nur eine vorhandene Installation aktualisieren
TMP=""
BUILD=0
WEB_PORT=""
SVC_WAS_ACTIVE=0   # Dienst lief vor dem Update
SVC_STOPPED=0      # Installer hat den Dienst angehalten und noch nicht wieder gestartet
APP_SWAPPED=0      # neues Programm liegt in app/, altes in app.old/
NEW_RUNNING=0      # neue Version läuft bereits (nur Nacharbeiten fehlen noch)
LAST_ERR=""
# Exit-Code, wenn die neue Version läuft, aber Nacharbeiten (Update-Units) fehlschlugen
RC_NEW_RUNNING=3

die() { LAST_ERR="$*"; echo "Fehler: $*" >&2; exit 1; }
info() { echo "==> $*"; }
warn() { echo "Warnung: $*" >&2; }

banner() {
    echo "FMNetWeb-Installer $INSTALLER_VERSION – Frank, DF6AX – https://df6ax.de"
}

license_note() {
    echo "FMNetWeb ist freie Software (GNU General Public License Version 2 oder später):"
    echo "Sie darf frei kopiert, weitergegeben und verändert werden – ohne jede Gewährleistung."
    echo "Lizenztext: $APP_DIR/app/LICENSE · Senden nur mit gültiger Amateurfunk-Zulassung."
}

usage() {
    banner
    cat <<'EOF'

  sudo bash install.sh                  installieren oder aktualisieren
  sudo bash install.sh --port N         Web-Port N statt 443 verwenden
  sudo bash install.sh --noninteractive ohne Rückfragen (Werte aus FMNW_CALL
                                        und FMNW_KEY)
  sudo bash install.sh --uninstall      FMNetWeb vollständig entfernen
  sudo bash install.sh --update         nur eine vorhandene Installation
                                        aktualisieren (mit FMNW_LOCAL_PACKAGE=
                                        Paket statt Download)
EOF
}

valid_port() {
    case "$1" in
        ''|*[!0-9]*) return 1 ;;
    esac
    [ "$1" -ge 1 ] && [ "$1" -le 65535 ]
}

# Nur für tests/test_install.sh: erzwungener Abbruch an einer benannten Stelle.
fail_point() {
    if [ "${FMNW_TEST_FAIL:-}" = "$1" ]; then die "Testabbruch an Stelle '$1'."; fi
}

# --- Abbruch während eines Updates: alte Version weiterlaufen lassen ---------

wait_active() {
    for _ in $(seq 1 30); do
        if systemctl is-active --quiet "$SVC" \
                && { [ -z "$WEB_PORT" ] || port_busy "$WEB_PORT"; }; then
            return 0
        fi
        sleep 1
    done
    return 1
}

recover() {
    echo "Update fehlgeschlagen – stelle die bisherige Version wieder her …" >&2
    if [ "$APP_SWAPPED" -eq 1 ] && [ -d "$APP_DIR/app.old" ]; then
        rm -rf "$APP_DIR/app.failed"
        mv "$APP_DIR/app" "$APP_DIR/app.failed" 2>/dev/null || true
        mv "$APP_DIR/app.old" "$APP_DIR/app" && rm -rf "$APP_DIR/app.failed"
        if [ -n "$TMP" ] && [ -f "$TMP/service.old" ]; then
            install -m 644 -o root -g root "$TMP/service.old" "$SERVICE_FILE"
            systemctl daemon-reload || true
        fi
    fi
    if systemctl restart "$SVC" >/dev/null 2>&1 && wait_active; then
        echo "Update fehlgeschlagen – alte Version läuft weiter." >&2
    else
        echo "Update fehlgeschlagen und der Dienst läuft nicht." >&2
        echo "Neu starten mit: sudo systemctl restart $SVC   (Details: journalctl -u $SVC -n 50)" >&2
    fi
}

cleanup() {
    local rc=$?
    trap - EXIT
    if [ "$rc" -ne 0 ] && [ "$MODE" = install ] && [ "$NEW_RUNNING" -eq 1 ]; then
        # Kein Rollback mehr: die neue Version läuft – das auch so melden.
        echo "Neue Version $VERSION (Build $BUILD) läuft, Nacharbeiten fehlgeschlagen: ${LAST_ERR:-siehe Meldungen oben}" >&2
        echo "Zum Nachholen den Installer erneut ausführen: sudo bash install.sh" >&2
        rc=$RC_NEW_RUNNING
    elif [ "$rc" -ne 0 ] && [ "$MODE" = install ]; then
        if [ "$SVC_STOPPED" -eq 1 ]; then
            recover
        elif [ "$SVC_WAS_ACTIVE" -eq 1 ]; then
            echo "Update fehlgeschlagen – alte Version läuft weiter." >&2
        fi
        rm -rf "$APP_DIR/app.new"
    fi
    if [ -n "$TMP" ]; then rm -rf "$TMP"; fi
    exit "$rc"
}
trap cleanup EXIT

# --- Rückfragen (auch bei "curl … | sudo bash" über /dev/tty) ---------------

have_tty() { (exec </dev/tty) 2>/dev/null; }

# Strg-D (Dateiende) oder fehlendes Terminal bei einer Rückfrage: abbrechen statt
# endlos erneut zu fragen.
input_aborted() {
    echo >/dev/tty 2>/dev/null || true
    die "Eingabe beendet (Strg-D) – Vorgang abgebrochen."
}

ask() {  # ask VAR "Frage" [Vorgabe]
    local __var=$1 __prompt=$2 __def=${3:-} __ans=""
    if [ -n "$__def" ]; then __prompt="$__prompt [$__def]"; fi
    read -r -p "$__prompt: " __ans </dev/tty || input_aborted
    printf -v "$__var" '%s' "${__ans:-$__def}"
}

ask_secret() {  # ask_secret VAR "Frage"
    local __var=$1 __ans=""
    if ! read -r -s -p "$2: " __ans </dev/tty; then input_aborted; fi
    echo >/dev/tty
    printf -v "$__var" '%s' "$__ans"
}

# --- Hilfsfunktionen --------------------------------------------------------

port_busy() { ss -ltnH "sport = :$1" 2>/dev/null | grep -q .; }

# Belegt von einem anderen Programm als dem laufenden FMNetWeb-Dienst?
port_foreign() {
    local lines pid
    lines="$(ss -ltnpH "sport = :$1" 2>/dev/null || true)"
    [ -n "$lines" ] || return 1
    pid="$(systemctl show -p MainPID --value "$SVC" 2>/dev/null || true)"
    if [ -n "$pid" ] && [ "$pid" != "0" ] && ! grep -qv "pid=$pid," <<<"$lines"; then
        return 1
    fi
    return 0
}

as_svc() { runuser -u "$SVC_USER" -- "$@"; }

cfg_get() {  # cfg_get KEY → Wert aus vorhandener config.json (leer, falls nicht vorhanden)
    [ -f "$CONFIG" ] || return 0
    as_svc python3 - "$CONFIG" "$1" <<'EOF' 2>/dev/null || true
import json, sys
try:
    with open(sys.argv[1], encoding="utf-8") as fh:
        v = json.load(fh).get(sys.argv[2], "")
except Exception:
    v = ""
print(v)
EOF
}

short_host() { hostname -s 2>/dev/null || hostname; }

ipv4_list() {
    local ip
    for ip in $(hostname -I 2>/dev/null || true); do
        if [[ $ip =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ ]]; then echo "$ip"; fi
    done
}

no_symlink() {
    if [ -L "$1" ]; then
        die "Sicherheitsabbruch: $1 ist ein symbolischer Link. Bitte prüfen und entfernen, dann erneut starten."
    fi
}

# secure_dir PFAD MODUS BESITZER GRUPPE – legt an bzw. setzt Rechte, ohne Links zu folgen
secure_dir() {
    no_symlink "$1"
    if [ -e "$1" ] && [ ! -d "$1" ]; then die "$1 ist kein Verzeichnis."; fi
    if [ ! -d "$1" ]; then mkdir -m 700 "$1"; fi
    chown -h "$3:$4" "$1"
    chmod "$2" "$1"
}

# --- Deinstallation ----------------------------------------------------------

uninstall() {
    if [ "$NONINTERACTIVE" -eq 0 ] && have_tty; then
        local ok=""
        ask ok "FMNetWeb mit Konfiguration und Zertifikaten vollständig entfernen? (j/N)"
        case "$ok" in
            j|J|ja|Ja|JA|y|Y) ;;
            *) echo "Abgebrochen."; exit 0 ;;
        esac
    fi
    info "Dienst und Update-Prüfung stoppen und entfernen"
    local u
    for u in "${UPDATE_UNITS[@]}" "${NETWORK_UNITS[@]}" "${POWER_UNITS[@]}"; do
        systemctl disable --now "$u" >/dev/null 2>&1 || true
    done
    systemctl disable --now "$SVC" >/dev/null 2>&1 || true
    rm -f "$SERVICE_FILE"
    for u in "${UPDATE_UNITS[@]}" "${NETWORK_UNITS[@]}" "${POWER_UNITS[@]}"; do
        rm -f "${UNIT_DIR:?}/$u"
        rm -rf "${UNIT_DIR:?}/$u.d"
    done
    rm -f "$TMPFILES_CONF" "$UPDATE_LOG" "$UPDATE_LOG.tmp"
    rm -rf "$RUN_DIR"
    systemctl daemon-reload || true
    systemctl reset-failed "$SVC" "${UPDATE_UNITS[@]}" "${NETWORK_UNITS[@]}" "${POWER_UNITS[@]}" >/dev/null 2>&1 || true
    info "Dateien löschen: $APP_DIR $ETC_DIR $DATA_DIR"
    rm -rf "$APP_DIR" "$ETC_DIR" "$DATA_DIR"
    if getent passwd "$SVC_USER" >/dev/null; then
        info "Benutzer $SVC_USER löschen"
        userdel "$SVC_USER" || warn "Benutzer $SVC_USER konnte nicht gelöscht werden."
    fi
    if getent group "$SVC_USER" >/dev/null; then
        groupdel "$SVC_USER" >/dev/null 2>&1 || true
    fi
    echo "FMNetWeb wurde entfernt. Installierte Systempakete bleiben erhalten."
}

# --- Installation ------------------------------------------------------------

packages_installed() {
    local pkg status
    for pkg in "$@"; do
        status="$(dpkg-query -W -f='${db:Status-Abbrev}' "$pkg" 2>/dev/null || true)"
        [[ $status == ii* ]] || return 1
    done
}

# Node.js dekodiert SSTV-Bilder, wenn kein Browser offen ist. Ohne geht alles andere.
install_node() {
    if command -v node >/dev/null 2>&1 || command -v nodejs >/dev/null 2>&1; then return 0; fi
    info "Node.js für den SSTV-Empfang ohne Browser installieren"
    apt-get -o DPkg::Lock::Timeout=600 update -q || true
    apt-get -o DPkg::Lock::Timeout=600 install -y -q --no-install-recommends nodejs \
        || warn "Node.js nicht installierbar – SSTV-Bilder kommen dann nur bei offenem Browser an."
}

# lame wandelt Gesprächsaufnahmen in MP3 (32 kbit/s). Ohne bleiben sie WAV,
# etwa achtmal so groß; alles andere geht.
install_lame() {
    if command -v lame >/dev/null 2>&1; then return 0; fi
    info "lame für Gesprächsaufnahmen als MP3 installieren"
    apt-get -o DPkg::Lock::Timeout=600 update -q || true
    apt-get -o DPkg::Lock::Timeout=600 install -y -q --no-install-recommends lame \
        || warn "lame nicht installierbar – Aufnahmen bleiben WAV-Dateien."
}

install_packages() {
    export DEBIAN_FRONTEND=noninteractive
    if packages_installed "${APT_PACKAGES[@]}"; then
        info "Systempakete sind vorhanden"
    else
        info "Systempakete installieren: ${APT_PACKAGES[*]}"
        apt-get -o DPkg::Lock::Timeout=600 update -q || die "apt-get update fehlgeschlagen. Internetverbindung prüfen."
        apt-get -o DPkg::Lock::Timeout=600 install -y -q "${APT_PACKAGES[@]}" || die "Systempakete konnten nicht installiert werden."
    fi
    python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)' \
        || die "Python 3.9 oder neuer wird benötigt (gefunden: $(python3 -V 2>&1))."
}

# Liest version.json (Build, Version, Prüfsumme, Dateiname) – nur geprüfte Werte.
# Rückgabe 2: Prüfsumme fehlt/ungültig.
parse_version_json() {
    python3 -I - "$1" <<'EOF'
import json, re, sys
try:
    with open(sys.argv[1], encoding="utf-8") as fh:
        m = json.load(fh)
except Exception:
    sys.exit(1)
if not isinstance(m, dict):
    sys.exit(1)
b, v, s, f = m.get("version"), m.get("semver"), m.get("sha256"), m.get("file")
if not isinstance(b, int) or isinstance(b, bool) or not 0 <= b < 10**9:
    sys.exit(1)
if not (isinstance(v, str) and re.fullmatch(r"[0-9A-Za-z.+~-]{1,32}", v)):
    sys.exit(1)
if not (isinstance(s, str) and re.fullmatch(r"[0-9a-fA-F]{64}", s)):
    sys.exit(2)
if not (isinstance(f, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}", f)):
    f = "fmnetweb-update.tar.gz"
print(b, v, s.lower(), f)
EOF
}

download_release() {
    if [ -n "${FMNW_LOCAL_PACKAGE:-}" ]; then
        # Aufruf aus update.sh: Paket liegt vor, Prüfsumme wurde dort geprüft.
        [ -f "$FMNW_LOCAL_PACKAGE" ] && [ ! -L "$FMNW_LOCAL_PACKAGE" ] \
            || die "Paket $FMNW_LOCAL_PACKAGE nicht gefunden."
        info "Lokales Paket verwenden: $FMNW_LOCAL_PACKAGE"
        cp "$FMNW_LOCAL_PACKAGE" "$TMP/release.tar.gz"
    else
        info "Neueste Version abfragen: $BASE_URL/version.json"
        curl -fsSL --retry 3 --max-filesize 65536 -o "$TMP/version.json" "$BASE_URL/version.json" \
            || die "version.json konnte nicht geladen werden ($BASE_URL)."
        local meta rc=0 rbuild rversion sha file got
        meta="$(parse_version_json "$TMP/version.json")" || rc=$?
        if [ "$rc" -eq 2 ]; then die "version.json enthält keine gültige Prüfsumme."; fi
        [ "$rc" -eq 0 ] || die "version.json ist ungültig."
        read -r rbuild rversion sha file <<<"$meta"
        info "Version $rversion (Build $rbuild) herunterladen"
        curl -fsSL --retry 3 -o "$TMP/release.tar.gz" "$BASE_URL/$file" \
            || die "$file konnte nicht geladen werden."
        got="$(sha256sum "$TMP/release.tar.gz" | cut -d' ' -f1)"
        if [ "$got" != "$sha" ]; then
            die "Prüfsumme stimmt nicht (erwartet $sha, erhalten $got). Abbruch."
        fi
    fi
    mkdir "$TMP/src"
    tar -xzf "$TMP/release.tar.gz" -C "$TMP/src" --no-same-owner \
        || die "Release-Paket lässt sich nicht entpacken."
    local -a top
    mapfile -t top < <(find "$TMP/src" -mindepth 1 -maxdepth 1)
    [ "${#top[@]}" -eq 1 ] && [ -d "${top[0]}" ] && [ ! -L "${top[0]}" ] \
        || die "Release-Paket hat einen unerwarteten Aufbau."
    SRC="${top[0]}"
    [ -f "$SRC/fmnetweb/__init__.py" ] && [ -f "$SRC/requirements.txt" ] \
        && [ -f "$SRC/install/update.sh" ] || die "Release-Paket ist unvollständig."
    VERSION="$(sed -n 's/^__version__ = "\(.*\)"$/\1/p' "$SRC/fmnetweb/__init__.py")"
    [[ $VERSION =~ ^[0-9A-Za-z.+~-]{1,32}$ ]] || die "Release-Paket ohne gültige Version."
    BUILD="$(head -c 16 "$SRC/BUILD" 2>/dev/null | tr -d '[:space:]' || true)"
    [[ $BUILD =~ ^[0-9]{1,9}$ ]] || BUILD=0
    BUILD=$((10#$BUILD))
}

create_user_and_dirs() {
    if ! getent passwd "$SVC_USER" >/dev/null; then
        info "Systembenutzer $SVC_USER anlegen"
        useradd --system --user-group --no-create-home --home-dir "$DATA_DIR" \
            --shell /usr/sbin/nologin "$SVC_USER"
    fi
    secure_dir "$APP_DIR" 755 root root
    # /etc/fmnetweb: root-eigen mit Sticky-Bit. fmnetweb kann seine config.json
    # atomar ersetzen (tmp + rename), aber tls/ weder umbenennen noch löschen.
    secure_dir "$ETC_DIR" 1770 root "$SVC_USER"
    if [ -d "$TLS_DIR" ] && [ ! -L "$TLS_DIR" ] && [ "$(stat -c %u "$TLS_DIR")" != "0" ]; then
        die "Sicherheitsabbruch: $TLS_DIR gehört nicht root. Bitte prüfen."
    fi
    secure_dir "$TLS_DIR" 750 root "$SVC_USER"
    local f
    for f in "${TLS_FILES[@]}"; do no_symlink "$TLS_DIR/$f"; done
    rm -f "$TLS_DIR"/*.new
    no_symlink "$CONFIG"
    if [ -e "$CONFIG" ]; then
        [ -f "$CONFIG" ] || die "$CONFIG ist keine normale Datei."
        if [ "$(stat -c %U "$CONFIG")" != "$SVC_USER" ]; then
            chown -h "$SVC_USER:$SVC_USER" "$CONFIG"
        fi
    fi
    secure_dir "$DATA_DIR" 750 "$SVC_USER" "$SVC_USER"
    # Ohne gespeicherten Skin startet eine neue Installation mit Standard.
    local skin="$DATA_DIR/skin.json"
    no_symlink "$skin"
    if [ ! -e "$skin" ]; then
        printf '%s\n' '{' '  "id": "standard"' '}' > "$TMP/skin.json"
        install -o "$SVC_USER" -g "$SVC_USER" -m 640 "$TMP/skin.json" "$skin"
    elif [ ! -f "$skin" ]; then
        die "$skin ist keine normale Datei."
    fi
}

install_venv() {
    local py="$APP_DIR/venv/bin/python"
    if [ -x "$py" ] && ! "$py" -c 'import sys' >/dev/null 2>&1; then
        info "Vorhandene Python-Umgebung ist defekt – wird neu angelegt"
        rm -rf "$APP_DIR/venv"
    fi
    if [ ! -x "$py" ]; then
        info "Python-Umgebung anlegen: $APP_DIR/venv"
        python3 -m venv "$APP_DIR/venv" || die "python3 -m venv fehlgeschlagen."
    fi
    # Altes pip (z. B. 20.3 unter Bullseye) findet aktuelle Wheels nicht – erst pip erneuern.
    info "pip aktualisieren"
    if ! "$py" -m pip install --disable-pip-version-check -q --upgrade pip; then
        "$py" -m pip --version >/dev/null 2>&1             || die "pip in $APP_DIR/venv ist nicht nutzbar und konnte nicht aktualisiert werden."
        warn "pip konnte nicht aktualisiert werden (offline?) – verwende vorhandenes pip $("$py" -m pip --version 2>/dev/null | cut -d' ' -f2)."
    fi
    info "Python-Pakete installieren"
    if ! "$py" -m pip install --disable-pip-version-check -q -r "$SRC/requirements.txt"; then
        warn "Installation fehlgeschlagen – neuer Versuch ohne C-Erweiterungen"
        AIOHTTP_NO_EXTENSIONS=1 MULTIDICT_NO_EXTENSIONS=1 YARL_NO_EXTENSIONS=1 \
        FROZENLIST_NO_EXTENSIONS=1 PROPCACHE_NO_EXTENSIONS=1 \
            "$py" -m pip install --disable-pip-version-check -q -r "$SRC/requirements.txt" \
            || die "Python-Pakete konnten nicht installiert werden."
    fi
}

stage_app() {
    info "Programm vorbereiten"
    rm -rf "$APP_DIR/app.new" "$APP_DIR/app.old"
    cp -R "$SRC" "$APP_DIR/app.new"
    chown -R root:root "$APP_DIR/app.new"
    find "$APP_DIR/app.new" -type d -exec chmod 755 {} +
    find "$APP_DIR/app.new" -type f -exec chmod 644 {} +
    chmod 755 "$APP_DIR/app.new/install/install.sh"
    "$APP_DIR/venv/bin/python" -m compileall -q "$APP_DIR/app.new/fmnetweb" >/dev/null || true
}

# SvxLink hält die Verbindung zum FM-Funknetz (FMNetWeb ist nur die Oberfläche).
# Die Distributionen liefern zu alte Versionen ohne Talkgroups/NodeInfo, darum
# wird SvxLink in der Version SVXLINK_TAG aus dem Quellcode gebaut.
# Die festen Sprachfilter bei 300 Hz und um 5 kHz entfallen dabei.
# Ein Update baut SvxLink neu und ersetzt die installierte Datei, solange
# diese Filter noch in der Programmdatei stehen.
SVXLINK_TAG=24.02
SVXLINK_BIN=/usr/bin/svxlink
SVXLINK_FILTER_STRINGS='300-5000|300-3500|HpCh12/-0.05/300|LpCh9/-0.05/5000|LpCh9/-0.05/5500'
SVXLINK_BUILD_TIME='auf einem Raspberry Pi 3, 4 oder 5 ca. 20–40 Minuten, auf einem kleinen Pi auch mehrere Stunden'

svxlink_has_radio_filters() {
    local bin=$1 dump
    [ -x "$bin" ] || return 0
    dump="$(strings "$bin" 2>/dev/null)" || return 0
    # Here-String, kein Pipe: install.sh läuft mit pipefail, und grep -q
    # beendet sich beim ersten Treffer.
    grep -Eq "$SVXLINK_FILTER_STRINGS" <<< "$dump"
}

svxlink_is_current() {
    local bin=$1 dump
    [ -x "$bin" ] || return 1
    dump="$(strings "$bin" 2>/dev/null)" || return 1
    grep -Fq "@$SVXLINK_TAG " <<< "$dump" || return 1
    ! svxlink_has_radio_filters "$bin"
}

# Ein Update per Knopf läuft in fmnetweb-update-install.service, bis Build 33 mit
# 90 min Zeitlimit. Ein Neubau kann länger dauern. systemd übernimmt das neue
# Limit nach daemon-reload auch für den schon laufenden Dienst.
extend_update_timeout() {
    local unit=fmnetweb-update-install.service
    [ -f "$UNIT_DIR/$unit" ] || return 0
    install_file "$APP_DIR/app.new/install/$unit" "$UNIT_DIR/$unit" 644
    systemctl daemon-reload
}

install_svxlink() {
    if svxlink_is_current "$SVXLINK_BIN"; then
        info "SvxLink $SVXLINK_TAG ohne die alten Sprachfilter ist vorhanden"
        return 0
    fi
    if [ -x "$SVXLINK_BIN" ] && svxlink_has_radio_filters "$SVXLINK_BIN"; then
        info "SvxLink $SVXLINK_TAG wird neu gebaut und ersetzt, die festen Sprachfilter entfallen ($SVXLINK_BUILD_TIME)"
    else
        info "SvxLink $SVXLINK_TAG aus dem Quellcode bauen ($SVXLINK_BUILD_TIME)"
    fi
    extend_update_timeout
    bash "$APP_DIR/app.new/install/build-svxlink.sh" "$SVXLINK_TAG" \
        || die "SvxLink konnte nicht gebaut werden (Protokoll: /var/log/fmnetweb-svxlink-build.log)."
    hash -r 2>/dev/null || true
    svxlink_is_current "$SVXLINK_BIN" \
        || die "SvxLink wurde gebaut, ist aber nicht die Fassung ohne die alten Sprachfilter (Protokoll: /var/log/fmnetweb-svxlink-build.log)."
}

make_certs() {
    local host ips san ip serial
    host="$(short_host)"
    mapfile -t ips < <(ipv4_list)

    if [ ! -s "$TLS_DIR/ca.key" ] || [ ! -s "$TLS_DIR/ca.crt" ]; then
        info "Zertifikats-Stelle (CA) erzeugen: FMNetWeb CA $host"
        cat >"$TMP/ca.cnf" <<EOF
[req]
distinguished_name = dn
prompt = no
x509_extensions = v3_ca
[dn]
CN = FMNetWeb CA $host
[v3_ca]
basicConstraints = critical,CA:TRUE
keyUsage = critical,keyCertSign,cRLSign
subjectKeyIdentifier = hash
authorityKeyIdentifier = keyid:always
EOF
        (umask 077; openssl req -x509 -new -newkey rsa:2048 -nodes -sha256 -days 3650 \
            -config "$TMP/ca.cnf" -keyout "$TLS_DIR/ca.key.new" -out "$TLS_DIR/ca.crt.new" \
            2>/dev/null) || die "CA konnte nicht erzeugt werden."
        mv -T "$TLS_DIR/ca.key.new" "$TLS_DIR/ca.key"
        mv -T "$TLS_DIR/ca.crt.new" "$TLS_DIR/ca.crt"
    fi

    san="DNS:$host,DNS:$host.local,DNS:localhost,IP:127.0.0.1"
    for ip in "${ips[@]}"; do
        if [ "$ip" != "127.0.0.1" ]; then san="$san,IP:$ip"; fi
    done
    info "Server-Zertifikat erzeugen ($san)"
    cat >"$TMP/srv.cnf" <<EOF
[req]
distinguished_name = dn
prompt = no
[dn]
CN = $host.local
[v3_srv]
basicConstraints = critical,CA:FALSE
keyUsage = critical,digitalSignature,keyEncipherment
extendedKeyUsage = serverAuth
subjectKeyIdentifier = hash
authorityKeyIdentifier = keyid,issuer
subjectAltName = $san
EOF
    serial="0x1$(openssl rand -hex 15)"
    (umask 077
     openssl req -new -newkey rsa:2048 -nodes -sha256 -config "$TMP/srv.cnf" \
         -keyout "$TLS_DIR/server.key.new" -out "$TMP/server.csr" 2>/dev/null \
     && openssl x509 -req -in "$TMP/server.csr" -CA "$TLS_DIR/ca.crt" \
         -CAkey "$TLS_DIR/ca.key" -set_serial "$serial" -days 825 -sha256 \
         -extfile "$TMP/srv.cnf" -extensions v3_srv \
         -out "$TLS_DIR/server.crt.new" 2>/dev/null) \
        || die "Server-Zertifikat konnte nicht erzeugt werden."
    chown -h root:"$SVC_USER" "$TLS_DIR/server.key.new"
    chmod 640 "$TLS_DIR/server.key.new"
    chown -h root:root "$TLS_DIR/server.crt.new"
    chmod 644 "$TLS_DIR/server.crt.new"
    mv -T "$TLS_DIR/server.key.new" "$TLS_DIR/server.key"
    mv -T "$TLS_DIR/server.crt.new" "$TLS_DIR/server.crt"

    local f
    for f in "${TLS_FILES[@]}"; do no_symlink "$TLS_DIR/$f"; done
    chown -h root:root "$TLS_DIR/ca.key" "$TLS_DIR/ca.crt"
    chmod 600 "$TLS_DIR/ca.key"
    chmod 644 "$TLS_DIR/ca.crt"
}

choose_ports() {
    local want cur_ca ans
    want="${PORT_ARG:-$(cfg_get web_port)}"
    valid_port "$want" || want=443

    WEB_PORT=$want
    if port_foreign "$WEB_PORT"; then
        if [ "$NONINTERACTIVE" -eq 1 ] || ! have_tty; then
            if [ "$WEB_PORT" = "$FALLBACK_PORT" ] || port_foreign "$FALLBACK_PORT"; then
                die "Port $WEB_PORT ist belegt, Port $FALLBACK_PORT ebenfalls. Bitte mit --port N einen freien Port wählen."
            fi
            warn "Port $WEB_PORT ist belegt – verwende Port $FALLBACK_PORT."
            WEB_PORT=$FALLBACK_PORT
        else
            echo "Port $WEB_PORT ist bereits von einem anderen Programm belegt."
            while true; do
                ask ans "Welchen Port soll FMNetWeb verwenden?" "$FALLBACK_PORT"
                if ! valid_port "$ans"; then
                    echo "Bitte eine Zahl zwischen 1 und 65535 eingeben."
                elif port_foreign "$ans"; then
                    echo "Port $ans ist ebenfalls belegt."
                else
                    WEB_PORT=$ans
                    break
                fi
            done
        fi
    fi

    cur_ca="$(cfg_get ca_port)"
    valid_port "$cur_ca" || cur_ca=80
    CA_PORT=$cur_ca
    if [ "$CA_PORT" = "$WEB_PORT" ] || port_foreign "$CA_PORT"; then
        CA_PORT=$((WEB_PORT + 1))
        if [ "$CA_PORT" -gt 65535 ]; then CA_PORT=$((WEB_PORT - 1)); fi
        if [ "$cur_ca" != "$WEB_PORT" ]; then
            warn "Port $cur_ca ist belegt – Zertifikats-Download über Port $CA_PORT."
        fi
        if port_foreign "$CA_PORT"; then
            warn "Port $CA_PORT ist ebenfalls belegt – der Zertifikats-Download ist evtl. nicht erreichbar."
        fi
    fi
    info "Web-Port $WEB_PORT, Zertifikats-Port $CA_PORT"
}

# Schreibt die Konfiguration als Benutzer fmnetweb mit dem neuen Programmstand.
run_setup_cli() {
    (cd "$APP_DIR/app.new" && as_svc "$APP_DIR/venv/bin/python" -m fmnetweb.setup_cli "$@")
}

write_config() {
    local -a args=(--config "$CONFIG" --web-port "$WEB_PORT" --ca-port "$CA_PORT")
    if [ -f "$CONFIG" ]; then
        info "Vorhandene Konfiguration bleibt erhalten (nur Ports werden aktualisiert)"
        (unset FMNW_KEY FMNW_WEBPW; run_setup_cli "${args[@]}") \
            || die "Konfiguration konnte nicht aktualisiert werden."
    else
        local call="${FMNW_CALL:-}" key="${FMNW_KEY:-}"
        if [ "$NONINTERACTIVE" -eq 1 ] || ! have_tty; then
            [ -n "$call" ] && [ -n "$key" ] \
                || die "Ohne Rückfragen werden FMNW_CALL und FMNW_KEY benötigt."
        else
            echo
            echo "Erste Einrichtung von FMNetWeb"
            while true; do
                # ask() hängt ": " an
                ask call "Rufzeichen mit Zusatz, genau wie beim FM-Funknetz registriert – Groß-/Kleinschreibung beachten (z. B. DL1ABC-App)" "$call"
                # Schreibweise exakt übernehmen (z. B. DL1ABC-iOS), nur Leerraum entfernen
                call="$(printf '%s' "$call" | tr -d '[:space:]')"
                if [[ $call =~ ^[A-Za-z0-9]{3,8}(-[A-Za-z0-9]{1,5})?$ ]]; then break; fi
                echo "Ungültiges Rufzeichen (z. B. DL1ABC oder DL1ABC-App)."
                call=""
            done
            while [ -z "$key" ]; do
                ask_secret key "Reflektor-Passwort (Auth-Key) für das FM-Funknetz"
            done
        fi
        args+=(--callsign "$call")
        if [ -n "${FMNW_SERVERS:-}" ]; then args+=(--servers "$FMNW_SERVERS"); fi
        info "Konfiguration schreiben: $CONFIG"
        FMNW_KEY="$key" run_setup_cli "${args[@]}" \
            || die "Konfiguration konnte nicht geschrieben werden."
    fi
}

stop_and_swap() {
    if systemctl is-active --quiet "$SVC" 2>/dev/null; then
        info "Laufenden Dienst für das Update anhalten"
        SVC_STOPPED=1
        systemctl stop "$SVC"
    fi
    if [ -f "$SERVICE_FILE" ]; then cp "$SERVICE_FILE" "$TMP/service.old"; fi
    info "Programm nach $APP_DIR/app installieren"
    if [ -d "$APP_DIR/app" ]; then mv -T "$APP_DIR/app" "$APP_DIR/app.old"; fi
    mv -T "$APP_DIR/app.new" "$APP_DIR/app"
    APP_SWAPPED=1
}

install_service() {
    info "Dienst einrichten und starten"
    install -m 644 -o root -g root "$APP_DIR/app/install/fmnetweb.service" "$SERVICE_FILE"
    systemctl daemon-reload
    systemctl enable "$SVC" >/dev/null 2>&1 || systemctl enable "$SVC"
    systemctl restart "$SVC" || die "Dienst konnte nicht gestartet werden."
    systemctl enable --now avahi-daemon >/dev/null 2>&1 || true
    wait_active || die "Der Dienst startet nicht. Details: journalctl -u $SVC -n 50"
    SVC_STOPPED=0
    NEW_RUNNING=1
    rm -rf "$APP_DIR/app.old"
}

# Atomar ersetzen: ein laufendes update.sh liest seine alte Datei weiter.
install_file() {  # install_file QUELLE ZIEL MODUS
    no_symlink "$2"
    install -m "$3" -o root -g root "$1" "$2.new"
    mv -f -T "$2.new" "$2"
}

write_small() {  # write_small ZIEL TEXT
    no_symlink "$1"
    printf '%s\n' "$2" >"$1.new"
    chmod 644 "$1.new"
    mv -f -T "$1.new" "$1"
}

install_update_tools() {
    info "Update-Prüfung einrichten (beim Start und täglich; Installation per Knopf)"
    write_small "$APP_DIR/VERSION" "$VERSION"
    write_small "$APP_DIR/BUILD" "$BUILD"
    fail_point nach_start
    install_file "$APP_DIR/app/install/update.sh" "$APP_DIR/update.sh" 755
    local u
    for u in "${UPDATE_UNITS[@]}" "${NETWORK_UNITS[@]}" "${POWER_UNITS[@]}"; do
        install_file "$APP_DIR/app/install/$u" "$UNIT_DIR/$u" 644
    done
    chmod 755 "$APP_DIR/app/install/fmnetweb-network.py"
    chmod 755 "$APP_DIR/app/install/fmnetweb-power.py"
    install_file "$APP_DIR/app/install/fmnetweb-tmpfiles.conf" "$TMPFILES_CONF" 644
    systemd-tmpfiles --create "$TMPFILES_CONF" >/dev/null 2>&1 || install -d -m 755 "$RUN_DIR"
    systemctl daemon-reload
    systemctl enable "${UPDATE_ENABLE[@]}" >/dev/null 2>&1 \
        || warn "Update-Prüfung konnte nicht aktiviert werden."
    systemctl restart fmnetweb-update-check.timer fmnetweb-update-check.path \
        fmnetweb-update-install.path fmnetweb-network.path fmnetweb-power.path \
        || warn "Update-Units konnten nicht gestartet werden."
    if [ -z "${FMNW_LOCAL_PACKAGE:-}" ]; then
        # Erste Prüfung gleich im Hintergrund (beim Update per Knopf nicht nötig)
        systemctl start --no-block fmnetweb-update-check.service >/dev/null 2>&1 || true
    fi
}

finish() {
    local host ip web_suffix="" ips
    host="$(short_host)"
    mapfile -t ips < <(ipv4_list)
    ip="${ips[0]:-}"
    [ -n "$ip" ] || ip="<IP>"
    if [ "$WEB_PORT" != "443" ]; then web_suffix=":$WEB_PORT"; fi
    echo
    license_note
    echo
    if [ "$UPDATE" -eq 1 ]; then
        echo "Update auf Version $VERSION (Build $BUILD) abgeschlossen. Die Konfiguration wurde beibehalten."
    else
        echo "Installation von Version $VERSION (Build $BUILD) abgeschlossen."
    fi
    echo "Fertig! Öffnen: https://$host.local$web_suffix (oder https://$ip$web_suffix). iPhone: zuerst http://$ip:$CA_PORT/ca.mobileconfig installieren."
}

do_install() {
    UPDATE=0
    if [ -f "$SERVICE_FILE" ] || [ -d "$APP_DIR/app" ]; then UPDATE=1; fi
    if [ "$UPDATE_ONLY" -eq 1 ] && [ "$UPDATE" -eq 0 ]; then
        die "--update ist nur für eine vorhandene Installation gedacht."
    fi
    if systemctl is-active --quiet "$SVC" 2>/dev/null; then SVC_WAS_ACTIVE=1; fi
    TMP="$(mktemp -d)"
    install_packages
    install_node
    install_lame
    download_release
    # Alles Folgende bis stop_and_swap läuft, während die alte Version weiterläuft.
    create_user_and_dirs
    install_venv
    stage_app
    install_svxlink
    make_certs
    choose_ports
    write_config
    fail_point vor_stopp
    stop_and_swap
    fail_point nach_stopp
    install_service
    install_update_tools
    finish
}

# --- Hauptprogramm -----------------------------------------------------------

while [ $# -gt 0 ]; do
    case "$1" in
        --uninstall) MODE=uninstall ;;
        --noninteractive) NONINTERACTIVE=1 ;;
        --update) UPDATE_ONLY=1 ;;
        --port)
            [ $# -ge 2 ] || die "--port benötigt eine Zahl."
            PORT_ARG=$2
            shift ;;
        --port=*) PORT_ARG=${1#--port=} ;;
        -h|--help) usage; exit 0 ;;
        *) usage >&2; die "Unbekannte Option: $1" ;;
    esac
    shift
done

banner
if [ -n "$PORT_ARG" ] && ! valid_port "$PORT_ARG"; then
    die "Ungültiger Port: $PORT_ARG"
fi
if [ "$(id -u)" -ne 0 ]; then
    echo "Bitte mit sudo starten (z. B. sudo bash install.sh)." >&2
    exit 1
fi
if ! command -v apt-get >/dev/null 2>&1 || [ ! -f /etc/debian_version ]; then
    die "Dieses Installationsprogramm unterstützt nur Debian, Raspberry Pi OS und Ubuntu (apt-get fehlt)."
fi
command -v systemctl >/dev/null 2>&1 || die "systemd wird benötigt (systemctl fehlt)."

if [ "$MODE" = uninstall ]; then
    uninstall
else
    do_install
fi
