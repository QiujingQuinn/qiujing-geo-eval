"""Explicit local format checks. No DNS, requests or implicit format extras."""

import ipaddress
import re
import unicodedata
from datetime import date, datetime, timezone
from urllib.parse import urlsplit

from jsonschema import FormatChecker

_DAY = r"[0-9]{4}-[0-9]{2}-[0-9]{2}"
_HOUR = r"(?:[01][0-9]|2[0-3])"
_STAMP = re.compile(
    rf"{_DAY}T{_HOUR}:[0-5][0-9]:[0-5][0-9]"
    r"(?:\.[0-9]{1,6})?"
    rf"(?:Z|[+-]{_HOUR}:[0-5][0-9])"
)
_LABEL = re.compile(rb"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
# URI components after the IDNA/IP authority. Percent escapes stay literal.
_PATH = re.compile(r"[A-Za-z0-9._~!$&'()*+,;=:@%/-]*")
_QUERY_OR_FRAGMENT = re.compile(r"[A-Za-z0-9._~!$&'()*+,;=:@%/?-]*")
CHECKER = FormatChecker(formats=())


@CHECKER.checks("date", raises=ValueError)
def calendar(value):
    if not isinstance(value, str):
        return True
    return bool(re.fullmatch(_DAY, value) and date.fromisoformat(value))


def utc(value: str) -> datetime:
    if not _STAMP.fullmatch(value) or value.endswith("-00:00"):
        raise ValueError("Invalid timestamp.")
    return datetime.fromisoformat(value).astimezone(timezone.utc)


@CHECKER.checks("date-time", raises=(ValueError, OverflowError))
def timestamp(value):
    return not isinstance(value, str) or bool(utc(value))


def _host(host):
    if not host or len(host) > 254:
        return False
    # IDNA round-trip checks A-labels too, including inputs already in ASCII.
    name = host.encode("idna").lower().removesuffix(b".")
    if not name or len(name) > 253:
        return False
    if re.fullmatch(rb"[0-9.]+", name):
        ipaddress.IPv4Address(name.decode("ascii"))
        return True
    for label in name.split(b"."):
        if not _LABEL.fullmatch(label) or label.decode("idna").encode("idna").lower() != label:
            return False
    return True


@CHECKER.checks("uri", raises=(ValueError, UnicodeError))
def http_uri(value):
    if not isinstance(value, str):
        return True
    if not value.startswith(("http://", "https://")):
        return False
    # Check before urlsplit, which can silently discard whitespace and controls.
    if any(c.isspace() or unicodedata.category(c) in {"Cc", "Cf"} for c in value):
        return False
    if re.search(r"%(?![0-9A-Fa-f]{2})", value):
        return False
    parts = urlsplit(value)
    authority = parts.netloc
    if not authority or "@" in authority or "%" in authority:
        return False
    if authority.startswith("["):
        literal, sep, rest = authority[1:].partition("]")
        if not sep or not literal or (rest and not rest.startswith(":")):
            return False
        ipaddress.IPv6Address(literal)
    else:
        name, sep, suffix = authority.partition(":")
        if not _host(name):
            return False
        rest = sep + suffix
    if rest:
        port = rest[1:]
        if not re.fullmatch(r"[0-9]+", port) or not 1 <= parts.port <= 65535:
            return False
    return bool(_PATH.fullmatch(parts.path)
                and _QUERY_OR_FRAGMENT.fullmatch(parts.query)
                and _QUERY_OR_FRAGMENT.fullmatch(parts.fragment))
