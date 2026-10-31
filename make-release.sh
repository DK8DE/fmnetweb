#!/usr/bin/env bash
# Erstellt das Release-Paket von FMNetWeb in dist/.
#   dist/fmnetweb-<version>.tar.gz   Programm, Installer, Anleitung
#   dist/latest.txt                  "<version> <sha256>"
#   dist/install.sh                  Installer zum Herunterladen
#   dist/anleitung.html              Anleitung (falls vorhanden)
set -euo pipefail

cd "$(dirname "$0")"

VERSION="$(sed -n 's/^__version__ = "\(.*\)"$/\1/p' fmnetweb/__init__.py)"
if [ -z "$VERSION" ]; then
    echo "Fehler: Version in fmnetweb/__init__.py nicht gefunden." >&2
    exit 1
fi

NAME="fmnetweb-$VERSION"
TARBALL="dist/$NAME.tar.gz"

CONTENT=(fmnetweb install requirements.txt LICENSE)
if [ -f ANLEITUNG.md ]; then
    CONTENT+=(ANLEITUNG.md)
else
    echo "Hinweis: ANLEITUNG.md fehlt – Paket wird ohne Anleitung gebaut." >&2
fi
for f in "${CONTENT[@]}"; do
    if [ ! -e "$f" ]; then
        echo "Fehler: $f fehlt." >&2
        exit 1
    fi
done

mkdir -p dist
rm -f "dist/$NAME.tar.gz" dist/latest.txt dist/install.sh dist/anleitung.html

tar --create --gzip --file "$TARBALL" \
    --exclude='__pycache__' --exclude='*.pyc' --exclude='*.local.json' \
    --exclude='*.key' --exclude='*.crt' --exclude='*.pem' \
    --sort=name --owner=0 --group=0 --numeric-owner \
    --mode='u+rwX,go+rX,go-w' \
    --transform "s,^,$NAME/," \
    "${CONTENT[@]}"

SHA="$(sha256sum "$TARBALL" | cut -d' ' -f1)"
printf '%s %s\n' "$VERSION" "$SHA" > dist/latest.txt

cp install/install.sh dist/install.sh
chmod 755 dist/install.sh
UPLOAD=("$TARBALL" dist/latest.txt dist/install.sh)
if [ -f docs/anleitung.html ]; then
    cp docs/anleitung.html dist/anleitung.html
    UPLOAD+=(dist/anleitung.html)
else
    echo "Hinweis: docs/anleitung.html fehlt – wird nicht kopiert." >&2
fi

echo "Release $VERSION erstellt (sha256 $SHA)."
echo "Diese Dateien nach https://df6ax.de/fmnetweb/ hochladen: ${UPLOAD[*]}"
