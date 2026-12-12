import json
import unittest
from datetime import datetime, timezone

from geo_eval.contract import loads
from geo_eval.validation import check
from geo_eval.validation.formats import utc


def mapping(day="2000-02-29", moment="2000-02-29T00:00:00+08:00"):
    return json.dumps(dict(
        source_matrix_version="0.1.0", source_sha256="b"*64, source_scope="synthetic",
        license_note="CC0", evidence_kind="synthetic", date_basis="test",
        day_boundaries=[dict(day=day, local_midnight=moment)], entity_map=[]
    )).encode()


def targets(url):
    return json.dumps(dict(
        set_id="web", exact_hosts=[], exact_urls=[url], match_policy="exact_host_or_url",
        redirect_policy="displayed_only", uncertainty_reasons={}
    )).encode()


class Formats(unittest.TestCase):
    def test_leap_year(self):
        self.assertEqual(check(mapping(), "ClaimMatrixMapping").exit_code, 0)
        for day in ["1900-02-29", "0000-01-01", "2026-04-31", "2026-13-01",
                    "2025-2-01", "２０２４-01-01", "2024-01-02\n"]:
            with self.subTest(day=day):
                self.assertEqual(check(mapping(day), "ClaimMatrixMapping").exit_code, 3)

    def test_compare_and_preserve(self):
        s = "2000-02-29T00:00:00.123456+08:00"
        raw = mapping(moment=s)
        self.assertEqual(check(raw, "ClaimMatrixMapping").exit_code, 0)
        self.assertEqual(loads(raw)["day_boundaries"][0]["local_midnight"], s)
        self.assertEqual(utc(s), datetime(2000, 2, 28, 16, 0, 0, 123456, timezone.utc))
        self.assertEqual(utc(s), utc("2000-02-28T16:00:00.123456Z"))
        for t in ["23:59:59.9-03:30", "00:00:00+00:00", "00:00:00Z"]:
            self.assertEqual(check(mapping(moment="2000-02-29T"+t), "ClaimMatrixMapping").exit_code, 0)

    def test_bad_clock(self):
        bad = ["2000-02-29T"+t for t in [
            "24:00:00Z", "23:60:00Z", "23:59:60Z", "00:00:00.1234567Z",
            "00:00:00", "00:00:00-00:00", "00:00:00+24:00", "00:00:00+00:60",
            "00:00:00.1z", "00:00:00Z\n", "00:00Z"]]
        for s in bad + ["2000-02-29 00:00:00Z", "2023-02-29T00:00:00Z",
                        "0001-01-01T00:00:00+00:01", "9999-12-31T23:59:59-00:01"]:
            with self.subTest(moment=s):
                self.assertEqual(check(mapping(moment=s), "ClaimMatrixMapping").exit_code, 3)

    def test_http(self):
        for url in ["https://例子.测试:443/a%20b?q=1#f", "http://xn--fsqu00a.test",
                    "http://127.0.0.1:65535", "https://[2001:db8::1]:80/a"]:
            with self.subTest(url=url):
                self.assertEqual(check(targets(url), "TargetSourceSet").exit_code, 0)

    def test_uri_component_boundaries(self):
        for suffix in ["/%5B%5d", "/%25/%2F", "/%5B%E4%B8%AD%5D", "/a:b@c!$&'()*+,;=~_-.",
                       "/?q=a/b?c#d?e/f", "/?q=%5B1%5D#%23"]:
            with self.subTest(suffix=suffix):
                for host in ["例子.测试", "[2001:db8::1]"]:
                    self.assertEqual(check(targets("https://"+host+suffix), "TargetSourceSet").exit_code, 0)
        for suffix in ["/[", "/]", "/\\", "/中", "/%", "/%5", "/%5X", "/%%00",
                       "/?a[b]=2", "/#a]", "/#%q1", "/#a#b", "/a\nb"]:
            with self.subTest(suffix=suffix):
                self.assertEqual(check(targets("https://host"+suffix), "TargetSourceSet").exit_code, 3)

    def test_bad_uri(self):
        for url in ["ftp://test", "https:///p", "https://", "https://me:p@host",
                    "http://@host", "https://host:65536", "https://host:", "http://host:-1",
                    "http://host:xy", "http://host:0", "https://host:１２", "http://-x.test",
                    "http://x_.test", "http://.test", "http://x..test", "https://u\\@x",
                    "https://host/a b", "https://host/a%xx", "https://host/\n",
                    "https://host/\x7f", "https://host/\x80", "https://hos\tt",
                    "https://xn--abc.test", "https://"+"a"*64+".test", "https://[::1]x",
                    "http://999.0.0.1", "http://[bad]", "http://[::1%25eth0]"]:
            with self.subTest(url=url):
                self.assertEqual(check(targets(url), "TargetSourceSet").exit_code, 3)
