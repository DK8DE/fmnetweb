#!/usr/bin/env bash
# FMNetWeb – Installation, Update und Deinstallation
#
#   Installieren/Aktualisieren:  curl -fsSL https://df6ax.de/fmnetweb/install.sh | sudo bash
#                         oder:  sudo bash install.sh [--port N] [--noninteractive]
#   Deinstallieren:              sudo bash install.sh --uninstall
#
# Ein erneuter Lauf ist ein Update: Programm und Server-Zertifikat werden
# erneuert, Konfiguration und Zertifikats-Stelle (CA) bleiben erhalten.
#
# --noninteractive liest die Werte für eine Erstinstallation aus den
# Umgebungsvariablen FMNW_CALL (Rufzeichen) und FMNW_KEY (Reflektor-Passwort).
# Ein Web-Passwort wird nicht abgefragt; es kann später in den Einstellungen
# der Weboberfläche gesetzt werden.
# Optional setzt FMNW_WEBPW bei der Erstinstallation ein Web-Passwort.
set -euo pipefail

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
FALLBACK_PORT=8443
APT_PACKAGES=(python3 python3-venv libopus0 openssl avahi-daemon curl ca-certificates iproute2)

MODE=install
PORT_ARG=""
NONINTERACTIVE=0
TMP=""

die() { echo "Fehler: $*" >&2; exit 1; }
info() { echo "==> $*"; }
warn() { echo "Warnung: $*" >&2; }

cleanup() { if [ -n "$TMP" ]; then rm -rf "$TMP"; fi; }
trap cleanup EXIT

usage() {
    cat <<'EOF'
FMNetWeb-Installer

  sudo bash install.sh                  installieren oder aktualisieren
  sudo bash install.sh --port N         Web-Port N statt 443 verwenden
  sudo bash install.sh --noninteractive ohne Rückfragen (Werte aus FMNW_CALL
                                        und FMNW_KEY)
  sudo bash install.sh --uninstall      FMNetWeb vollständig entfernen
EOF
}

valid_port() {
    case "$1" in
        ''|*[!0-9]*) return 1 ;;
    esac
    [ "$1" -ge 1 ] && [ "$1" -le 65535 ]
}

# --- Rückfragen (auch bei "curl … | sudo bash" über /dev/tty) ---------------

have_tty() { (exec </dev/tty) 2>/dev/null; }

ask() {  # ask VAR "Frage" [Vorgabe]
    local __var=$1 __prompt=$2 __def=${3:-} __ans=""
    if [ -n "$__def" ]; then __prompt="$__prompt [$__def]"; fi
    read -r -p "$__prompt: " __ans </dev/tty || true
    printf -v "$__var" '%s' "${__ans:-$__def}"
}

ask_secret() {  # ask_secret VAR "Frage"
    local __var=$1 __ans=""
    read -r -s -p "$2: " __ans </dev/tty || true
    echo >/dev/tty
    printf -v "$__var" '%s' "$__ans"
}

# --- Hilfsfunktionen --------------------------------------------------------

port_busy() { ss -ltnH "sport = :$1" 2>/dev/null | grep -q .; }

cfg_get() {  # cfg_get KEY → Wert aus vorhandener config.json (leer, falls nicht vorhanden)
    [ -f "$CONFIG" ] || return 0
    python3 - "$CONFIG" "$1" <<'EOF' 2>/dev/null || true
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
    info "Dienst stoppen und entfernen"
    systemctl disable --now "$SVC" >/dev/null 2>&1 || true
    rm -f "$SERVICE_FILE"
    systemctl daemon-reload || true
    systemctl reset-failed "$SVC" >/dev/null 2>&1 || true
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

install_packages() {
    info "Systempakete installieren: ${APT_PACKAGES[*]}"
    export DEBIAN_FRONTEND=noninteractive
    apt-get -o DPkg::Lock::Timeout=600 update -q || die "apt-get update fehlgeschlagen. Internetverbindung prüfen."
    apt-get -o DPkg::Lock::Timeout=600 install -y -q "${APT_PACKAGES[@]}" || die "Systempakete konnten nicht installiert werden."
    python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)' \
        || die "Python 3.9 oder neuer wird benötigt (gefunden: $(python3 -V 2>&1))."
}

