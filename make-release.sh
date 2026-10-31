#!/usr/bin/env bash
# Erstellt das Release-Paket von FMNetWeb in dist/.
#   dist/fmnetweb-<version>.tar.gz   Programm, Installer, Anleitung
#   dist/latest.txt                  "<version> <sha256>"
#   dist/install.sh                  Installer zum Herunterladen
#   dist/anleitung.html              Anleitung (falls vorhanden)
#   dist/anleitung.pdf               Anleitung als PDF (falls vorhanden)
#
# Das Paket entsteht nur aus eingechecktem Inhalt (git archive HEAD), nie aus
# dem Arbeitsverzeichnis. Nicht eingecheckte Änderungen in ausgelieferten
# Pfaden führen zum Abbruch.
set -euo pipefail

cd "$(dirname "$0")"

command -v git >/dev/null 2>&1 || { echo "Fehler: git wird benötigt." >&2; exit 1; }

VERSION="$(sed -n 's/^__version__ = "\(.*\)"$/\1/p' fmnetweb/__init__.py)"
if [ -z "$VERSION" ]; then
    echo "Fehler: Version in fmnetweb/__init__.py nicht gefunden." >&2
    exit 1
fi

INST_VERSION="$(sed -n 's/^INSTALLER_VERSION="\(.*\)"$/\1/p' install/install.sh)"
if [ "$INST_VERSION" != "$VERSION" ]; then
    echo "Fehler: INSTALLER_VERSION in install/install.sh ($INST_VERSION) passt nicht zu $VERSION." >&2
    exit 1
fi

NAME="fmnetweb-$VERSION"
TARBALL="dist/$NAME.tar.gz"

CONTENT=(fmnetweb install requirements.txt LICENSE COPYRIGHT)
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

SHIPPED=("${CONTENT[@]}" make-release.sh)
for f in docs/anleitung.html docs/anleitung.pdf; do
    if [ -f "$f" ]; then SHIPPED+=("$f"); fi
done
DIRTY="$(git status --porcelain --untracked-files=all -- "${SHIPPED[@]}" \
    | grep -Ev '(__pycache__/|\.pyc$|\.local\.json$|\.key$|\.crt$|\.pem$)' || true)"
if [ -n "$DIRTY" ]; then
    echo "Fehler: Es gibt nicht eingecheckte Änderungen in ausgelieferten Dateien:" >&2
    echo "$DIRTY" >&2
    echo "Bitte zuerst committen (das Release enthält nur eingecheckten Inhalt)." >&2
    exit 1
fi
for f in "${CONTENT[@]}"; do
    if ! git ls-files --error-unmatch -- "$f" >/dev/null 2>&1; then
        echo "Fehler: $f ist nicht eingecheckt." >&2
        exit 1
    fi
done

mkdir -p dist
rm -f "$TARBALL" dist/latest.txt dist/install.sh dist/anleitung.html dist/anleitung.pdf

git archive --format=tar --prefix="$NAME/" HEAD -- "${CONTENT[@]}" \
    ':(exclude,glob)**/__pycache__/**' ':(exclude,glob)**/*.pyc' \
    ':(exclude,glob)**/*.local.json' ':(exclude,glob)**/*.key' \
    ':(exclude,glob)**/*.crt' ':(exclude,glob)**/*.pem' \
    | gzip -n -9 > "$TARBALL"

SHA="$(sha256sum "$TARBALL" | cut -d' ' -f1)"
printf '%s %s\n' "$VERSION" "$SHA" > dist/latest.txt

git show HEAD:install/install.sh > dist/install.sh
chmod 755 dist/install.sh
UPLOAD=("$TARBALL" dist/latest.txt dist/install.sh)
if git cat-file -e HEAD:docs/anleitung.html 2>/dev/null; then
    git show HEAD:docs/anleitung.html > dist/anleitung.html
    UPLOAD+=(dist/anleitung.html)
else
    echo "Hinweis: docs/anleitung.html fehlt – wird nicht kopiert." >&2
fi
if git cat-file -e HEAD:docs/anleitung.pdf 2>/dev/null; then
    git show HEAD:docs/anleitung.pdf > dist/anleitung.pdf
    UPLOAD+=(dist/anleitung.pdf)
else
    echo "Hinweis: docs/anleitung.pdf fehlt – wird nicht kopiert (tools/make-pdf.py)." >&2
fi

echo "Release $VERSION erstellt (sha256 $SHA)."
echo "Diese Dateien nach https://df6ax.de/fmnetweb/ hochladen: ${UPLOAD[*]}"
