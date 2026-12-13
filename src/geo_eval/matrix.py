"""Private snapshot exchange. Preserve input bytes even when a candidate is pending."""

from datetime import datetime
import re

from .contract import loads
from .exchange import checked, digest, document, explain, pending, require
from .matrix_contract import snapshot
from .planner import encode
from .validation.formats import utc

INPUT = "provenance/cm-input.json"
MAPPING = "provenance/cm-mapping.json"
LAYOUT = {"sidecar.json", INPUT, MAPPING}


def boundaries(config):
    times = {}
    for item in config["day_boundaries"]:
        day, stamp = item["day"], item["local_midnight"]
        local = datetime.fromisoformat(stamp)
        require(day not in times, "duplicate_key")
        require(local.date().isoformat() == day and not any(
            (local.hour, local.minute, local.second, local.microsecond)), "invalid_state")
        times[day] = stamp
    ordered = [utc(times[day]) for day in sorted(times)]
    require(all(a < b for a, b in zip(ordered, ordered[1:])), "invalid_state")
    # Offsets and DST rules are human declarations. Never resolve a zone here.
    basis = config["date_basis"].strip().casefold()
    if not basis or re.search(r"\b(unknown|pending|unconfirmed|unspecified|uncertain|tbd|n/a)\b"
                              r"|未知|待定|待确认|未确认", basis):
        return {}
    return times


def sidecar(raw, mapping):
    config = checked("ClaimMatrixMapping", loads(mapping))
    require(config["source_sha256"] == digest(raw), "integrity_error")
    data = snapshot(raw)
    synthetic = config["evidence_kind"] == "synthetic"
    require(synthetic == (config["source_scope"] == "synthetic") and config["license_note"].strip(),
            "invalid_scope")
    scope = "synthetic" if synthetic else "restricted"
    days = boundaries(config)
    entities, targets = {}, set()
    for pair in config["entity_map"]:
        name = pair["source_entity_id"]
        target = pair["entity_id"], pair["entity_version"]
        require(name.strip() and name not in entities and target not in targets, "conflict")
        entities[name] = target
        targets.add(target)

    identity, gold, sources, todo = [], [], [], []
    assigned = {}

    def bind(kind, code, name, number=None):
        key = encode([name, number]) if kind == "gold" else name.encode()
        label = "CM." + code + "." + digest(key)
        require(assigned.setdefault(label, key) == key, "conflict")
        version = f"{number}.0.0" if number is not None else None
        identity.append(dict(object_type=kind, source_id=name, source_version=number,
                             target_id=label, target_version=version))
        return label

    def period(row, kind, label):
        start = days.get(row["valid_from"])
        end = days.get(row["valid_to_exclusive"])
        if not start or not end:
            pending(todo, kind, label, "day_boundaries",
                    "Confirm both local midnights and offset basis.", MAPPING)
            return None, None
        return start, end

    for row in data["claims"]:
        name, n = row["claim_id"], row["version"]
        claim = bind("claim", "C", name, n)
        gid = bind("gold", "G", name, n)
        q = row["qualifiers"]
        start, end = period(q, "Gold", gid)
        if row["entity_id"] not in entities:
            pending(todo, "Gold", gid, "entity_id", "No confirmed entity mapping.", MAPPING)
            continue
        entity, version = entities[row["entity_id"]]
        pending(todo, "Gold", gid, "validity_state",
                "Review scope, conflicts and evidence independently.", INPUT)
        item = dict(gold_snapshot_id=gid, claim_id=claim, claim_version=f"{n}.0.0",
                    entity_id=entity, entity_version=version, predicate=row["predicate"],
                    value=row["value"], unit=row["unit"], qualifiers=encode(q).decode(),
                    market=q["market"], channel_scope=q["channel_scope"], valid_from=start,
                    valid_to=end, validity_state="unknown", source_claim_version_original=n,
                    source_matrix_version=config["source_matrix_version"], provenance_ref=INPUT)
        gold.append(explain(item, "validity_state", reason="Pending local scope and evidence review."))

    groups = {}
    for row in data["evidence"]:
        n = row["version"]
        eid = bind("evidence", "E", row["evidence_id"], n)
        group = row["origin_group"]
        if group not in groups:
            groups[group] = bind("origin_group", "O", group)
        period(row, "Source", eid)
        pending(todo, "Source", eid, "raw_path", "No independently verified source artifact.", INPUT)
        access = "public" if row["access_scope"] == "public" else "restricted"
        item = dict(evidence_id=eid, evidence_version=f"{n}.0.0", source_version_original=n,
                    provenance_ref=INPUT, source_type="Claim Matrix upstream snapshot",
                    license_note=config["license_note"], locator=row["locator"] or None,
                    origin_group=groups[group], access_scope="synthetic" if synthetic else access,
                    available="unknown" if row["available"] else "no", disclosure_scope=scope,
                    source_url=None, retrieved_at=None, raw_path=None, raw_sha256=None)
        if not row["locator"].strip():
            item["locator"] = None
        sources.append(explain(item, "available", reason="No verified access or content in snapshot."))

    result = dict(source_matrix_version=config["source_matrix_version"], source_sha256=digest(raw),
                  source_ref=INPUT, mapping_ref=MAPPING, mapping_sha256=digest(mapping),
                  disclosure_scope=scope, evidence_kind=config["evidence_kind"], identity_map=identity,
                  source_candidates=sources, gold_candidates=gold, pending_items=todo)
    return {INPUT: raw, MAPPING: mapping, "sidecar.json": document("ClaimMatrixSidecar", result)}
