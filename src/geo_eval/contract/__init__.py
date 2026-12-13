"""Strict JSON for the built-in contract. All offsets are zero-based bytes."""

import json
import re
from decimal import Decimal
from typing import BinaryIO

from ..validation.diagnostics import Failure

FILE_LIMIT = 32 * 1024**2
TEXT_LIMIT = 1024**2
DEPTH_LIMIT = 64
_SPACE = re.compile(rb"[ \n\r\t]*")
_SPECIAL = re.compile(rb'["\\\x00-\x1f]')
_ESCAPE = re.compile(rb'\\(?:["\\/bfnrt]|u([0-9A-Fa-f]{4}))')
_NUMBER = re.compile(rb"-?(0|[1-9][0-9]*)(?:\.([0-9]+))?(?:[Ee]([+-]?)0*([0-9]+))?")
_NONZERO = re.compile(rb"[1-9]")
_PRECISION = 64
_MAX_EXPONENT = 64
_MIN_ORDER = -64
_MAX_ORDER = 127
_INTEGER_LIMIT = 10**(_MAX_ORDER + 1)
_COEFFICIENT_LIMIT = 10**_PRECISION
# A nonzero Decimal with order a and at most 64 coefficient digits has
# stored exponent q in [a-63, a]. A parsed q also cannot exceed explicit e.
_QUANTA = {q: Decimal(f"1e{q}") for q in range(_MIN_ORDER - _PRECISION + 1, _MAX_EXPONENT + 1)}


def _integer_text(value: int) -> str:
    if not -_INTEGER_LIMIT < value < _INTEGER_LIMIT:
        raise ValueError("Integer magnitude exceeds the contract limit.")
    coefficient = abs(value)
    while coefficient >= _COEFFICIENT_LIMIT:
        coefficient, digit = divmod(coefficient, 10)
        if digit:
            raise ValueError("Integer precision exceeds the contract limit.")
    return str(value)


def canonical_number(value: int | Decimal) -> str:
    """Render D30 numbers exactly, guarding direct calls before expansion."""
    if type(value) is int:
        return _integer_text(value)
    if type(value) is not Decimal:
        raise TypeError("Expected a JSON number.")
    if not value.is_finite():
        raise ValueError("Expected a finite number.")
    if not value:
        return "0"
    order = value.adjusted()
    if not _MIN_ORDER <= order <= _MAX_ORDER:
        raise ValueError("Decimal magnitude exceeds the contract limit.")
    if order >= _PRECISION and value.same_quantum(_QUANTA[0]):
        # With stored exponent zero, the order bound proves at most 128 digits.
        if any(value.as_tuple().digits[_PRECISION:]):
            raise ValueError("Integer precision exceeds the contract limit.")
        return format(value, "f")
    # same_quantum compares exponents without copying a potentially enormous
    # coefficient into an as_tuple() result or rounding it to a context.
    allowed = range(min(order, _MAX_EXPONENT), order - _PRECISION, -1)
    if not any(value.same_quantum(_QUANTA[q]) for q in allowed):
        raise ValueError("Decimal precision or exponent exceeds the contract limit.")
    # At most: sign, '0.', 63 positioning zeros, 64 coefficient digits.
    plain = format(value, "f")
    return plain.rstrip("0").rstrip(".") if "." in plain else plain


def read_json(stream: BinaryIO):
    """Read from an already opened binary stream. Accept short reads."""
    data = bytearray()
    try:
        while len(data) <= FILE_LIMIT:
            block = stream.read(min(65536, FILE_LIMIT + 1 - len(data)))
            if not block:
                break
            data.extend(block)
    except OSError:
        raise Failure("io_error") from None
    return loads(data)