download_release() {
    TMP="$(mktemp -d)"
    info "Neueste Version abfragen: $BASE_URL/latest.txt"
    local latest version sha
    latest="$(curl -fsSL --retry 3 "$BASE_URL/latest.txt")" \
        || die "latest.txt konnte nicht geladen werden ($BASE_URL)."
    read -r version sha _ <<<"$latest" || true
    [[ ${version:-} =~ ^[0-9A-Za-z._+-]+$ ]] || die "latest.txt ist ungültig."
    [[ ${sha:-} =~ ^[0-9a-f]{64}$ ]] || die "latest.txt enthält keine gültige Prüfsumme."
    info "Version $version herunterladen"
    curl -fsSL --retry 3 -o "$TMP/release.tar.gz" "$BASE_URL/fmnetweb-$version.tar.gz" \
        || die "fmnetweb-$version.tar.gz konnte nicht geladen werden."
    local got
    got="$(sha256sum "$TMP/release.tar.gz" | cut -d' ' -f1)"
    if [ "$got" != "$sha" ]; then
        die "Prüfsumme stimmt nicht (erwartet $sha, erhalten $got). Abbruch."
    fi
    mkdir "$TMP/src"
    tar -xzf "$TMP/release.tar.gz" -C "$TMP/src" --no-same-owner
    SRC="$TMP/src/fmnetweb-$version"
    [ -f "$SRC/fmnetweb/__init__.py" ] && [ -f "$SRC/requirements.txt" ] \
        || die "Release-Paket ist unvollständig."
    VERSION=$version
}

create_user_and_dirs() {
    if ! getent passwd "$SVC_USER" >/dev/null; then
        info "Systembenutzer $SVC_USER anlegen"
        useradd --system --user-group --no-create-home --home-dir "$DATA_DIR" \
            --shell /usr/sbin/nologin "$SVC_USER"
    fi
    install -d -m 755 -o root -g root "$APP_DIR"
    install -d -m 750 -o "$SVC_USER" -g "$SVC_USER" "$ETC_DIR" "$DATA_DIR"
    install -d -m 750 -o root -g "$SVC_USER" "$TLS_DIR"
}

install_app() {
    local py="$APP_DIR/venv/bin/python"
    if [ -x "$py" ] && ! "$py" -c 'import sys' >/dev/null 2>&1; then
        info "Vorhandene Python-Umgebung ist defekt – wird neu angelegt"
        rm -rf "$APP_DIR/venv"
    fi
    if [ ! -x "$py" ]; then
        info "Python-Umgebung anlegen: $APP_DIR/venv"
        python3 -m venv "$APP_DIR/venv" || die "python3 -m venv fehlgeschlagen."
    fi
    info "Python-Pakete installieren"
    if ! "$py" -m pip install --disable-pip-version-check -q -r "$SRC/requirements.txt"; then
        warn "Installation fehlgeschlagen – neuer Versuch ohne C-Erweiterungen"
        AIOHTTP_NO_EXTENSIONS=1 MULTIDICT_NO_EXTENSIONS=1 YARL_NO_EXTENSIONS=1 \
        FROZENLIST_NO_EXTENSIONS=1 PROPCACHE_NO_EXTENSIONS=1 \
            "$py" -m pip install --disable-pip-version-check -q -r "$SRC/requirements.txt" \
            || die "Python-Pakete konnten nicht installiert werden."
    fi
    info "Programm nach $APP_DIR/app kopieren"
    rm -rf "$APP_DIR/app.new"
    cp -R "$SRC" "$APP_DIR/app.new"
    chown -R root:root "$APP_DIR/app.new"
    find "$APP_DIR/app.new" -type d -exec chmod 755 {} +
    find "$APP_DIR/app.new" -type f -exec chmod 644 {} +
    chmod 755 "$APP_DIR/app.new/install/install.sh"
    rm -rf "$APP_DIR/app"
    mv "$APP_DIR/app.new" "$APP_DIR/app"
    "$py" -m compileall -q "$APP_DIR/app/fmnetweb" >/dev/null || true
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
        mv "$TLS_DIR/ca.key.new" "$TLS_DIR/ca.key"
        mv "$TLS_DIR/ca.crt.new" "$TLS_DIR/ca.crt"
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
    mv "$TLS_DIR/server.key.new" "$TLS_DIR/server.key"
    mv "$TLS_DIR/server.crt.new" "$TLS_DIR/server.crt"

    chown root:root "$TLS_DIR/ca.key"
    chmod 600 "$TLS_DIR/ca.key"
    chown root:"$SVC_USER" "$TLS_DIR/server.key"
    chmod 640 "$TLS_DIR/server.key"
    chown root:root "$TLS_DIR/ca.crt" "$TLS_DIR/server.crt"
    chmod 644 "$TLS_DIR/ca.crt" "$TLS_DIR/server.crt"
}

