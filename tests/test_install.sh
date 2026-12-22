#!/usr/bin/env bash
# Ende-zu-Ende-Test des Installers auf einem Linux-System mit systemd (als root).
# Baut das Release, stellt es per HTTP lokal bereit, installiert, prüft,
# ändert den Web-Port über die Weboberfläche, aktualisiert (auch per Knopf über
# die systemd-.path-Units) und deinstalliert.
#
# Kontaktiert NICHT das echte FM-Funknetz und nicht df6ax.de: Reflektor-Server
# ist 127.0.0.1, Update-Server ein lokaler HTTP-Server (systemd-Drop-ins setzen
# FMNW_UPDATE_URL für die Update-Units, bevor sie installiert werden).
#
#   sudo bash tests/test_install.sh
#
# Achtung: Installiert und entfernt den Dienst "fmnetweb" auf diesem System.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
LOG="$(mktemp)"
JAR="$(mktemp)"
DUMMY="$(mktemp)"   # root-eigene Ziel-Datei für Symlink-Tests
WWW="$(mktemp -d)"  # Inhalt des lokalen Update-Servers
chmod 755 "$WWW"
UA_LOG="$(mktemp)"  # Pfad und User-Agent jeder Anfrage an den Update-Server
HTTP_PID=""
UNIT_DIR=/etc/systemd/system
UPDATE_UNITS=(fmnetweb-update-check.service fmnetweb-update-check.timer
              fmnetweb-update-check.path fmnetweb-update-install.service
              fmnetweb-update-install.path fmnetweb-update-rearm.service
              fmnetweb-network.service fmnetweb-network.path
              fmnetweb-power.service fmnetweb-power.path)
MIN_INTERVAL=5      # Drosselung von update.sh im Test (Vorgabe 30 s)
STATUS=/run/fmnetweb/update-status.json
BUILD1=900001
DONE=0

fail() { echo "FEHLER: $*" >&2; exit 1; }
ok() { echo "  ok: $*"; }

port_busy() { ss -ltnH "sport = :$1" 2>/dev/null | grep -q .; }
free_port() {
    python3 -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])'
}
http_code() { curl -s -o /dev/null -w '%{http_code}' --max-time 5 "$@" || true; }
wait_for() {  # wait_for SEKUNDEN BEFEHL…
    local n=$1; shift
    for _ in $(seq 1 "$n"); do
        if "$@"; then return 0; fi
        sleep 1
    done
    return 1
}
is_200() { [ "$(http_code "$@")" = "200" ]; }
svc_user() {
    local pid
    pid="$(systemctl show -p MainPID --value fmnetweb)"
    [ "$pid" != "0" ] || return 0
    ps -o user= -p "$pid" | tr -d ' '
}
svc_pid() { systemctl show -p MainPID --value fmnetweb; }

cleanup() {
    local rc=$?
    if [ -n "$HTTP_PID" ]; then kill "$HTTP_PID" 2>/dev/null || true; fi
    rm -f "$LOG" "$JAR" "$DUMMY" "$UA_LOG"
    rm -rf "$WWW"
    if [ "$DONE" -ne 1 ] && [ -z "${FMNW_TEST_KEEP:-}" ]; then
        echo "Test fehlgeschlagen – räume auf (FMNW_TEST_KEEP=1 zum Behalten)." >&2
        bash "$ROOT/install/install.sh" --uninstall --noninteractive >/dev/null 2>&1 || true
        local u
        for u in "${UPDATE_UNITS[@]}"; do rm -rf "${UNIT_DIR:?}/$u.d"; done
        systemctl daemon-reload || true
    fi
    if [ "$DONE" -ne 1 ] && [ "$rc" -eq 0 ]; then rc=1; fi
    exit "$rc"
}
trap cleanup EXIT

[ "$(id -u)" -eq 0 ] || fail "Test muss als root laufen."
command -v systemctl >/dev/null || fail "systemd fehlt."
if [ -e /opt/fmnetweb ] || [ -e /etc/fmnetweb ] || [ -e /etc/systemd/system/fmnetweb.service ] \
        || [ -e "$UNIT_DIR/fmnetweb-update-check.service" ] \
        || [ -e "$UNIT_DIR/fmnetweb-update-check.service.d" ]; then
    DONE=1  # vorhandene Installation nicht anfassen
    fail "FMNetWeb ist auf diesem System bereits installiert – Test abgebrochen."
fi

echo "== Rückfragen: Strg-D bricht ab (keine Endlosschleife)"
if command -v script >/dev/null; then
    ASK_FUNCS="$(sed -n '/^die()/p; /^input_aborted()/,/^}/p; /^ask()/,/^}/p; /^ask_secret()/,/^}/p'         "$ROOT/install/install.sh")"
    for call in "ask x Frage DEF" "ask_secret x Geheim" 'while true; do ask x Port 1; done'; do
        rc=0
        out="$( (sleep 1; printf ''; sleep 1; printf ''; sleep 1)             | timeout 15 script -qec "bash -c 'set -euo pipefail; $ASK_FUNCS