class _Reader:
    def __init__(self, data):
        self.data = data
        self.pos = 0

    def fail(self, code="parse_error", rule=None):
        raise Failure(code, location=f"input@{self.pos}", rule=rule)

    def space(self):
        self.pos = _SPACE.match(self.data, self.pos).end()

    def take(self, token):
        if self.data.startswith(token, self.pos):
            self.pos += len(token)
            return True
        return False

    def text(self):
        # Count decoded UTF-8 bytes before materializing a key or value.
        start = self.pos
        if not self.take(b'"'):
            self.fail()
        plain = self.pos
        remaining = TEXT_LIMIT
        while True:
            match = _SPECIAL.search(self.data, self.pos, self.pos + remaining + 1)
            if not match:
                self.fail("resource_limit" if len(self.data)-self.pos > remaining else "parse_error")
            remaining -= match.start() - self.pos
            self.pos = match.start()
            if self.take(b'"'):
                try:
                    # No escape or control byte occurred in this string.
                    if plain is not None:
                        return self.data[plain:self.pos-1].decode("utf-8")
                    return json.loads(self.data[start:self.pos].decode("utf-8"))
                except ValueError:
                    self.fail()
            plain = None
            escape = _ESCAPE.match(self.data, self.pos)
            if not escape:
                self.fail()
            self.pos = escape.end()
            point = int(escape[1], 16) if escape[1] else 0
            if 0xD800 <= point <= 0xDBFF:
                pair = _ESCAPE.match(self.data, self.pos)
                if not pair or not pair[1] or not 0xDC00 <= int(pair[1], 16) <= 0xDFFF:
                    self.fail()
                self.pos = pair.end()
                remaining -= 4
            elif 0xDC00 <= point <= 0xDFFF:
                self.fail()
            else:
                remaining -= 1 + (point >= 0x80) + (point >= 0x800)
            if remaining < 0:
                self.fail("resource_limit")

    def number(self):
        token = _NUMBER.match(self.data, self.pos)
        if not token or self.data[token.end():token.end()+1] in (b".", b"e", b"E"):
            self.fail()
        start, end = token.span(1)
        if token.start(2) < 0 and token.start(4) < 0:
            # Only plain integers can contain position zeros past digit 64.
            if end - start > _MAX_ORDER + 1 or _NONZERO.search(self.data, start + _PRECISION, end):
                self.fail("invalid_schema", "integer precision or magnitude")
            self.pos = token.end()
            return int(token[0])

        # The regex skips exponent padding. Read at most two remaining
        # digits, without materializing the token or calling int on it.
        exp_start, exp_end = token.span(4)
        if exp_end - exp_start > 2:
            self.fail("invalid_schema", "number exponent")
        explicit = 0
        for i in range(exp_start, exp_end):
            explicit = explicit * 10 + self.data[i] - ord("0")
        if explicit > _MAX_EXPONENT:
            self.fail("invalid_schema", "number exponent")
        if token[3] == b"-":
            explicit = -explicit

        whole = end - start if self.data[start] != ord("0") else 0
        fraction = token.end(2) - token.start(2)
        frac_start = token.start(2)
        if fraction and not whole:
            first = _NONZERO.search(self.data, *token.span(2))
            frac_start = first.start() if first else token.end(2)
        digits = whole + token.end(2) - frac_start
        exponent = explicit - fraction
        order = digits - 1 + exponent
        if digits > _PRECISION or (digits and not _MIN_ORDER <= order <= _MAX_ORDER):
            self.fail("invalid_schema", "number precision or magnitude")
        self.pos = token.end()
        # Build only the significant coefficient, even for long runs of zeros.
        coefficient = token[1] if whole else b""
        if fraction:
            coefficient += self.data[frac_start:token.end(2)]
        sign = "-" if self.data[token.start()] == ord("-") else ""
        return Decimal(f"{sign}{coefficient.decode() or '0'}e{exponent}")

    def value(self, depth):
        self.space()
        head = self.data[self.pos:self.pos+1]
        if head == b'"':
            return self.text()
        if head not in (b"{", b"["):
            for literal, value in ((b"true", True), (b"false", False), (b"null", None)):
                if self.take(literal):
                    return value
            return self.number()
        if depth >= DEPTH_LIMIT:
            self.fail("resource_limit")
        self.pos += 1
        self.space()
        obj = head == b"{"
        result, end = ({}, b"}") if obj else ([], b"]")
        if self.take(end):
            return result
        while True:
            if obj:
                key = self.text()
                self.space()
                if key in result:
                    self.fail(rule="duplicate key")
                if not self.take(b":"):
                    self.fail()
                result[key] = self.value(depth+1)
            else:
                result.append(self.value(depth+1))
            self.space()
            if self.take(end):
                return result
            if not self.take(b","):
                self.fail()
            self.space()


def loads(data: bytes | bytearray):
    if len(data) > FILE_LIMIT:
        raise Failure("resource_limit")
    reader = _Reader(data)
    value = reader.value(0)
    reader.space()
    if reader.pos != len(data):
        reader.fail()
    return value