choose_ports() {
    local want cur_ca ans
    want="${PORT_ARG:-$(cfg_get web_port)}"
    valid_port "$want" || want=443

    WEB_PORT=$want
    if port_busy "$WEB_PORT"; then
        if [ "$NONINTERACTIVE" -eq 1 ] || ! have_tty; then
            if [ "$WEB_PORT" = "$FALLBACK_PORT" ] || port_busy "$FALLBACK_PORT"; then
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
                elif port_busy "$ans"; then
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
    if [ "$CA_PORT" = "$WEB_PORT" ] || port_busy "$CA_PORT"; then
        CA_PORT=$((WEB_PORT + 1))
        if [ "$CA_PORT" -gt 65535 ]; then CA_PORT=$((WEB_PORT - 1)); fi
        if [ "$cur_ca" != "$WEB_PORT" ]; then
            warn "Port $cur_ca ist belegt – Zertifikats-Download über Port $CA_PORT."
        fi
        if port_busy "$CA_PORT"; then
            warn "Port $CA_PORT ist ebenfalls belegt – der Zertifikats-Download ist evtl. nicht erreichbar."
        fi
    fi
    info "Web-Port $WEB_PORT, Zertifikats-Port $CA_PORT"
}

write_config() {
    local py="$APP_DIR/venv/bin/python"
    local -a args=(--config "$CONFIG" --web-port "$WEB_PORT" --ca-port "$CA_PORT")
    if [ -f "$CONFIG" ]; then
        info "Vorhandene Konfiguration bleibt erhalten (nur Ports werden aktualisiert)"
        (cd "$APP_DIR/app" && env -u FMNW_KEY -u FMNW_WEBPW \
            "$py" -m fmnetweb.setup_cli "${args[@]}") \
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
                ask call "Rufzeichen (z. B. DL1ABC)" "$call"
                call="${call^^}"
                if [[ $call =~ ^[A-Z0-9]{3,8}(-[A-Z0-9]{1,5})?$ ]]; then break; fi
                echo "Ungültiges Rufzeichen (z. B. DL1ABC oder DL1ABC-R)."
                call=""
            done
            while [ -z "$key" ]; do
                ask_secret key "Reflektor-Passwort (Auth-Key) für das FM-Funknetz"
            done
        fi
        args+=(--callsign "$call")
        if [ -n "${FMNW_SERVERS:-}" ]; then args+=(--servers "$FMNW_SERVERS"); fi
        info "Konfiguration schreiben: $CONFIG"
        (cd "$APP_DIR/app" && FMNW_KEY="$key" \
            "$py" -m fmnetweb.setup_cli "${args[@]}") \
            || die "Konfiguration konnte nicht geschrieben werden."
    fi
    chown "$SVC_USER:$SVC_USER" "$CONFIG"
    chmod 600 "$CONFIG"
}

install_service() {
    info "Dienst einrichten und starten"
    install -m 644 -o root -g root "$APP_DIR/app/install/fmnetweb.service" "$SERVICE_FILE"
    systemctl daemon-reload
    systemctl enable --now "$SVC" >/dev/null 2>&1 || systemctl enable --now "$SVC"
    systemctl enable --now avahi-daemon >/dev/null 2>&1 || true
    for _ in $(seq 1 30); do
        if systemctl is-active --quiet "$SVC" && port_busy "$WEB_PORT"; then
            return 0
        fi
        sleep 1
    done
    warn "Der Dienst läuft noch nicht. Details: journalctl -u $SVC -n 50"
}

finish() {
    local host ip web_suffix=""
    host="$(short_host)"
    ip="$(ipv4_list | head -n1)"
    [ -n "$ip" ] || ip="<IP>"
    if [ "$WEB_PORT" != "443" ]; then web_suffix=":$WEB_PORT"; fi
    echo
    if [ "$UPDATE" -eq 1 ]; then
        echo "Update auf Version $VERSION abgeschlossen. Die Konfiguration wurde beibehalten."
    else
        echo "Installation von Version $VERSION abgeschlossen."
    fi
    echo "Fertig! Öffnen: https://$host.local$web_suffix (oder https://$ip$web_suffix). iPhone: zuerst http://$ip:$CA_PORT/ca.mobileconfig installieren."
}

do_install() {
    UPDATE=0
    if [ -f "$SERVICE_FILE" ] || [ -d "$APP_DIR/app" ]; then UPDATE=1; fi
    install_packages
    download_release
    create_user_and_dirs
    if systemctl is-active --quiet "$SVC" 2>/dev/null; then
        info "Laufenden Dienst für das Update anhalten"
        systemctl stop "$SVC"
    fi
    install_app
    make_certs
    choose_ports
    write_config
    install_service
    finish
}

# --- Hauptprogramm -----------------------------------------------------------

while [ $# -gt 0 ]; do
    case "$1" in
        --uninstall) MODE=uninstall ;;
        --noninteractive) NONINTERACTIVE=1 ;;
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
