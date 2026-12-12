"""Independent synthetic JSON and byte boundaries."""

import io
import unittest
from decimal import Decimal, Inexact, Rounded, localcontext
from unittest.mock import patch

from geo_eval.contract import canonical_number, loads, read_json
from geo_eval.validation.diagnostics import Failure

MIB = 1024 * 1024


class StrictJSON(unittest.TestCase):
    def reject(self, data, code="parse_error", exit_code=2):
        with self.assertRaises(Failure) as caught:
            loads(data)
        self.assertEqual((caught.exception.code, caught.exception.exit_code), (code, exit_code))

    def test_syntax(self):
        for data in [b"", b" ", b"01", b"+1", b"1.", b".5", b"1e", b"[1,]", b"[",
                     b'{"x":}', b'{"k":1,}', b"false true", b'"\n"', b'"\\x"', b'"\x00"']:
            with self.subTest(data=data):
                self.reject(data)

    def test_duplicates(self):
        for data in [b'{"a":1,"a":2}', br'[{"a":1,"\u0061":3}]',
                     '{"中":1,"\\u4e2d":2}'.encode()]:
            self.reject(data)
        with self.assertRaises(Failure) as caught:
            loads(b'{"HIDDEN":0,"HIDDEN":1}')
        self.assertIn("duplicate", str(caught.exception))
        self.assertNotIn("HIDDEN", str(caught.exception))

    def test_regression_escaped_depth(self):
        # Syntax characters inside strings cannot change nesting depth.
        token = br'"\\\"' + b'['*100 + b'"'
        self.assertEqual(loads(token), '\\"' + '['*100)
        pair = br"\ud83d\udeb2" * (MIB//4)
        self.assertEqual(loads(b'"'+pair+b'"'), "🚲"*(MIB//4))
        self.reject(b'"'+pair+b'x"', "resource_limit", 5)

    def test_nonfinite(self):
        for data in [b"NaN", b"[Infinity]", b'{"x":-Infinity}']:
            self.reject(data)
        self.assertEqual(loads(b'"Infinity"'), "Infinity")

    def test_unicode(self):
        data = ' \n["中🚲","\\u4e2d\\ud83d\\udeb2","é","é","\\t\\\\\\""]\r'
        self.assertEqual(loads(data.encode()), ["中🚲", "中🚲", "e\u0301", "é", '\t\\"'])

    def test_bad_unicode_and_bom(self):
        for data in [b"\xef\xbb\xbf{}", b'"\xff"', b'"\xed\xa0\x80"', br'"\ud800"',
                     br'{"\udc00":0}', br'"\ud800\u0041"', br'"\u00xz"', b'"\xc0\x80"']:
            self.reject(data)

    def test_exact_types(self):
        a, b, c, d, e = loads(b'[1,1.00,true,"1",null]')
        self.assertEqual([type(x) for x in (a, b, c, d, e)],
                         [int, Decimal, bool, str, type(None)])
        self.assertEqual(a, b)
        with self.assertRaises(TypeError):
            canonical_number(c)

    def test_plain_numbers(self):
        for token, expected in [("-0", "0"), ("-0.00", "0"), ("1.2300", "1.23"),
                                ("1e+64", "1" + "0"*64), ("1e-64", "0." + "0"*63 + "1"),
                                ("-1.2E03", "-1200"), ("10.0100", "10.01")]:
            self.assertEqual(canonical_number(loads(token.encode())), expected)
        with self.assertRaises(ValueError):
            canonical_number(Decimal("Infinity"))

    def test_numeric_roundtrip(self):
        for token in ["1e00064", "-0.00070e+04", "0.00e-02", "-342.0590E-64",
                      "0.000007", "9"*64+"e64", "0.0" + "1"*64]:
            parsed = read_json(io.BytesIO(token.encode()))
            self.assertEqual(parsed.as_tuple(), Decimal(token).as_tuple())

    def test_exact_expansion(self):
        # Exact numeric oracle independent of the input admission policy.
        for token, plain in [
            ("1e00064", "1"+"0"*64), ("1e64", "1"+"0"*64),
            ("9"*64+"e64", "9"*64+"0"*64), ("1e-64", "0."+"0"*63+"1"),
            ("9"*64+"e-64", "0."+"9"*64),
        ]:
            with self.subTest(token=token), localcontext() as ctx:
                ctx.prec = 2
                number = loads(token.encode())
                self.assertEqual(canonical_number(number), plain)
                self.assertEqual(Decimal(plain), number)
                self.assertEqual(canonical_number(Decimal(plain)), plain)

    def test_equivalent_number_bytes(self):
        for tokens, expected in [
            (["-0", "-0.00", "-0e-64", "0E+64"], "0"),
            (["1", "1.0", "10e-1", "0.01e2", "1."+"0"*63], "1"),
            (["1e-64", "0."+"0"*63+"1", "0.1e-63"], "0."+"0"*63+"1"),
            (["1e64", "1e00064", "10.00e63", "100e62"],
             "1"+"0"*64),
        ]:
            self.assertEqual({canonical_number(loads(t.encode())).encode() for t in tokens},
                             {expected.encode()})

    def test_plain_reparse(self):
        for raw in [b"1e-64", b"9"*64+b"e-64", b"-0.00e64", b"1e63", b"0.00042e3"]:
            value = loads(raw)
            plain = canonical_number(value)
            again = loads(plain.encode())
            self.assertEqual(again, value)
            self.assertEqual(canonical_number(again), plain)

    def test_zero_runs(self):
        self.reject(b"1."+b"0"*100000, "invalid_schema", 3)
        self.reject(b"1e"+b"0"*100000+b"65", "invalid_schema", 3)
        self.assertEqual(canonical_number(loads(b"-0."+b"0"*1000)), "0")
        # Long fractional padding offset by an exponent still denotes 1e-38.
        n = loads(b"0."+b"0"*101+b"1e64")
        self.assertEqual(n, Decimal("1e-38"))
        self.assertEqual(canonical_number(n), "0."+"0"*37+"1")

    def test_early_limits(self):
        from unittest.mock import patch
        with patch("json.loads", side_effect=AssertionError):
            self.reject(b'"'+b"a"*(MIB+1)+b'"', "resource_limit", 5)
        with patch("geo_eval.contract.Decimal", side_effect=AssertionError):
            self.reject(b"1e"+b"9"*100000, "invalid_schema", 3)
        self.reject(b'{"a":1,"a":'+b'['*1000)

    def test_precision_64(self):
        with localcontext() as context:
            context.prec = 5
            for token in ["9"*64, "0.00" + "3"*64, "1." + "7"*63]:
                n = loads(token.encode())
                self.assertEqual(n, Decimal(token))
                self.assertEqual(canonical_number(n), token)

    def test_precision_overflow(self):
        for token in ["9"*65, "1." + "0"*64, "1e65", "0e-65", "-7E+065", "1e" + "9"*5000]:
            self.reject(token.encode(), "invalid_schema", 3)

    def assert_roundtrip(self, raw, expected):
        number = loads(raw)
        self.assertEqual(number, Decimal(raw.decode()), raw)
        canonical = canonical_number(number).encode("ascii")
        self.assertEqual(canonical, expected, raw)
        self.assertLessEqual(len(canonical), 130)
        again = loads(canonical)
        self.assertEqual(again, number, raw)
        self.assertEqual(canonical_number(again).encode("ascii"), canonical, raw)
        return len(canonical)

    def test_d30_reproductions(self):
        for raw in [b"1e64", b"1e00064", b"10e63", b"1"+b"0"*64]:
            self.assert_roundtrip(raw, b"1"+b"0"*64)
        self.assert_roundtrip(b"9"*64+b"e64", b"9"*64+b"0"*64)
        self.assert_roundtrip(b"1e-64", b"0."+b"0"*63+b"1")
        longest = b"-0."+b"0"*63+b"9"*64
        self.assertEqual(self.assert_roundtrip(longest, longest), 130)

    def test_d30_shifted_integers(self):
        for sign in [b"", b"-"]:
            for shift in range(1, 65):
                prefix = sign + b"12345678"*8
                plain = prefix + b"0"*shift
                self.assertIs(type(loads(plain)), int)
                self.assert_roundtrip(plain, plain)
                self.assert_roundtrip(prefix+b"e"+str(shift).encode(), plain)
                for bad in [plain[:-1]+b"1", prefix+b"1"+b"0"*(shift-1),
                            plain+b".0", plain+b"e0"]:
                    self.reject(bad, "invalid_schema", 3)
            self.reject(sign+b"1"+b"0"*128, "invalid_schema", 3)
            self.reject(sign+b"9"*65, "invalid_schema", 3)

    def test_d30_magnitude(self):
        for raw in [b"0.1e-64", b"-0."+b"0"*64+b"1", b"0."+b"0"*101+b"1",
                    b"0."+b"0"*128+b"9e64", b"1e-65"]:
            self.reject(raw, "invalid_schema", 3)
        self.assert_roundtrip(b"0."+b"0"*127+b"1e64", b"0."+b"0"*63+b"1")
        self.assert_roundtrip(b"0."+b"0"*101+b"1e64", b"0."+b"0"*37+b"1")

    def test_d30_zero_and_padding(self):
        pad = b"0"*100000
        for zero in [b"0", b"-0", b"-0.0e64", b"0E-64", b"-0."+pad+b"e-"+pad+b"64"]:
            self.assertEqual(canonical_number(loads(zero)), "0")
        for bad in [b"0e65", b"0e-"+pad+b"65", b"-0.00E+65"]:
            self.reject(bad, "invalid_schema", 3)
        self.assert_roundtrip(b"1e+"+pad+b"64", b"1"+b"0"*64)
        self.assert_roundtrip(b"1."+b"0"*63, b"1")
        self.reject(b"1."+b"0"*64, "invalid_schema", 3)

    def test_d30_before_conversion(self):
        with patch("geo_eval.contract.int", create=True, side_effect=AssertionError), \
             patch("geo_eval.contract.Decimal", side_effect=AssertionError):
            for raw in [b"9"*65, b"1"+b"0"*128, b"7"*MIB, b"0."+b"0"*MIB+b"1",
                        b"1e"+b"9"*MIB, b"1."+b"0"*MIB, b"-0.1e-64", b"0e65"]:
                self.reject(raw, "invalid_schema", 3)

    def test_d30_direct_format_guard(self):
        invalid = [10**10000, -(10**128), 10**64+1, Decimal("1e999999999"),
                   Decimal("-1e-999999999"), Decimal("1."+"9"*10000),
                   Decimal("9"*65), Decimal("NaN"), Decimal("-Infinity")]
        with patch("geo_eval.contract.format", create=True, side_effect=AssertionError), \
             patch("geo_eval.contract.str", create=True, side_effect=AssertionError):
            for number in invalid:
                with self.assertRaises(ValueError):
                    canonical_number(number)
        for other in [False, True, "1", 1.0, None]:
            with self.assertRaises(TypeError):
                canonical_number(other)

    def test_d30_context_and_types(self):
        with localcontext() as ctx:
            ctx.prec, ctx.Emin, ctx.Emax = 1, -1, 1
            ctx.traps[Inexact] = ctx.traps[Rounded] = True
            for raw in [b"-1e64", b"-10e63", b"-1.00e64", b"-1"+b"0"*64]:
                self.assert_roundtrip(raw, b"-1"+b"0"*64)
            self.assert_roundtrip(b"-342.0590E-64", b"-0."+b"0"*61+b"342059")
            numbers = loads(b'[1e64,1.0,1,true,"1"]')
            self.assertEqual(list(map(type, numbers)), [Decimal, Decimal, int, bool, str])

    def test_d30_diagnostics(self):
        from geo_eval.validation import check
        for raw, code, status in [(b"0.1e-64", "invalid_schema", 3),
                                  (b"9"*65, "invalid_schema", 3),
                                  (b"1e+", "parse_error", 2)]:
            result = check(b'{"start":'+raw+b',"end":1,"quote":"x"}', "Span")
            self.assertEqual((result.diagnostics[0].code, result.exit_code), (code, status))
            self.assertEqual(result.diagnostics[0].input_location, "input@9")

    def test_d30_product_grid(self):
        # Expected decimal point positions follow directly from the three
        # input families. No production parsing or formatting in the oracle.
        accepted = rejected = longest = 0
        for sign in [b"", b"-"]:
            for d in range(1, 65):
                for mantissa, digits, point in [
                    (b"9"*d, b"9"*d, d),
                    (b"1"+b"0"*(d-1), b"1", d),
                    (b"0."+b"0"*63+b"7"*d, b"7"*d, -63),
                ]:
                    for exponent in range(-64, 65):
                        raw = sign+mantissa+b"e"+str(exponent).encode()
                        if point == -63 and exponent < 0:
                            self.reject(raw, "invalid_schema", 3)
                            rejected += 1
                            continue
                        pos = point + exponent
                        if pos <= 0:
                            plain = b"0."+b"0"*(-pos)+digits
                        elif pos >= len(digits):
                            plain = digits+b"0"*(pos-len(digits))
                        else:
                            plain = digits[:pos]+b"."+digits[pos:]
                        longest = max(longest, self.assert_roundtrip(raw, sign+plain))
                        accepted += 1
        self.assertEqual((accepted, rejected, longest), (41344, 8192, 130))

    def test_depth(self):
        self.assertIsInstance(loads(b'{"a":['*32 + b'0' + b']}'*32), dict)
        self.reject(b'['*65 + b']'*65, "resource_limit", 5)
        self.reject(b'['*100000, "resource_limit", 5)

    def test_scalar_bytes(self):
        for body in [b"a"*MIB, "🚲".encode()*(MIB//4), br"\u0061"*MIB]:
            self.assertEqual(len(loads(b'"'+body+b'"').encode()), MIB)
            self.reject(b'{"'+body+b'x":1}', "resource_limit", 5)
        self.reject(b'"'+b'a'*(MIB+1), "resource_limit", 5)

    def test_file_bytes(self):
        data = b"0" + b" "*(32*MIB-1)
        self.assertEqual(read_json(io.BytesIO(data)), 0)
        self.reject(data+b"x", "resource_limit", 5)
        stream = io.BytesIO(data+b"xx")
        with self.assertRaises(Failure) as caught:
            read_json(stream)
        self.assertEqual(caught.exception.exit_code, 5)
        self.assertEqual(stream.tell(), 32*MIB+1)

    def test_io(self):
        class Broken:
            def read(self, size):
                raise PermissionError("PRIVATE")

        with self.assertRaises(Failure) as caught:
            read_json(Broken())
        self.assertEqual(caught.exception.code, "io_error")
        self.assertEqual(caught.exception.exit_code, 5)
        self.assertNotIn("PRIVATE", str(caught.exception))