$call; echo WEITER'" /dev/null 2>&1)" || rc=$?
        [ "$rc" -eq 1 ] || fail "Strg-D bei '$call': Rückgabe $rc statt 1 ($out)"
        grep -q "Eingabe beendet (Strg-D)" <<<"$out" || fail "Strg-D bei '$call': keine Meldung ($out)"
        if grep -q WEITER <<<"$out"; then fail "Strg-D bei '$call': läuft weiter"; fi
    done
    ok "Strg-D an Rückfragen bricht mit Meldung ab"
else
    echo "  (übersprungen: 'script' fehlt)"
fi

# Status der Update-Prüfung (von update.sh als root geschrieben)
st_field() {
    python3 -c 'import json, sys; print(json.load(open(sys.argv[1])).get(sys.argv[2], ""))' \
        "$STATUS" "$1" 2>/dev/null || true
}
st_is() { [ "$(st_field state)" = "$1" ]; }
# request_as_service NAME – Anforderungsdatei wie der Dienst anlegen (als fmnetweb)
request_as_service() {
    runuser -u fmnetweb -- sh -c "echo x > /var/lib/fmnetweb/update-request-$1"
}
# run_via_path NAME SEKUNDEN ZUSTAND… – Knopf-Weg über die .path-Unit, warten auf Endzustand
# wait_throttle MODUS – warten, bis update.sh den Modus wieder ausführt
stamp_old() { [ ! -e "$1" ] || [ $(($(date +%s) - $(stat -c %Y "$1"))) -gt "$MIN_INTERVAL" ]; }
wait_throttle() { wait_for 30 stamp_old "/run/fmnetweb/last-$1" || fail "Drosselung $1 endet nicht"; }
run_via_path() {
    local name=$1 secs=$2 st want
    shift 2
    wait_throttle "$name"
    rm -f "$STATUS"
    request_as_service "$name"
    for _ in $(seq 1 "$secs"); do
        st="$(st_field state)"
        for want in "$@"; do
            if [ "$st" = "$want" ]; then return 0; fi
        done
        sleep 1
    done
    echo "Status: $(cat "$STATUS" 2>/dev/null)" >&2
    journalctl -u "fmnetweb-update-$name" -n 30 --no-pager >&2 || true
    tail -n 30 /var/log/fmnetweb-update.log >&2 || true
    return 1
}

echo "== Release bauen (Build $BUILD1)"
bash "$ROOT/make-release.sh" --build "$BUILD1" --dist "$WWW"
[ -f "$WWW/version.json" ] || fail "version.json fehlt"
[ ! -e "$WWW/latest.txt" ] || fail "latest.txt wird nicht mehr erzeugt"
TARBALL="$WWW/fmnetweb-update.tar.gz"
python3 - "$WWW/version.json" "$TARBALL" "$BUILD1" <<'EOF' || fail "version.json passt nicht zum Paket"
import hashlib, json, sys
m = json.load(open(sys.argv[1]))
assert m["version"] == int(sys.argv[3]), m
assert m["file"] == "fmnetweb-update.tar.gz", m
assert m["sha256"] == hashlib.sha256(open(sys.argv[2], "rb").read()).hexdigest()
assert m["semver"], m
EOF
ok "version.json (Build $BUILD1, Prüfsumme passt)"
if tar -tzf "$TARBALL" | grep -E '/(tests|tools|\.superpowers|docs/superpowers)/|live\.local\.json|\.key$|\.crt$|__pycache__|VEROEFFENTLICHEN'; then
    fail "Release enthält Dateien, die nicht hineingehören"
fi
ok "Release ohne Test-/Entwicklungsdateien"
[ "$(tar -xzOf "$TARBALL" --wildcards '*/BUILD')" = "$BUILD1" ] || fail "BUILD im Paket fehlt/falsch"
tar -tzf "$TARBALL" | grep -q '/install/update.sh$' || fail "update.sh fehlt im Paket"
ok "Paket enthält BUILD und update.sh"

