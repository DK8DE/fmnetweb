#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Frank, DF6AX (https://df6ax.de)
# FMNetWeb – Update-Prüfung und -Installation (läuft als root über systemd)
#
#   update.sh check     nur prüfen (beim Start, täglich, Knopf „Nach Update suchen")
#   update.sh install   prüfen und, falls neuer, installieren (Knopf „Update installieren")
#
# Server: version.json {"version": <Build>, "semver": "1.0.1", "sha256": "…",
#                       "file": "fmnetweb-update.tar.gz"}
# Status für die Weboberfläche: /run/fmnetweb/update-status.json (lesbar für alle)
#
# Sicherheit: Das Skript liest keine Parameter aus Dateien des Dienstbenutzers.
# Ausgelöst wird es über die festen systemd-Units; die Adresse ist fest
# (änderbar nur von root über FMNW_UPDATE_URL, z. B. per systemd-Drop-in).
set -u

MODE=${1:-}
case "$MODE" in
    check|install) ;;
    *) echo "Aufruf: update.sh check|install" >&2; exit 2 ;;
esac

URL="${FMNW_UPDATE_URL:-https://df6ax.de/fmnetweb}"
URL="${URL%/}"
APP_DIR=/opt/fmnetweb
CONFIG=/etc/fmnetweb/config.json
ST_DIR=/run/fmnetweb
ST="$ST_DIR/update-status.json"
LOG=/var/log/fmnetweb-update.log
LOG_MAX=102400
PKG_MAX=$((200 * 1024 * 1024))
T=""

umask 022
mkdir -p "$ST_DIR" && chmod 755 "$ST_DIR"

ver_ok() { [[ $1 =~ ^[0-9A-Za-z.+~-]{1,32}$ ]]; }
build_ok() { [[ $1 =~ ^[0-9]{1,9}$ ]]; }

