#!/usr/bin/env bash
# Erstellt das Release-Paket von FMNetWeb in dist/.
#   dist/fmnetweb-update.tar.gz   Programm, Installer, Anleitung, VERSION, BUILD
#   dist/version.json             {"version": <Build>, "semver": "<Version>",
#                                  "sha256": "<Prüfsumme>", "file": "fmnetweb-update.tar.gz"}
#   dist/changes.json             Änderungen je Build („Das ist neu“ vor dem Update)
#   dist/install.sh               Installer zum Herunterladen
#   dist/anleitung.html           Anleitung (falls vorhanden)
#   dist/anleitung.pdf            Anleitung als PDF (falls vorhanden)
#
#   bash make-release.sh [--build N] [--dist VERZEICHNIS]
#
# Die Build-Nummer steht in der Datei BUILD (tools/publish.py erhöht sie nach
# erfolgreicher Veröffentlichung); --build N überschreibt sie (für Tests).
#
# Das Paket entsteht nur aus eingechecktem Inhalt (git archive HEAD), nie aus
# dem Arbeitsverzeichnis. Nicht eingecheckte Änderungen in ausgelieferten
# Pfaden führen zum Abbruch.
set -euo pipefail

cd "$(dirname "$0")"

die() { echo "Fehler: $*" >&2; exit 1; }

BUILD_ARG=""
DIST=dist
while [ $# -gt 0 ]; do
    case "$1" in
        --build) [ $# -ge 2 ] || die "--build benötigt eine Zahl."; BUILD_ARG=$2; shift ;;
        --dist) [ $# -ge 2 ] || die "--dist benötigt ein Verzeichnis."; DIST=$2; shift ;;
        *) die "Unbekannte Option: $1" ;;
    esac
    shift
done

command -v git >/dev/null 2>&1 || die "git wird benötigt."

VERSION="$(sed -n 's/^__version__ = "\(.*\)"$/\1/p' fmnetweb/__init__.py)"
[ -n "$VERSION" ] || die "Version in fmnetweb/__init__.py nicht gefunden."

INST_VERSION="$(sed -n 's/^INSTALLER_VERSION="\(.*\)"$/\1/p' install/install.sh)"
if [ "$INST_VERSION" != "$VERSION" ]; then
    die "INSTALLER_VERSION in install/install.sh ($INST_VERSION) passt nicht zu $VERSION."
fi

if [ -n "$BUILD_ARG" ]; then
    BUILD=$BUILD_ARG
else
    [ -f BUILD ] || die "Datei BUILD fehlt."
    BUILD="$(tr -d '[:space:]' <BUILD)"
fi
[[ $BUILD =~ ^[1-9][0-9]{0,8}$ ]] || die "Ungültige Build-Nummer: $BUILD"

NAME="fmnetweb-$VERSION"
PKG_FILE=fmnetweb-update.tar.gz
TARBALL="$DIST/$PKG_FILE"

CONTENT=(fmnetweb install requirements.txt LICENSE COPYRIGHT)
if [ -f ANLEITUNG.md ]; then
    CONTENT+=(ANLEITUNG.md)
else
    echo "Hinweis: ANLEITUNG.md fehlt – Paket wird ohne Anleitung gebaut." >&2
fi
for f in "${CONTENT[@]}"; do
    [ -e "$f" ] || die "$f fehlt."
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
    git ls-files --error-unmatch -- "$f" >/dev/null 2>&1 || die "$f ist nicht eingecheckt."
done

# Änderungsliste („Das ist neu“): für ein echtes Release Pflicht.
if [ -z "$BUILD_ARG" ] && ! grep -Eq "\"build\": *$BUILD, *\"version\": *\"${VERSION//./\\.}\"" \
        fmnetweb/static/changes.json; then
    die "fmnetweb/static/changes.json hat keinen Eintrag für Build $BUILD, Version $VERSION."
fi

mkdir -p "$DIST"
rm -f "$TARBALL" "$DIST/version.json" "$DIST/changes.json" "$DIST/install.sh" "$DIST/anleitung.html" \
    "$DIST/anleitung.pdf" "$DIST/latest.txt" "$DIST"/fmnetweb-[0-9]*.tar.gz

# VERSION und BUILD liegen im Paket neben dem Programm (für update.sh/install.sh).
META_DIR="$(mktemp -d)"
trap 'rm -rf "$META_DIR"' EXIT
printf '%s\n' "$VERSION" >"$META_DIR/VERSION"
printf '%s\n' "$BUILD" >"$META_DIR/BUILD"

git archive --format=tar --prefix="$NAME/" \
    --add-file="$META_DIR/VERSION" --add-file="$META_DIR/BUILD" \
    HEAD -- "${CONTENT[@]}" \
    ':(exclude,glob)**/__pycache__/**' ':(exclude,glob)**/*.pyc' \
    ':(exclude,glob)**/*.local.json' ':(exclude,glob)**/*.key' \
    ':(exclude,glob)**/*.crt' ':(exclude,glob)**/*.pem' \
    | gzip -n -9 > "$TARBALL"

SHA="$(sha256sum "$TARBALL" | cut -d' ' -f1)"
printf '{\n  "version": %d,\n  "semver": "%s",\n  "sha256": "%s",\n  "file": "%s"\n}\n' \
    "$BUILD" "$VERSION" "$SHA" "$PKG_FILE" > "$DIST/version.json"

git show HEAD:install/install.sh > "$DIST/install.sh"
chmod 755 "$DIST/install.sh"
git show HEAD:fmnetweb/static/changes.json > "$DIST/changes.json"
UPLOAD=("$DIST/install.sh" "$DIST/changes.json")
if git cat-file -e HEAD:docs/anleitung.html 2>/dev/null; then
    git show HEAD:docs/anleitung.html > "$DIST/anleitung.html"
    UPLOAD+=("$DIST/anleitung.html")
else
    echo "Hinweis: docs/anleitung.html fehlt – wird nicht kopiert." >&2
fi
if git cat-file -e HEAD:docs/anleitung.pdf 2>/dev/null; then
    git show HEAD:docs/anleitung.pdf > "$DIST/anleitung.pdf"
    UPLOAD+=("$DIST/anleitung.pdf")
else
    echo "Hinweis: docs/anleitung.pdf fehlt – wird nicht kopiert (tools/make-pdf.py)." >&2
fi
UPLOAD+=("$TARBALL" "$DIST/version.json")

echo "Release $VERSION, Build $BUILD erstellt (sha256 $SHA)."
echo "Veröffentlichen mit: python tools/publish.py"
echo "(Dateien für https://df6ax.de/fmnetweb/, version.json zuletzt: ${UPLOAD[*]})"