HTTP_PORT="$(free_port)"
python3 - "$HTTP_PORT" "$WWW" "$UA_LOG" >/dev/null 2>&1 <<'EOF' &
import functools, http.server, sys
port, root, log = int(sys.argv[1]), sys.argv[2], sys.argv[3]
class H(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass
    def do_GET(self):
        with open(log, "a") as fh:
            fh.write("%s %s\n" % (self.path, self.headers.get("User-Agent", "")))
        super().do_GET()
http.server.ThreadingHTTPServer(("127.0.0.1", port),
                                functools.partial(H, directory=root)).serve_forever()
EOF
HTTP_PID=$!
wait_for 10 is_200 "http://127.0.0.1:$HTTP_PORT/version.json" || fail "HTTP-Server startet nicht"
export FMNW_BASE_URL="http://127.0.0.1:$HTTP_PORT"
# Update-Units nie gegen df6ax.de: Adresse per Drop-in, bevor die Units existieren
for u in fmnetweb-update-check.service fmnetweb-update-install.service; do
    mkdir -p "$UNIT_DIR/$u.d"
    printf '[Service]\nEnvironment=FMNW_UPDATE_URL=%s\nEnvironment=FMNW_UPDATE_TRIES=2\nEnvironment=FMNW_UPDATE_MIN_INTERVAL=%s\n' \
        "$FMNW_BASE_URL" "$MIN_INTERVAL" >"$UNIT_DIR/$u.d/test.conf"
done
systemctl daemon-reload
export FMNW_SERVERS=127.0.0.1 FMNW_CALL=N0CALL-T FMNW_KEY=dummy
unset FMNW_WEBPW

WEB_PORT=443
PORT_OPT=()
if port_busy 443; then
    WEB_PORT=9443
    PORT_OPT=(--port 9443)
    echo "Hinweis: Port 443 belegt – Test verwendet Port 9443."
fi
CA_PORT=80
if port_busy 80; then CA_PORT=$((WEB_PORT + 1)); fi
NEW_PORT=10443
while port_busy "$NEW_PORT" || [ "$NEW_PORT" = "$CA_PORT" ]; do NEW_PORT=$((NEW_PORT + 1)); done

echo "== Erstinstallation (Web-Port $WEB_PORT, CA-Port $CA_PORT)"
if ! bash "$ROOT/install/install.sh" --noninteractive "${PORT_OPT[@]}" >"$LOG" 2>&1; then
    cat "$LOG"; fail "install.sh fehlgeschlagen"
fi
tail -n 3 "$LOG"
grep -q "Fertig! Öffnen: https://" "$LOG" || fail "Abschlussmeldung fehlt"
grep -q "^FMNetWeb-Installer .* – Frank, DF6AX – https://df6ax.de$" "$LOG" || fail "Begrüßungszeile fehlt"
grep -q "GNU General Public License" "$LOG" || fail "Lizenzhinweis fehlt"
[ -f /opt/fmnetweb/app/LICENSE ] && [ -f /opt/fmnetweb/app/COPYRIGHT ] || fail "LICENSE/COPYRIGHT nicht installiert"

[ "$(systemctl is-active fmnetweb)" = "active" ] || fail "Dienst nicht aktiv"
ok "systemctl is-active fmnetweb = active"
wait_for 20 is_200 -k -L "https://localhost:$WEB_PORT/login" || fail "https://localhost:$WEB_PORT/login nicht 200"
ok "https://localhost:$WEB_PORT/login = 200"
is_200 "http://localhost:$CA_PORT/ca" || fail "http://localhost:$CA_PORT/ca nicht 200"
ok "http://localhost:$CA_PORT/ca = 200"
[ "$(svc_user)" = "fmnetweb" ] || fail "Dienst läuft nicht als fmnetweb (sondern: $(svc_user))"
ok "Dienst läuft als Benutzer fmnetweb"
curl -sfL --cacert /etc/fmnetweb/tls/ca.crt -o /dev/null "https://localhost:$WEB_PORT/login" \
    || fail "Server-Zertifikat wird von der eigenen CA nicht bestätigt"
ok "Server-Zertifikat von eigener CA signiert (SAN localhost)"
openssl x509 -in /etc/fmnetweb/tls/server.crt -noout -ext subjectAltName | grep -q "DNS:$(hostname -s).local" \
    || fail "SAN ohne hostname.local"
ok "SAN enthält $(hostname -s).local"
[ "$(stat -c '%U %a' /etc/fmnetweb/config.json)" = "fmnetweb 600" ] || fail "config.json Rechte falsch"
[ "$(stat -c '%U %a' /etc/fmnetweb/tls/ca.key)" = "root 600" ] || fail "ca.key Rechte falsch"
[ "$(stat -c '%U %G %a' /etc/fmnetweb/tls/server.key)" = "root fmnetweb 640" ] || fail "server.key Rechte falsch"
[ "$(stat -c '%U %G %a' /etc/fmnetweb)" = "root fmnetweb 1770" ] || fail "/etc/fmnetweb Rechte falsch: $(stat -c '%U %G %a' /etc/fmnetweb)"
[ "$(stat -c '%U %G %a' /etc/fmnetweb/tls)" = "root fmnetweb 750" ] || fail "/etc/fmnetweb/tls Rechte falsch"
ok "Dateirechte"
if runuser -u fmnetweb -- ln -s "$DUMMY" /etc/fmnetweb/tls/evil 2>/dev/null; then
    fail "fmnetweb kann in tls/ schreiben"
fi
if runuser -u fmnetweb -- mv -T /etc/fmnetweb/tls /etc/fmnetweb/tls.x 2>/dev/null; then
    fail "fmnetweb kann tls/ umbenennen"
fi
ok "Dienstbenutzer kann tls/ weder beschreiben noch ersetzen"
python3 - <<'EOF' || fail "Konfiguration unerwartet"
import json
c = json.load(open("/etc/fmnetweb/config.json"))
assert c["callsign"] == "N0CALL-T", c["callsign"]
assert c["servers"] == ["127.0.0.1"], c["servers"]
assert c["auth_key"] == "dummy"
assert c["web_password_hash"] == "", "Web-Passwort darf nicht gesetzt sein"
EOF
ok "Konfiguration (Server 127.0.0.1, Rufzeichen N0CALL-T, kein Web-Passwort)"

echo "== Update-Mechanismus eingerichtet"
[ "$(cat /opt/fmnetweb/BUILD)" = "$BUILD1" ] || fail "/opt/fmnetweb/BUILD falsch"
[ -n "$(cat /opt/fmnetweb/VERSION)" ] || fail "/opt/fmnetweb/VERSION fehlt"
[ "$(stat -c '%U %a' /opt/fmnetweb/update.sh)" = "root 755" ] || fail "update.sh fehlt/Rechte falsch"
for u in "${UPDATE_UNITS[@]}"; do
    [ -f "$UNIT_DIR/$u" ] || fail "$u fehlt"
done
for u in fmnetweb-update-check.service fmnetweb-update-check.timer fmnetweb-update-check.path \
         fmnetweb-update-install.path; do
    [ "$(systemctl is-enabled "$u")" = "enabled" ] || fail "$u nicht aktiviert"
done
for u in fmnetweb-update-check.timer fmnetweb-update-check.path fmnetweb-update-install.path; do
    [ "$(systemctl is-active "$u")" = "active" ] || fail "$u nicht aktiv"
done
ok "update.sh, Units, Timer und .path-Units aktiv"
wait_for 90 st_is current || fail "erste Update-Prüfung nicht 'current' (Status: $(cat "$STATUS" 2>/dev/null))"
[ "$(stat -c '%U %a' "$STATUS")" = "root 644" ] || fail "Status-Datei Rechte falsch"
if runuser -u fmnetweb -- sh -c "echo x > $STATUS" 2>/dev/null; then fail "fmnetweb kann den Status schreiben"; fi
ok "erste Prüfung nach der Installation: aktuell; Status nur von root beschreibbar"

echo "== Port-Wechsel über die Weboberfläche ($WEB_PORT -> $NEW_PORT)"
PID_BEFORE="$(svc_pid)"
code="$(http_code -k "https://localhost:$WEB_PORT/api/settings")"
if [ "$code" = "200" ]; then
    ok "Einstellungen ohne Anmeldung erreichbar (kein Web-Passwort gesetzt)"
else
    # Weboberfläche ohne Modus "ohne Passwort": Test-Passwort setzen und anmelden.
    echo "  Hinweis: /api/settings ohne Anmeldung -> HTTP $code; setze Test-Passwort und melde an."
    (cd /opt/fmnetweb/app && runuser -u fmnetweb -- /opt/fmnetweb/venv/bin/python -m fmnetweb.setup_cli \
        --config /etc/fmnetweb/config.json --web-password test123 >/dev/null) || fail "Passwort setzen"
    systemctl restart fmnetweb
    wait_for 20 is_200 -k -L "https://localhost:$WEB_PORT/login" || fail "Neustart nach Passwort"
    PID_BEFORE="$(svc_pid)"
    code="$(http_code -k -c "$JAR" -d password=test123 "https://localhost:$WEB_PORT/login")"
    [ "$code" = "302" ] || fail "Login fehlgeschlagen (HTTP $code)"
fi
resp="$(curl -sk -b "$JAR" -H 'Content-Type: application/json' \
    -d "{\"web_port\": $NEW_PORT}" "https://localhost:$WEB_PORT/api/settings")"
echo "$resp" | grep -q '"ok": true' || fail "Einstellungen nicht gespeichert: $resp"
wait_for 30 is_200 -k -L "https://localhost:$NEW_PORT/login" || {
    journalctl -u fmnetweb -n 30 --no-pager; fail "Dienst nach Port-Wechsel nicht auf Port $NEW_PORT erreichbar"; }
ok "https://localhost:$NEW_PORT/login = 200 nach Port-Wechsel"
[ "$(svc_user)" = "fmnetweb" ] || fail "Dienst nach Neustart nicht als fmnetweb"
if [ "$(svc_pid)" = "$PID_BEFORE" ]; then
    ok "Neustart per execv (gleiche PID $PID_BEFORE), Privileg-Port weiter nutzbar"
else
    ok "Neustart über systemd (PID $PID_BEFORE -> $(svc_pid))"
fi
if [ "$WEB_PORT" -lt 1024 ]; then
    is_200 "http://localhost:$CA_PORT/ca" || fail "CA-Port $CA_PORT nach execv nicht mehr gebunden"
    ok "Port $CA_PORT (<1024) nach Neustart wieder gebunden"
fi
port_busy "$WEB_PORT" && fail "alter Port $WEB_PORT noch belegt"
WEB_PORT=$NEW_PORT

echo "== Zweiter Lauf (Update)"
SUM_BEFORE="$(sha256sum /etc/fmnetweb/config.json | cut -d' ' -f1)"
CA_BEFORE="$(sha256sum /etc/fmnetweb/tls/ca.crt | cut -d' ' -f1)"
if ! FMNW_CALL=ANDERS FMNW_KEY=anders FMNW_WEBPW=anders \
        bash "$ROOT/install/install.sh" --noninteractive >"$LOG" 2>&1; then
    cat "$LOG"; fail "Update fehlgeschlagen"
fi
tail -n 3 "$LOG"
[ "$(sha256sum /etc/fmnetweb/config.json | cut -d' ' -f1)" = "$SUM_BEFORE" ] || fail "Konfiguration durch Update verändert"
ok "Konfiguration unverändert (Web-Port $NEW_PORT bleibt)"
[ "$(sha256sum /etc/fmnetweb/tls/ca.crt | cut -d' ' -f1)" = "$CA_BEFORE" ] || fail "CA durch Update verändert"
ok "CA unverändert"
[ "$(systemctl is-active fmnetweb)" = "active" ] || fail "Dienst nach Update nicht aktiv"
wait_for 20 is_200 -k -L "https://localhost:$WEB_PORT/login" || fail "nach Update nicht erreichbar"
ok "Dienst nach Update aktiv und erreichbar"

# expect_refused GRUND – Update muss scheitern, Ziel-Datei und laufender Dienst unberührt
expect_refused() {
    local pid_before sum_before
    pid_before="$(svc_pid)"
    sum_before="$(sha256sum "$DUMMY" | cut -d' ' -f1)"
    if bash "$ROOT/install/install.sh" --noninteractive >"$LOG" 2>&1; then
        fail "$1: Installer hat nicht abgebrochen"
    fi
    grep -q "symbolischer Link" "$LOG" || { cat "$LOG"; fail "$1: Meldung fehlt"; }
    [ "$(stat -c '%U %G %a' "$DUMMY")" = "root root 600" ] || fail "$1: Ziel-Datei verändert ($(stat -c '%U %G %a' "$DUMMY"))"
    [ "$(sha256sum "$DUMMY" | cut -d' ' -f1)" = "$sum_before" ] || fail "$1: Ziel-Inhalt verändert"
    [ "$(svc_pid)" = "$pid_before" ] || fail "$1: Dienst wurde angehalten"
    grep -q "alte Version läuft weiter" "$LOG" || fail "$1: Hinweis 'alte Version läuft weiter' fehlt"
}

echo "== Symlink-Schutz beim Update"
mv -T /etc/fmnetweb/tls/ca.crt /etc/fmnetweb/tls/ca.crt.real
ln -s "$DUMMY" /etc/fmnetweb/tls/ca.crt
expect_refused "tls/ca.crt als Link"
rm /etc/fmnetweb/tls/ca.crt
mv -T /etc/fmnetweb/tls/ca.crt.real /etc/fmnetweb/tls/ca.crt
ok "Link tls/ca.crt -> root-Datei: Abbruch, Ziel unverändert, Dienst läuft"
runuser -u fmnetweb -- mv -T /etc/fmnetweb/config.json /etc/fmnetweb/config.json.real
runuser -u fmnetweb -- ln -s "$DUMMY" /etc/fmnetweb/config.json
expect_refused "config.json als Link"
runuser -u fmnetweb -- rm /etc/fmnetweb/config.json
runuser -u fmnetweb -- mv -T /etc/fmnetweb/config.json.real /etc/fmnetweb/config.json
[ "$(sha256sum /etc/fmnetweb/config.json | cut -d' ' -f1)" = "$SUM_BEFORE" ] || fail "Konfiguration nach Link-Test verändert"
ok "vom Dienstbenutzer gesetzter Link config.json: Abbruch, Ziel unverändert, Dienst läuft"

echo "== Fehler während des Updates"
for point in vor_stopp nach_stopp; do
    PID_NOW="$(svc_pid)"
    if FMNW_TEST_FAIL=$point bash "$ROOT/install/install.sh" --noninteractive >"$LOG" 2>&1; then
        fail "$point: erzwungener Fehler wurde nicht gemeldet"
    fi
    grep -q "alte Version läuft weiter" "$LOG" || { cat "$LOG"; fail "$point: Hinweis fehlt"; }
    [ "$(systemctl is-active fmnetweb)" = "active" ] || fail "$point: Dienst nicht aktiv"
    wait_for 20 is_200 -k -L "https://localhost:$WEB_PORT/login" || fail "$point: Dienst nicht erreichbar"
    [ -f /opt/fmnetweb/app/fmnetweb/__init__.py ] || fail "$point: Programm fehlt"
    [ ! -e /opt/fmnetweb/app.new ] && [ ! -e /opt/fmnetweb/app.old ] || fail "$point: Reste app.new/app.old"
    if [ "$point" = vor_stopp ]; then
        [ "$(svc_pid)" = "$PID_NOW" ] || fail "vor_stopp: Dienst wurde unnötig neu gestartet"
    fi
    ok "Abbruch '$point': Dienst läuft weiter (alte Version)"
done
[ "$(sha256sum /etc/fmnetweb/config.json | cut -d' ' -f1)" = "$SUM_BEFORE" ] || fail "Konfiguration nach Fehlertests verändert"

echo "== Fehler bei den Nacharbeiten (neue Version läuft schon)"
rc=0
FMNW_TEST_FAIL=nach_start bash "$ROOT/install/install.sh" --noninteractive >"$LOG" 2>&1 || rc=$?
[ "$rc" -eq 3 ] || { cat "$LOG"; fail "nach_start: Exit-Code $rc statt 3"; }
grep -q "Neue Version .* läuft, Nacharbeiten fehlgeschlagen: Testabbruch an Stelle 'nach_start'" "$LOG" \
    || { cat "$LOG"; fail "nach_start: Meldung fehlt"; }
if grep -q "alte Version läuft weiter\|bisherige Version" "$LOG"; then
    cat "$LOG"; fail "nach_start: meldet fälschlich die alte Version"
fi
[ "$(systemctl is-active fmnetweb)" = "active" ] || fail "nach_start: Dienst nicht aktiv"
wait_for 20 is_200 -k -L "https://localhost:$WEB_PORT/login" || fail "nach_start: Dienst nicht erreichbar"
ok "Abbruch 'nach_start': Exit-Code 3, Meldung 'Neue Version … läuft, Nacharbeiten fehlgeschlagen'"

# set_bad_sha – Prüfsumme in version.json verfälschen (Original in version.json.bak)
set_bad_sha() {
    cp "$WWW/version.json" "$WWW/version.json.bak"
    python3 - "$WWW/version.json" <<'EOF'
import json, sys
m = json.load(open(sys.argv[1]))
m["sha256"] = "0" * 64
json.dump(m, open(sys.argv[1], "w"))
EOF
}

echo "== Prüfsummen-Fehler wird erkannt"
set_bad_sha
if bash "$ROOT/install/install.sh" --noninteractive >"$LOG" 2>&1; then
    mv "$WWW/version.json.bak" "$WWW/version.json"; fail "falsche Prüfsumme nicht erkannt"
fi
mv "$WWW/version.json.bak" "$WWW/version.json"
grep -q "Prüfsumme stimmt nicht" "$LOG" || { cat "$LOG"; fail "Meldung zur Prüfsumme fehlt"; }
[ "$(systemctl is-active fmnetweb)" = "active" ] || fail "Dienst nach abgebrochenem Update nicht aktiv"
ok "Abbruch bei falscher Prüfsumme, Dienst läuft weiter"

echo "== Update-Prüfung per Knopf (.path-Unit), User-Agent"
: >"$UA_LOG"
run_via_path check 90 current error || fail "Prüfung über .path-Unit endet nicht"
st_is current || fail "Prüfung: Status $(cat "$STATUS")"
[ ! -e /var/lib/fmnetweb/update-request-check ] || fail "Anforderungsdatei nicht entfernt"
grep -q "^/version.json FMNetWeb/[^ ]* (build $BUILD1; id=[0-9a-f]\{12\}; call=N0CALL-T)$" "$UA_LOG" \
    || { cat "$UA_LOG"; fail "User-Agent unerwartet"; }
ok "Status 'current', User-Agent mit Build, Geräte-ID und Rufzeichen N0CALL-T (Schreibweise exakt)"

BUILD2=$((BUILD1 + 1))
echo "== Neuer Build $BUILD2 auf dem Update-Server"
bash "$ROOT/make-release.sh" --build "$BUILD2" --dist "$WWW" >/dev/null
run_via_path check 90 available error || fail "Prüfung endet nicht"
st_is available || fail "Update nicht erkannt: $(cat "$STATUS")"
[ "$(st_field remote_build)" = "$BUILD2" ] && [ "$(st_field local_build)" = "$BUILD1" ] \
    || fail "Build-Nummern im Status falsch: $(cat "$STATUS")"
API="https://localhost:$WEB_PORT/api/update"
curl -sk -b "$JAR" "$API" | grep -q '"state": "available"' || fail "/api/update meldet kein Update"
ok "Status 'available' (Build $BUILD1 -> $BUILD2), auch über /api/update"

echo "== Update installieren per Knopf (POST /api/update/install)"
SUM_BEFORE="$(sha256sum /etc/fmnetweb/config.json | cut -d' ' -f1)"
code="$(http_code -k -b "$JAR" -X POST -H 'Origin: https://boese.example' "$API/install")"
[ "$code" = "403" ] || fail "fremder Ursprung nicht abgewiesen (HTTP $code)"
resp="$(curl -sk -b "$JAR" -X POST "$API/install")"
echo "$resp" | grep -q '"ok": true' || fail "Installation nicht angefordert: $resp"
for _ in $(seq 1 900); do
    st="$(st_field state)"
    if [ "$st" = updated ] || [ "$st" = error ]; then break; fi
    sleep 1
done
st_is updated || { tail -n 40 /var/log/fmnetweb-update.log; fail "Update per Knopf: Status $(cat "$STATUS")"; }
[ "$(cat /opt/fmnetweb/BUILD)" = "$BUILD2" ] || fail "/opt/fmnetweb/BUILD nicht $BUILD2"
[ "$(sha256sum /etc/fmnetweb/config.json | cut -d' ' -f1)" = "$SUM_BEFORE" ] || fail "Konfiguration durch Update verändert"
[ "$(systemctl is-active fmnetweb)" = "active" ] || fail "Dienst nach Update per Knopf nicht aktiv"
wait_for 30 is_200 -k -L "https://localhost:$WEB_PORT/login" || fail "nach Update per Knopf nicht erreichbar"
[ ! -e /var/lib/fmnetweb/update-request-install ] || fail "Anforderungsdatei nicht entfernt"
[ "$(systemctl is-active fmnetweb-update-install.path)" = "active" ] || fail "install.path nach Update nicht aktiv"
ok "Status 'updated', BUILD=$BUILD2, Konfiguration unverändert, Dienst aktiv"

BUILD3=$((BUILD2 + 1))
echo "== Update per Knopf mit falscher Prüfsumme (Build $BUILD3)"
bash "$ROOT/make-release.sh" --build "$BUILD3" --dist "$WWW" >/dev/null
set_bad_sha
PID_NOW="$(svc_pid)"
run_via_path install 120 error updated || fail "Update mit falscher Prüfsumme endet nicht"
st_is error || fail "falsche Prüfsumme nicht erkannt: $(cat "$STATUS")"
st_field msg | grep -q "Prüfsumme" || fail "Meldung zur Prüfsumme fehlt: $(cat "$STATUS")"
[ "$(cat /opt/fmnetweb/BUILD)" = "$BUILD2" ] || fail "BUILD nach verworfenem Update verändert"
[ "$(svc_pid)" = "$PID_NOW" ] || fail "Dienst wurde trotz verworfenem Update neu gestartet"
mv "$WWW/version.json.bak" "$WWW/version.json"
ok "Status 'error' (Prüfsumme), alte Version (Build $BUILD2) läuft weiter"

echo "== Drosselung: 15 Installations- und 15 Prüf-Anforderungen im Fehlerzustand"
st_is error || fail "Fehlerzustand erwartet: $(cat "$STATUS")"
for u in fmnetweb-update-check.service fmnetweb-update-install.service; do
    [ "$(systemctl show -p StartLimitBurst --value "$u")" = "20" ] \
        && [ "$(systemctl show -p StartLimitIntervalUSec --value "$u")" = "5min" ] \
        || fail "$u: Startlimit (300 s / 20) fehlt"
done
wait_throttle check
: >"$UA_LOG"
T0=$(date +%s)
for _ in $(seq 1 15); do
    request_as_service install
    request_as_service check
    sleep 0.1
done
echo "  30 Anforderungen in $(($(date +%s) - T0)) s"
wait_for 60 test ! -e /var/lib/fmnetweb/update-request-check -a ! -e /var/lib/fmnetweb/update-request-install \
    || fail "Anforderungen bleiben liegen"
wait_for 60 bash -c '! systemctl is-active --quiet fmnetweb-update-check.service fmnetweb-update-install.service' \
    || fail "Läufe enden nicht"
n_meta="$(grep -c '^/version.json ' "$UA_LOG" || true)"
n_pkg="$(grep -c '^/fmnetweb-update' "$UA_LOG" || true)"
echo "  Abrufe beim Update-Server: version.json $n_meta, Paket $n_pkg"
[ "$n_meta" -le 2 ] || { cat "$UA_LOG"; fail "zu viele Abrufe ($n_meta)"; }
[ "$n_pkg" -eq 0 ] || fail "Paket trotz fehlgeschlagenem Versuch < 5 min erneut geladen"
[ "$(cat /opt/fmnetweb/BUILD)" = "$BUILD2" ] || fail "BUILD verändert"
for u in fmnetweb-update-check.path fmnetweb-update-install.path; do
    [ "$(systemctl is-active "$u")" = "active" ] || fail "$u nach vielen Anforderungen nicht aktiv"
done
ok "höchstens $n_meta Abruf(e) von version.json, kein Paket-Download, .path-Units aktiv"

echo "== Startlimit erreicht: Units werden danach wieder scharf geschaltet"
mkdir -p "$UNIT_DIR/fmnetweb-update-check.service.d" "$UNIT_DIR/fmnetweb-update-rearm.service.d"
printf '[Unit]\nStartLimitIntervalSec=15\nStartLimitBurst=3\n' \
    >"$UNIT_DIR/fmnetweb-update-check.service.d/limit.conf"
printf '[Service]\nEnvironment=FMNW_REARM_DELAY=16\n' >"$UNIT_DIR/fmnetweb-update-rearm.service.d/test.conf"
systemctl daemon-reload
path_failed() { [ "$(systemctl is-active fmnetweb-update-check.path)" = "failed" ]; }
for _ in $(seq 1 12); do
    if path_failed; then break; fi
    request_as_service check
    sleep 0.5
done
wait_for 10 path_failed || fail "Startlimit im Test nicht erreicht"
ok "check.path nach Startlimit 'failed'"
rm -f "$UNIT_DIR/fmnetweb-update-check.service.d/limit.conf" "$UNIT_DIR/fmnetweb-update-rearm.service.d/test.conf"
rmdir "$UNIT_DIR/fmnetweb-update-rearm.service.d"
path_active() { [ "$(systemctl is-active fmnetweb-update-check.path)" = active ]; }
wait_for 60 path_active \
    || { systemctl status fmnetweb-update-rearm.service --no-pager; fail "check.path wird nicht wieder aktiv"; }
systemctl daemon-reload
wait_for 30 test ! -e /var/lib/fmnetweb/update-request-check || fail "liegengebliebene Anforderung nicht abgeholt"
run_via_path check 90 available current error || fail "Prüfung nach Startlimit endet nicht"
st_is available || fail "Prüfung nach Startlimit: $(cat "$STATUS")"
ok "fmnetweb-update-rearm.service schaltet check.path wieder scharf, nächste Prüfung läuft"

echo "== Rufzeichen abschaltbar (update_send_callsign=false)"
resp="$(curl -sk -b "$JAR" -H 'Content-Type: application/json' \
    -d '{"update_send_callsign": false}' "https://localhost:$WEB_PORT/api/settings")"
echo "$resp" | grep -q '"ok": true' || fail "Einstellung nicht gespeichert: $resp"
: >"$UA_LOG"
run_via_path check 90 available current error || fail "Prüfung endet nicht"
grep -q "^/version.json FMNetWeb/.*; id=[0-9a-f]\{12\}; call=none)$" "$UA_LOG" \
    || { cat "$UA_LOG"; fail "Rufzeichen trotz Abschaltung gesendet"; }
if grep -q N0CALL "$UA_LOG"; then fail "Rufzeichen trotz Abschaltung im User-Agent"; fi
ok "User-Agent mit call=none"

echo "== Deinstallation"
bash "$ROOT/install/install.sh" --uninstall --noninteractive >"$LOG" 2>&1 || { cat "$LOG"; fail "Deinstallation fehlgeschlagen"; }
[ ! -e /opt/fmnetweb ] || fail "/opt/fmnetweb existiert noch"
[ ! -e /etc/fmnetweb ] || fail "/etc/fmnetweb existiert noch"
[ ! -e /var/lib/fmnetweb ] || fail "/var/lib/fmnetweb existiert noch"
[ ! -e /etc/systemd/system/fmnetweb.service ] || fail "Service-Datei existiert noch"
for u in "${UPDATE_UNITS[@]}"; do
    [ ! -e "$UNIT_DIR/$u" ] && [ ! -e "$UNIT_DIR/$u.d" ] || fail "$u existiert noch"
done
[ ! -e /etc/tmpfiles.d/fmnetweb.conf ] || fail "tmpfiles-Datei existiert noch"
[ ! -e /run/fmnetweb ] || fail "/run/fmnetweb existiert noch"
[ ! -e /var/log/fmnetweb-update.log ] || fail "Update-Log existiert noch"
if systemctl list-units --all --plain --no-legend 'fmnetweb*' | grep -q .; then
    systemctl list-units --all --plain --no-legend 'fmnetweb*'
    fail "systemd kennt noch FMNetWeb-Units"
fi
getent passwd fmnetweb >/dev/null && fail "Benutzer fmnetweb existiert noch"
port_busy "$WEB_PORT" && fail "Port $WEB_PORT noch belegt"
ok "alles entfernt"

DONE=1
echo "ALLE INSTALL-TESTS OK"
