"""F6: Autor-, Versions- und Lizenzangaben."""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

import fmnetweb
from tests.test_web import Env

ROOT = Path(__file__).resolve().parent.parent
COPYRIGHT_LINE = "Copyright (C) 2026 Frank, DF6AX (https://df6ax.de)"
SPDX = "SPDX-License-Identifier: GPL-2.0-or-later"
LICENSE_SHORT = (
    "FMNetWeb ist freie Software. Sie darf frei kopiert, weitergegeben und "
    "verändert werden – nach den Bedingungen der GNU General Public License "
    "Version 2 oder (nach Wahl) einer späteren Version. Wer eine veränderte "
    "Fassung weitergibt, muss sie ebenfalls unter dieser Lizenz und mit "
    "Quelltext weitergeben. Die Software wird ohne jede Gewährleistung "
    "bereitgestellt.")
HAM_NOTE = ("Amateurfunk-Hinweis: Senden über das FM-Funknetz ist nur mit "
            "gültiger Amateurfunk-Zulassung und eigenem Zugang erlaubt.")
SOURCE_SUFFIXES = {".py", ".js", ".css", ".html", ".sh"}
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+")


VENDOR_DIR = ROOT / "fmnetweb/static/vendor"   # fremder Code mit eigener Lizenz (siehe vendor/*/LICENSE)


def shipped_sources():
    for top in ("fmnetweb", "install"):
        for p in sorted((ROOT / top).rglob("*")):
            if (p.is_file() and p.suffix in SOURCE_SUFFIXES and "__pycache__" not in p.parts
                    and VENDOR_DIR not in p.parents):
                yield p


def flat(text: str) -> str:
    return " ".join(text.split())


# --- Paket-Metadaten -------------------------------------------------------

def test_package_metadata():
    assert fmnetweb.__author__ == "Frank, DF6AX"
    assert fmnetweb.__url__ == "https://df6ax.de"
    assert fmnetweb.__license__ == "GPL-2.0-or-later"
    assert fmnetweb.__copyright__ == COPYRIGHT_LINE


def test_cli_version():
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    out = subprocess.run([sys.executable, "-m", "fmnetweb", "--version"],
                         cwd=str(ROOT), env=env, capture_output=True, check=True)
    assert out.stdout.decode("utf-8").strip() == (
        "FMNetWeb %s – Copyright (C) 2026 Frank, DF6AX – GPL-2.0-or-later"
        % fmnetweb.__version__)


# --- Weboberfläche -----------------------------------------------------------

async def test_license_route_open_without_password(tmp_path):
    e = Env(tmp_path, web_password_hash="")
    await e.start()
    try:
        r = await e.client.get("/license", allow_redirects=False)
        assert r.status == 200
        assert r.content_type == "text/plain"
        assert r.charset == "utf-8"
        assert "GNU GENERAL PUBLIC LICENSE" in await r.text()
    finally:
        await e.close()


async def test_license_route_needs_login_with_password(tmp_path):
    e = Env(tmp_path)
    await e.start()
    try:
        r = await e.client.get("/license", allow_redirects=False)
        assert r.status == 302 and r.headers["Location"] == "/login"
        await e.login()
        r = await e.client.get("/license", headers=e.auth)
        assert r.status == 200
        assert "GNU GENERAL PUBLIC LICENSE" in await r.text()
    finally:
        await e.close()


async def test_settings_api_reports_version(tmp_path):
    e = Env(tmp_path, web_password_hash="")
    await e.start()
    try:
        r = await e.client.get("/api/settings")
        assert (await r.json())["version"] == fmnetweb.__version__
    finally:
        await e.close()


def test_settings_page_about_section():
    page = (ROOT / "fmnetweb/static/settings.html").read_text(encoding="utf-8")
    text = flat(re.sub(r"<[^>]+>", "", page))
    assert "Über FMNetWeb" in page
    assert 'id="about_version"' in page
    assert "Frank, DF6AX" in page
    assert "Jörg, DK8DE" in page
    assert 'href="https://df6ax.de"' in page
    assert 'href="/license"' in page
    assert LICENSE_SHORT in text
    assert HAM_NOTE in text


def test_main_page_footer():
    page = (ROOT / "fmnetweb/static/index.html").read_text(encoding="utf-8")
    assert 'id="foot-ver"' in page
    assert "DF6AX" in page and "GPL" in page
    # Versionsnummer steht in der Kopfzeile; die Sprache wird in den Einstellungen gewählt
    assert 'id="head-ver"' in page
    assert 'class="lang-switch"' not in page


# --- Quelldateien, Paket, Installer ----------------------------------------

