"""Read-only Claim Matrix 0.1.0 interchange checks. No governance decisions."""

from decimal import Decimal

from .contract import loads
from .exchange import require
from .validation.formats import CHECKER

TABLES = ("claims", "evidence", "claim_evidence", "approved_sets", "conflicts", "publications")
DAYS = {"valid_from", "valid_to_exclusive"}
CORE = {"entity", "predicate", "unit", "value", "interval"}
SCOPE = {"market", "channel_scope"}


def _text(value, blank=False):
    require(isinstance(value, str) and (blank or value.strip()))
    require(len(value) <= 10000, "resource_limit")


def _date(value):
    require(isinstance(value, str) and CHECKER.conforms(value, "date"))


def _interval(row):
    for name in DAYS:
        _date(row[name])
    require(row["valid_from"] < row["valid_to_exclusive"])


def _scalar(value):
    if isinstance(value, str):
        _text(value)
    elif type(value) is int:
        require(abs(value) < 2**53)
    else:
        require(type(value) in (bool, Decimal))


def _array(values):
    require(isinstance(values, list))
    require(len(values) <= 5000, "resource_limit")


def _names(values):
    _array(values)
    for text in values:
        _text(text)
    require(len(values) == len(set(values)), "duplicate_key")
    return set(values)


def _row(row, strings, other="", flags="", versions="version"):
    require(isinstance(row, dict) and set(row) == set(
        " ".join([strings, other, flags, versions]).split()))
    for name in strings.split():
        _text(row[name])
    for name in flags.split():
        require(type(row[name]) is bool)
    for name in versions.split():
        require(type(row[name]) is int and 0 < row[name] < 2**31)


def _insert(keys, key):
    require(key not in keys, "duplicate_key")
    keys.add(key)


def snapshot(raw):
    require(len(raw) <= 4 * 1024**2, "resource_limit")
    data = loads(raw)
    require(isinstance(data, dict) and set(data) == {
        *TABLES, "schema_version", "nature", "as_of", "single_value_predicates"})
    require(type(data["schema_version"]) is int and data["schema_version"] == 1)
    _text(data["nature"])
    _date(data["as_of"])
    _names(data["single_value_predicates"])
    for table in TABLES:
        _array(data[table])
    claims, evidence, occurrences, links = set(), set(), set(), set()
    for row in data["claims"]:
        _row(row, "claim_id entity_id predicate unit owner status publication_status",
             "value qualifiers required_parts next_review_at", "disclosable")
        _insert(claims, (row["claim_id"], row["version"]))
        require(row["status"] in {"verified", "unknown", "draft", "rejected", "superseded"})
        require(row["publication_status"] in {"approved", "draft", "blocked"})
        _date(row["next_review_at"])
        _scalar(row["value"])
        q = row["qualifiers"]
        require(isinstance(q, dict) and DAYS | SCOPE <= q.keys() and not CORE.intersection(q))
        _interval(q)
        for name, value in q.items():
            _text(name)
            if name in SCOPE:
                _text(value)
            _scalar(value)
        require(CORE | (q.keys() - DAYS) <= _names(row["required_parts"]) <= CORE | q.keys())

    for row in data["evidence"]:
        _row(row, "evidence_id evidence_key origin_group access_scope",
             "valid_from valid_to_exclusive locator", "available")
        _insert(evidence, row["evidence_id"])
        _insert(occurrences, (row["evidence_key"], row["version"]))
        _text(row["locator"], blank=True)
        require(row["access_scope"] in {"public", "internal", "restricted"})
        _interval(row)

    for name in TABLES[2:]:
        seen = set()
        for row in data[name]:
            require(isinstance(row, dict))
            if name == "claim_evidence":
                _row(row, "claim_id evidence_id support_status", "covers", "reviewed scope_match")
                require(row["support_status"] in {"supports", "partial", "refutes", "unknown"})
                require(row["evidence_id"] in evidence, "dangling_ref")
                _names(row["covers"])
                extra = (row["evidence_id"],)
            elif name == "approved_sets":
                _row(row, "claim_id", "evidence_ids", "jointly_sufficient")
                extra = tuple(sorted(_names(row["evidence_ids"])))
                require(extra)
            elif name == "conflicts":
                _row(row, "claim_id state")
                require(row["state"] in {"open", "resolved"})
                extra = ()
            else:
                _row(row, "claim_id content_id channel_id", versions="version content_version")
                extra = (row["content_id"], row["content_version"], row["channel_id"])
            key = (row["claim_id"], row["version"])
            require(key in claims, "dangling_ref")
            if name == "approved_sets":
                require(all((*key, e) in links for e in extra), "dangling_ref")
            _insert(seen, (*key, *extra))
        if name == "claim_evidence":
            links = seen
    return data
