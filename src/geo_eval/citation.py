"""Displayed citation audit. No URL retrieval or support inference."""

from collections import defaultdict
from fractions import Fraction
from urllib.parse import urlsplit

from .metrics.core import Tally, binary, rounded


def matches(citation, target):
    """Both URLs, if present, have already passed the contract URI checker."""
    urls = [citation["displayed_url"]]
    if target["redirect_policy"] == "displayed_or_recorded_final" and citation["final_url"]:
        urls.append(citation["final_url"])
    for url in filter(None, urls):
        if url in target["exact_urls"]:
            return "yes"
        host = urlsplit(url).hostname.encode("idna").decode().lower().removesuffix(".")
        for name in target["exact_hosts"]:
            name = name.removesuffix(".")
            if host == name or (target["match_policy"] == "host_and_subdomains_or_url"
                                and host.endswith("." + name)):
                return "yes"
    return "no" if urls[0] else "unknown"


def _presence(out, s, target, cir, tsr):
    displayed = set()
    hits = set()
    for c in s.citations:
        cid = c["citation_id"]
        label = c["display_status"]
        displayed.add(label)
        out.detail(cir.name, "citation", cid, label)
        if target:
            match = matches(c, target) if label == "displayed" else "unknown"
            hits.add(match)
            out.detail(tsr.name, "citation", cid, match)
            if match == "unknown":
                out.issue(tsr.name, "citation", cid, "target_unknown")
    label = "yes" if "displayed" in displayed else "unknown" if displayed else "no"
    cir.add("run", s.rid, label, binary(label))
    if target:
        label = "yes" if "yes" in hits else "unknown" if "unknown" in hits else "no"
        tsr.add("run", s.rid, label, binary(label))


def _support(out, s, csr, cur, ecc):
    evidence = defaultdict(set)
    for edge in s.edges:
        label = edge["relation_label"]
        evidence[edge["claim_instance_id"]].add(label)
        key = "claim_evidence_link", edge["link_id"]
        if label == "unknown":
            csr.omit(*key, "unknown_support", label=label)
        else:
            csr.add(*key, label, int(label == "supports"))
        if label != "supports":
            out.issue(csr.name, *key, "unknown_support" if label == "unknown" else label)
        cur.add(*key, label, int(label == "unknown"))
    joints = defaultdict(set)
    for joint in s.joints:
        joints[joint["claim_instance_id"]].add(joint["state"])
        out.issue(ecc.name, "joint_support", joint["joint_id"],
                  "joint_" + joint["state"], "info")
    for fact in s.facts:
        fid = fact["claim_instance_id"]
        required = fact["requires_evidence"]
        if required != "yes":
            ecc.omit("claim_instance", fid, "requires_" + required, required == "unknown")
            continue
        edges = evidence[fid]
        if not edges:
            out.issue(ecc.name, "claim_instance", fid, "no_displayed_attribution")
        if "supports" in edges or "sufficient" in joints[fid]:
            label = "supported"
        elif "unknown" in edges or "unknown" in joints[fid]:
            label = "unknown"
        else:
            label = "insufficient" if edges else "unattributed"
        ecc.add("claim_instance", fid, label, binary(label, "supported"))


def quality(out, support, coverage):
    name = "citation.quality_summary"
    for r in (support, coverage):
        out.detail(name, "group", r["metric_id"], r["status"], value=r["value"])
    if support["value"] is None or coverage["value"] is None:
        status = "unknown" if "unknown" in (support["status"], coverage["status"]) else "not_applicable"
        return out.finish(name, status, reasons=["component_unavailable"])
    a, b = (Fraction(r["numerator"], r["denominator"]) for r in (support, coverage))
    q = 2*a*b/(a+b) if a+b else Fraction()
    return out.finish(name, "confirmed_only", rounded(q), n=q.numerator, d=q.denominator)


def audit(out, view, valid):
    cir, tsr, csr, cur, ecc = [Tally(out, "citation." + key) for key in (
        "presence_rate", "target_source_rate", "support_rate", "unknown_rate", "evidence_coverage")]
    for s in valid:
        target = view.targets.get(s.slot["target_source_set_id"])
        if not target or not (target["exact_hosts"] or target["exact_urls"]):
            target = None
            tsr.omit("run", s.rid, "no_target_set")
        observable = s.run["citation_observable"]
        for c in s.citations:
            if c["display_status"] == "uncertain":
                out.issue(cir.name, "citation", c["citation_id"], "uncertain_display")
            src = view.sources.get((c["evidence_id"], c["evidence_version"]))
            if not src or src["available"] != "yes" or src["access_scope"] == "unknown":
                out.issue(csr.name, "citation", c["citation_id"], "source_unavailable")
        if s.annotation["citation_audit_complete"] != "yes":
            out.issue(ecc.name, "run", s.rid, "audit_incomplete")
        if observable != "yes" or s.run["capture_complete"] != "yes":
            reason = "unobservable" if observable == "no" else "observation_incomplete"
            for t in (cir, csr, cur, ecc, tsr) if target else (cir, csr, cur, ecc):
                t.omit("run", s.rid, reason, observable != "no")
            out.issue(cir.name, "run", s.rid, reason)
            continue
        _presence(out, s, target, cir, tsr)
        if s.annotation["claim_inventory_complete"] != "yes":
            out.issue(ecc.name, "run", s.rid, "inventory_incomplete")
        if s.annotation["citation_audit_complete"] != "yes":
            for t in (csr, cur):
                t.omit("run", s.rid, "audit_incomplete", True)
        if (s.annotation["citation_audit_complete"] != "yes"
                or s.annotation["claim_inventory_complete"] != "yes"):
            ecc.omit("run", s.rid, "evidence_inventory_incomplete", True)
        _support(out, s, csr, cur, ecc)
    cir.emit()
    tsr.emit()
    cur.emit()
    quality(out, csr.emit(), ecc.emit("confirmed"))