def test_spdx_header_in_every_shipped_source():
    missing = []
    for p in shipped_sources():
        head = p.read_text(encoding="utf-8").splitlines()[:4]
        joined = "\n".join(head)
        if SPDX not in joined or COPYRIGHT_LINE not in joined:
            missing.append(str(p.relative_to(ROOT)))
    assert not missing, "SPDX-Kopf fehlt: %s" % ", ".join(missing)
    assert len(list(shipped_sources())) > 15


def test_no_email_address_shipped():
    files = list(shipped_sources()) + [ROOT / n for n in (
        "COPYRIGHT", "ANLEITUNG.md", "docs/anleitung.html", "make-release.sh")]
    found = []
    for p in files:
        for m in EMAIL_RE.finditer(p.read_text(encoding="utf-8")):
            if not m.group(0).endswith(".local"):
                found.append("%s: %s" % (p.name, m.group(0)))
    assert not found


def test_copyright_file():
    text = (ROOT / "COPYRIGHT").read_text(encoding="utf-8")
    assert COPYRIGHT_LINE in text
    assert LICENSE_SHORT in flat(text)
    assert HAM_NOTE in flat(text)
    assert "LICENSE" in text
    assert "https://github.com/sm0svx/svxlink" in text


def test_release_ships_copyright_and_pdf():
    script = (ROOT / "make-release.sh").read_text(encoding="utf-8")
    assert re.search(r"CONTENT=\([^)]*COPYRIGHT", script)
    assert "dist/anleitung.pdf" in script
    assert (ROOT / "docs/anleitung.pdf").read_bytes()[:5] == b"%PDF-"


def test_installer_banner_and_license():
    script = (ROOT / "install/install.sh").read_text(encoding="utf-8")
    m = re.search(r'^INSTALLER_VERSION="([^"]+)"$', script, re.M)
    assert m and m.group(1) == fmnetweb.__version__
    assert "FMNetWeb-Installer $INSTALLER_VERSION – Frank, DF6AX – https://df6ax.de" in script
    assert "GNU General Public License" in script
    assert "svxlink_has_radio_filters" in script
    assert "300-5000" in script
    assert "install_svxlink" in script
    assert 'grep -Eq "$SVXLINK_FILTER_STRINGS" <<< "$dump"' in script
    assert "pipefail" in script
    assert "Systempakete sind vorhanden" in script
    assert "mehrere Stunden" in script
    build = (ROOT / "install/build-svxlink.sh").read_text(encoding="utf-8")
    assert "svxlink-nofilter.patch" in build
    assert "Bau-Pakete sind vorhanden" in build
    assert "vorhandenen Baustand weitergebaut" in build
    assert "restore_source_mtimes" in build
    assert (ROOT / "install/svxlink-nofilter.patch").is_file()
    # Kali: g++ 16 braucht das const, dpkg-architecture steckt in dpkg-dev
    assert "svxlink-gcc16.patch" in build
    assert (ROOT / "install/svxlink-gcc16.patch").is_file()
    packages = re.search(r"BUILD_PACKAGES=\((.*?)\)", build, re.S)
    assert packages and "dpkg-dev" in packages.group(1).split()


def test_manual_author_and_license_chapter():
    for name in ("ANLEITUNG.md", "docs/anleitung.html"):
        text = (ROOT / name).read_text(encoding="utf-8")
        plain = flat(re.sub(r"<[^>]+>|\*\*", "", text))
        assert "Frank, DF6AX" in plain, name
        assert flat("Jörg, DK8DE") in plain, name
        assert "Lamspringe" in plain, name
        assert "https://df6ax.de/fmnetweb/" in plain, name
        assert "Version " + fmnetweb.__version__ in plain, name
        assert "Lizenz und Autor" in plain, name
        assert LICENSE_SHORT in plain, name
        assert HAM_NOTE in plain, name
        assert "https://github.com/sm0svx/svxlink" in plain, name


def test_pdf_source_html():
    import importlib.util
    spec = importlib.util.spec_from_file_location("make_pdf", ROOT / "tools/make-pdf.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    doc = mod.build_html((ROOT / "docs/anleitung.html").read_text(encoding="utf-8"), "9.9.9")
    assert "<title>FMNetWeb – Installations- und Bedienungsanleitung</title>" in doc
    assert "Version 9.9.9" in doc and '"FMNetWeb 9.9.9 · DF6AX"' in doc
    assert '"Seite " counter(page) " von " counter(pages)' in doc
    assert doc.count('<li><a href="#k') == doc.count("<h2 id=\"k") >= 10
    assert "\U0001F507" not in doc and "[Lautsprecher-Symbol]" in doc
    assert "◀" in doc and "▶" in doc