read_local() {
    LOCAL_VER="$(head -c 64 "$APP_DIR/VERSION" 2>/dev/null | tr -d '[:space:]')"
    ver_ok "$LOCAL_VER" || LOCAL_VER="?"
    LOCAL_BUILD="$(head -c 16 "$APP_DIR/BUILD" 2>/dev/null | tr -d '[:space:]')"
    build_ok "$LOCAL_BUILD" || LOCAL_BUILD=0
    LOCAL_BUILD=$((10#$LOCAL_BUILD))
}
read_local
REMOTE_VER=""
REMOTE_BUILD=""

# Anonyme Geräte-ID: Hash aus CPU-Seriennummer, sonst MAC, sonst machine-id
# (Hardware zuerst, weil geklonte SD-Karten dieselbe machine-id haben).
device_id() {
    local src
    src="$(awk -F': *' '/^Serial/ {print $2}' /proc/cpuinfo 2>/dev/null | grep -v '^0*$' | head -n1)"
    [ -n "$src" ] || src="$(cat /sys/class/net/e*/address /sys/class/net/w*/address 2>/dev/null \
        | grep -v '^00:00:00:00:00:00$' | sort | head -n1)"
    [ -n "$src" ] || src="$(cat /etc/machine-id 2>/dev/null)"
    [ -n "$src" ] || { echo unknown; return; }
    printf '%s' "fmnetweb:$src" | sha256sum | cut -c1-12
}

# Rufzeichen exakt wie gespeichert (Groß-/Kleinschreibung bleibt), nur wenn
# update_send_callsign nicht abgeschaltet ist. Liest als root, folgt keinem Link.
callsign() {
    python3 -I - "$CONFIG" <<'EOF' 2>/dev/null
import json, os, re, stat, sys
try:
    fd = os.open(sys.argv[1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as fh:
        if not stat.S_ISREG(os.fstat(fh.fileno()).st_mode):
            sys.exit(0)
        data = fh.read(65537)
    if len(data) > 65536:
        sys.exit(0)
    c = json.loads(data.decode("utf-8"))
    if not isinstance(c, dict) or c.get("update_send_callsign", True) is False:
        sys.exit(0)
    cs = c.get("callsign", "")
    if isinstance(cs, str) and re.fullmatch(r"[A-Za-z0-9]{3,8}(-[A-Za-z0-9]{1,5})?", cs):
        print(cs)
except Exception:
    pass
EOF
}

CALL="$(callsign)"
[[ $CALL =~ ^[A-Za-z0-9]{3,8}(-[A-Za-z0-9]{1,5})?$ ]] || CALL=none
UA="FMNetWeb/$LOCAL_VER (build $LOCAL_BUILD; id=$(device_id); call=$CALL)"

log() { echo "$(date '+%F %T') $*" >>"$LOG"; }

json_str() {  # nur geprüfte Werte; Anführungszeichen und Backslash vorsichtshalber maskieren
    local s=${1//\\/\\\\}
    s=${s//\"/\\\"}
    printf '"%s"' "$s"
}
json_num() { if build_ok "${1:-}"; then printf '%d' "$((10#$1))"; else printf 'null'; fi; }

status() {  # status STATE "Meldung"
    local tmp
    tmp="$(mktemp "$ST_DIR/.update-status.XXXXXX")" || return 0
    printf '{"state": %s, "msg": %s, "local": %s, "local_build": %s, "remote": %s, "remote_build": %s, "time": %s}\n' \
        "$(json_str "$1")" "$(json_str "$2")" "$(json_str "$LOCAL_VER")" "$(json_num "$LOCAL_BUILD")" \
        "$(json_str "$REMOTE_VER")" "$(json_num "$REMOTE_BUILD")" "$(json_str "$(date -Iseconds)")" >"$tmp"
    chmod 644 "$tmp"
    mv -f "$tmp" "$ST"
    log "[$1] $2"
}

# Temp-Verzeichnis immer aufräumen
trap '[ -z "$T" ] || rm -rf "$T"' EXIT

# Log klein halten
if [ -f "$LOG" ] && [ "$(stat -c %s "$LOG")" -gt "$LOG_MAX" ]; then
    tail -c $((LOG_MAX / 2)) "$LOG" >"$LOG.tmp" && mv -f "$LOG.tmp" "$LOG"
fi

# Nie zwei Läufe gleichzeitig (Prüfung während einer Installation wartet).
exec 9>"$ST_DIR/update.lock"
if ! flock -w 1800 9; then
    log "[error] Ein anderer Update-Lauf blockiert"
    exit 0
fi
read_local

# --- Drosselung --------------------------------------------------------------
# Anforderungen kann der Dienstbenutzer beliebig oft stellen. Deshalb höchstens
# ein Netzlauf je Modus alle MIN_INTERVAL Sekunden (Zeitstempel root-eigen in
# /run/fmnetweb) und nach einem fehlgeschlagenen Installationsversuch 5 min
# Pause. Übergangene Läufe ändern den Status nicht.
MIN_INTERVAL=${FMNW_UPDATE_MIN_INTERVAL:-30}
[[ $MIN_INTERVAL =~ ^[0-9]{1,4}$ ]] || MIN_INTERVAL=30
INSTALL_RETRY_S=300
RUN_STAMP="$ST_DIR/last-$MODE"
FAIL_STAMP="$ST_DIR/last-install-failed"
age_of() {  # Sekunden seit der letzten Änderung, sehr groß wenn nicht vorhanden
    local m
    m="$(stat -c %Y "$1" 2>/dev/null)" || { echo 999999; return; }
    echo $(($(date +%s) - m))
}
if [ "$(age_of "$RUN_STAMP")" -lt "$MIN_INTERVAL" ]; then
    log "[skip] $MODE: letzter Lauf liegt unter $MIN_INTERVAL s zurück"
    exit 0
fi
if [ "$MODE" = install ] && [ "$(age_of "$FAIL_STAMP")" -lt "$INSTALL_RETRY_S" ]; then
    log "[skip] install: letzter Installationsversuch fehlgeschlagen, neuer Versuch frühestens nach $INSTALL_RETRY_S s"
    exit 0
fi
: >"$RUN_STAMP"

# Versuche: beim Systemstart 6 × alle 10 s (Netz evtl. noch nicht da), sonst 2.
TRIES=${FMNW_UPDATE_TRIES:-}
if ! [[ $TRIES =~ ^[1-9]$ ]]; then
    TRIES=2
    if [ "$MODE" = check ] && [ "$(cut -d. -f1 /proc/uptime)" -lt 300 ]; then TRIES=6; fi
fi

status checking "Prüfe auf Updates (installiert: $LOCAL_VER, Build $LOCAL_BUILD)"
J=""
for i in $(seq 1 "$TRIES"); do
    if J="$(curl -fsS --proto '=https,http' --max-filesize 65536 --max-time 20 \
            -A "$UA" "$URL/version.json" 2>>"$LOG")"; then
        break
    fi
    J=""
    if [ "$i" -lt "$TRIES" ]; then sleep 10; fi
done
[ -n "$J" ] || { status error "Update-Server nicht erreichbar"; exit 0; }

META="$(printf '%s' "$J" | python3 -I -c '
import json, re, sys
try:
    m = json.load(sys.stdin)
except Exception:
    sys.exit(1)
if not isinstance(m, dict):
    sys.exit(1)
b, v, s, f = m.get("version"), m.get("semver", ""), m.get("sha256", ""), m.get("file", "")
if not isinstance(b, int) or isinstance(b, bool) or not 0 <= b < 10**9:
    sys.exit(1)
v = v if isinstance(v, str) and re.fullmatch(r"[0-9A-Za-z.+~-]{1,32}", v) else ""
s = s.lower() if isinstance(s, str) and re.fullmatch(r"[0-9a-fA-F]{64}", s) else ""
f = f if isinstance(f, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}", f) else ""
print(b, v or "-", s or "-", f or "-")
' 2>/dev/null)" || META=""
read -r REMOTE_BUILD REMOTE_VER SHA FILE <<<"$META"
if ! build_ok "${REMOTE_BUILD:-}"; then
    REMOTE_BUILD=""; REMOTE_VER=""
    status error "version.json ist unlesbar"
    exit 0
fi
REMOTE_BUILD=$((10#$REMOTE_BUILD))
[ "$REMOTE_VER" != "-" ] || REMOTE_VER="Build $REMOTE_BUILD"
[ "${FILE:-}" != "-" ] || FILE=fmnetweb-update.tar.gz

if [ "$REMOTE_BUILD" -le "$LOCAL_BUILD" ]; then
    status current "Version $LOCAL_VER (Build $LOCAL_BUILD) ist aktuell"
    exit 0
fi
# Änderungen für die Weboberfläche („Das ist neu“). Reine Anzeige: fehlt die Datei
# oder ist sie unlesbar, geht das Update trotzdem. Inhalte prüft der Dienst.
fetch_changes() {
    local tmp
    rm -f "$ST_DIR/update-changes.json"
    tmp="$(mktemp "$ST_DIR/.update-changes.XXXXXX")" || return 0
    if curl -fsS --proto '=https,http' --max-filesize 65536 --max-time 20 \
            -A "$UA" "$URL/changes.json" 2>>"$LOG" | python3 -I -c '
import json, sys
data = sys.stdin.buffer.read(65537)
if len(data) > 65536:
    sys.exit(1)
m = json.loads(data.decode("utf-8"))
if not isinstance(m, list):
    sys.exit(1)
json.dump(m, sys.stdout)
' >"$tmp" 2>/dev/null; then
        chmod 644 "$tmp"
        mv -f "$tmp" "$ST_DIR/update-changes.json"
    else
        rm -f "$tmp"
        log "Änderungsliste nicht verfügbar"
    fi
}
if [ "$MODE" = check ]; then
    fetch_changes
    status available "Update verfügbar: $REMOTE_VER (Build $REMOTE_BUILD)"
    exit 0
fi

# --- Installation -------------------------------------------------------------
if [ "${SHA:-"-"}" = "-" ]; then
    status error "version.json enthält keine Prüfsumme – Update verworfen"
    exit 0
fi
status updating "Installiere $REMOTE_VER (Build $REMOTE_BUILD)"
# gilt als fehlgeschlagen, bis die Installation durchgelaufen ist
: >"$FAIL_STAMP"
T="$(mktemp -d /tmp/fmnetweb-update.XXXXXX)" || { status error "Kein Platz für das Update"; exit 0; }
chmod 700 "$T"
if ! curl -fsS --proto '=https,http' --max-filesize "$PKG_MAX" --max-time 600 \
        -A "$UA" -o "$T/p.tar.gz" "$URL/$FILE" 2>>"$LOG"; then
    status error "Download fehlgeschlagen"
    exit 0
fi
if ! printf '%s  %s\n' "$SHA" "$T/p.tar.gz" | sha256sum -c --quiet - >/dev/null 2>&1; then
    status error "Prüfsumme stimmt nicht – Update verworfen"
    exit 0
fi
mkdir "$T/x"
if ! tar -xzf "$T/p.tar.gz" -C "$T/x" --no-same-owner --no-same-permissions 2>>"$LOG"; then
    status error "Entpacken fehlgeschlagen"
    exit 0
fi
mapfile -t TOP < <(find "$T/x" -mindepth 1 -maxdepth 1)
if [ "${#TOP[@]}" -ne 1 ] || [ ! -d "${TOP[0]}" ] || [ -L "${TOP[0]}" ] \
        || [ ! -f "${TOP[0]}/install/install.sh" ]; then
    status error "Update-Paket ist unvollständig"
    exit 0
fi
log "Starte Installation aus ${TOP[0]##*/}"
RC=0
FMNW_LOCAL_PACKAGE="$T/p.tar.gz" bash "${TOP[0]}/install/install.sh" --update --noninteractive \
    >>"$LOG" 2>&1 || RC=$?
read_local
if [ "$RC" -eq 0 ] || [ "$RC" -eq 3 ]; then rm -f "$FAIL_STAMP"; fi
if [ "$RC" -eq 0 ]; then
    status updated "Version $LOCAL_VER (Build $LOCAL_BUILD) installiert"
elif [ "$RC" -eq 3 ]; then
    # install.sh: neue Version läuft, nur Nacharbeiten (Update-Units) fehlgeschlagen
    status updated "Version $LOCAL_VER (Build $LOCAL_BUILD) läuft, Nacharbeiten fehlgeschlagen (Details: $LOG)"
else
    status error "Installation fehlgeschlagen – bisherige Version läuft weiter (Details: $LOG)"
fi
exit 0
