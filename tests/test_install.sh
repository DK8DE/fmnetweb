#!/usr/bin/env bash
# Ende-zu-Ende-Test des Installers auf einem Linux-System mit systemd (als root).
# Baut das Release, stellt dist/ per HTTP lokal bereit, installiert, prüft,
# ändert den Web-Port über die Weboberfläche, aktualisiert und deinstalliert.
#
# Kontaktiert NICHT das echte FM-Funknetz: Reflektor-Server ist 127.0.0.1.
#
#   sudo bash tests/test_install.sh
#
# Achtung: Installiert und entfernt den Dienst "fmnetweb" auf diesem System.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
LOG="$(mktemp)"
JAR="$(mktemp)"
DUMMY="$(mktemp)"   # root-eigene Ziel-Datei für Symlink-Tests
HTTP_PID=""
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
    if [ -n "$HTTP_PID" ]; then kill "$HTTP_PID" 2>/dev/null || true; fi
    rm -f "$LOG" "$JAR" "$DUMMY"
    if [ "$DONE" -ne 1 ] && [ -z "${FMNW_TEST_KEEP:-}" ]; then
        echo "Test fehlgeschlagen – räume auf (FMNW_TEST_KEEP=1 zum Behalten)." >&2
        bash "$ROOT/install/install.sh" --uninstall --noninteractive >/dev/null 2>&1 || true
    fi
}
trap cleanup EXIT

[ "$(id -u)" -eq 0 ] || fail "Test muss als root laufen."
command -v systemctl >/dev/null || fail "systemd fehlt."
if [ -e /opt/fmnetweb ] || [ -e /etc/fmnetweb ] || [ -e /etc/systemd/system/fmnetweb.service ]; then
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

echo "== Release bauen"
bash "$ROOT/make-release.sh"
[ -f "$ROOT/dist/latest.txt" ] || fail "dist/latest.txt fehlt"
TARBALL="$ROOT/dist/fmnetweb-$(cut -d' ' -f1 "$ROOT/dist/latest.txt").tar.gz"
if tar -tzf "$TARBALL" | grep -E '/(tests|tools|\.superpowers|docs/superpowers)/|live\.local\.json|\.key$|\.crt$|__pycache__'; then
    fail "Release enthält Dateien, die nicht hineingehören"
fi
ok "Release ohne Test-/Entwicklungsdateien"

HTTP_PORT="$(free_port)"
python3 -m http.server "$HTTP_PORT" --bind 127.0.0.1 --directory "$ROOT/dist" >/dev/null 2>&1 &
HTTP_PID=$!
wait_for 10 is_200 "http://127.0.0.1:$HTTP_PORT/latest.txt" || fail "HTTP-Server startet nicht"
export FMNW_BASE_URL="http://127.0.0.1:$HTTP_PORT"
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

echo "== Prüfsummen-Fehler wird erkannt"
cp "$ROOT/dist/latest.txt" "$ROOT/dist/latest.txt.bak"
printf '%s %s\n' "$(cut -d' ' -f1 "$ROOT/dist/latest.txt.bak")" "$(printf '0%.0s' $(seq 1 64))" >"$ROOT/dist/latest.txt"
if bash "$ROOT/install/install.sh" --noninteractive >"$LOG" 2>&1; then
    mv "$ROOT/dist/latest.txt.bak" "$ROOT/dist/latest.txt"; fail "falsche Prüfsumme nicht erkannt"
fi
mv "$ROOT/dist/latest.txt.bak" "$ROOT/dist/latest.txt"
grep -q "Prüfsumme stimmt nicht" "$LOG" || { cat "$LOG"; fail "Meldung zur Prüfsumme fehlt"; }
[ "$(systemctl is-active fmnetweb)" = "active" ] || fail "Dienst nach abgebrochenem Update nicht aktiv"
ok "Abbruch bei falscher Prüfsumme, Dienst läuft weiter"

echo "== Deinstallation"
bash "$ROOT/install/install.sh" --uninstall --noninteractive >"$LOG" 2>&1 || { cat "$LOG"; fail "Deinstallation fehlgeschlagen"; }
[ ! -e /opt/fmnetweb ] || fail "/opt/fmnetweb existiert noch"
[ ! -e /etc/fmnetweb ] || fail "/etc/fmnetweb existiert noch"
[ ! -e /var/lib/fmnetweb ] || fail "/var/lib/fmnetweb existiert noch"
[ ! -e /etc/systemd/system/fmnetweb.service ] || fail "Service-Datei existiert noch"
getent passwd fmnetweb >/dev/null && fail "Benutzer fmnetweb existiert noch"
port_busy "$WEB_PORT" && fail "Port $WEB_PORT noch belegt"
ok "alles entfernt"

DONE=1
echo "ALLE INSTALL-TESTS OK"
