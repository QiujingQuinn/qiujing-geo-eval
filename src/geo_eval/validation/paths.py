"""Portable component rules shared by plan references and the local resolver."""

import re
import unicodedata

from .diagnostics import Failure


def fold(value):
    return unicodedata.normalize("NFC", value.casefold())


def component(name):
    stem = name.partition(".")[0].rstrip(" ").upper()
    if (not name or name.endswith((" ", ".")) or re.search(r'[<>:"/\\|?*\x00-\x1f]', name)
            or re.fullmatch(r"CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|(?:COM|LPT)[0-9¹²³]", stem)
            or any(unicodedata.category(c) == "Cs" for c in name)):
        raise Failure("unsafe_path")
    return name


def relative(name):
    return tuple(component(part) for part in name.split("/"))
