# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Frank, DF6AX (https://df6ax.de)
from __future__ import annotations

import os

# Vor dem ersten Import von aiohttp: Dateien nicht mit loop.sendfile() ausliefern.
# Über TLS bricht das in asyncio gelegentlich die Verbindung ab. Dann fehlte dem
# Browser meist skin.css, und die Seite erschien ohne die Farben des Skins.
os.environ.setdefault("AIOHTTP_NOSENDFILE", "1")

__version__ = "2.4.0"
__author__ = "Frank, DF6AX"
__url__ = "https://df6ax.de"
__license__ = "GPL-2.0-or-later"
__copyright__ = "Copyright (C) 2026 Frank, DF6AX (https://df6ax.de)"
