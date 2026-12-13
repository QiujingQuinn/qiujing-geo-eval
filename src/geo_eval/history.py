"""Historical draft chain. Reconstruct each parent before trusting a child."""

from .contract import loads
from .drafts import prefix, version
from .exchange import checked, digest, document, pending, require
from .legacy import CONTROL, MIGRATION, ORIGINAL, PLACEHOLDER, migrate, retained
from .legacy_contract import inventory
from .planner import compare, encode, prepare
from .storage.manifest import manifest
from .validation.diagnostics import Failure
from .validation.paths import fold

EDITABLE = {
    "entities": {"canonical_name", "aliases", "identity_rules", "scope_note"},
    "queries": {"market", "constraints"},
    "conditions": {"platform_version", "session_state", "memory_state", "authorization_state"},
    "gold_snapshots": {"market", "channel_scope", "unit", "source_claim_version_original",
                       "source_matrix_version", "provenance_ref"},
}


def differences(old, new, path=""):
    if isinstance(old, dict) and isinstance(new, dict):
        for k in sorted(old.keys() | new.keys()):
            pointer = path + "/" + k.replace("~", "~0").replace("/", "~1")
            if k in old and k in new:
                yield from differences(old[k], new[k], pointer)
            else:
                yield pointer
    elif isinstance(old, list) and isinstance(new, list):
        for i in range(max(len(old), len(new))):
            pointer = path + "/" + str(i)
            if i < min(len(old), len(new)):
                yield from differences(old[i], new[i], pointer)
            else:
                yield pointer
    elif type(old) is not type(new) or old != new:
        yield path


def _authorize(old, new):
    require(old["anchor_origin"] == "historical_migration")
    require(all(old[k] == new[k] for k in old.keys() - EDITABLE.keys()), "invalid_scope")
    assets = set()
    for name, allowed in EDITABLE.items():
        require(len(old[name]) == len(new[name]), "invalid_scope")
        for a, b in zip(old[name], new[name]):
            changes = {k for k in a if a[k] != b[k]}
            require(changes <= allowed | {"uncertainty_reasons"}, "invalid_scope")
            if "uncertainty_reasons" in changes:
                before, after = a["uncertainty_reasons"], b["uncertainty_reasons"]
                require(all(before.get(k) == after.get(k)
                            for k in (before.keys() | after.keys()) - allowed), "invalid_scope")
            for field in changes & allowed:
                value = a[field]
                if name == "entities":
                    empty = {"canonical_name": a["entity_id"], "aliases": [],
                             "identity_rules": PLACEHOLDER, "scope_note": PLACEHOLDER}
                    require(value == empty[field], "conflict")
                    if field == "aliases":
                        require(all(alias.strip() for alias in b[field]))
                elif field == "provenance_ref":
                    require(value == ORIGINAL, "conflict")
                    assets.add(b[field])
                else:
                    require(value is None or (name == "conditions" and value == "unknown"),
                            "conflict")
                if isinstance(b[field], str):
                    require(b[field].strip())
            if name == "gold_snapshots":
                require((b["source_claim_version_original"] is None)
                        == (b["source_matrix_version"] is None))
                if "source_matrix_version" in changes:
                    require(b["source_matrix_version"] == "0.1.0" and b["provenance_ref"] != ORIGINAL)
    changed = sorted(set(differences(old, new)))
    require(changed, "conflict")
    return changed, assets


def revise(parent, spec, number, expected, author, reason, recorded, read_asset):
    data = loads(parent["dataset.json"])
    previous = data["data_version"]
    require(version(number) > version(previous), "conflict")
    require(expected is not None, "anchor_missing")
    plan = prepare(spec)
    compare(plan, expected)
    new = loads(plan.data)
    paths, names = _authorize(data["plan"], new)
    require(reason.strip(), "invalid_scope")
    base = prefix(plan.study, number)
    old = base + ".previous.json"
    ref = base + ".revision.json"
    original = loads(parent[MIGRATION])["original_v1_plan_digest"]
    record = dict(revision_id="REV." + digest(encode([plan.study, number])), study_id=plan.study,
                  parent_manifest_sha256=digest(manifest(parent)), previous_plan_digest=data["plan_digest"],
                  new_plan_digest=plan.digest, original_v1_plan_digest=original, previous_plan_ref=old,
                  previous_revision_ref=data["plan_revision_ref"], parent_data_version=previous,
                  new_data_version=number, author_alias=author, reason=reason, recorded_at=recorded,
                  changed_fields=paths)
    additions = {ref: document("PlanRevision", record), old: parent["plan.json"],
                 base + ".spec.json": spec}
    for name in names:
        require(name not in parent and not fold(name).startswith("provenance/import-"), "conflict")
        body = read_asset(name)
        try:
            require(body.decode("utf-8").strip(), "integrity_error")
        except UnicodeError:
            raise Failure("integrity_error") from None
        additions[name] = body
    additions[base + ".json"] = encode(dict(plan_revision_ref=ref,
                                            asset_sha256={k: digest(additions[k]) for k in names}))
    require(not parent.keys() & additions.keys(), "conflict")

    # The supported chain has only retained v1 decisions. Never transfer these
    # judgments to the new scope or discard their original provenance.
    for row in data["runs"]:
        if row["run_status"] in ("success", "zero_result", "refusal"):
            pending(data["pending_items"], "Run", row["run_id"], "applicability",
                    "Reassess historical labels and coverage under the revised scope.", ref)
    data.update(plan=new, data_version=number, parent_data_version=previous,
                plan_digest=plan.digest, plan_revision_ref=ref)
    return {**parent, **additions, "plan.json": plan.data, "dataset.json": document("Dataset", data)}


def replay(files, expected):
    try:
        data = loads(files["dataset.json"])
        require(isinstance(data, dict) and data.get("bundle_state") == "draft"
                and data.get("migration_ref") == MIGRATION, "invalid_state")
        for name in ("runs", "attempts"):
            if isinstance(data.get(name), list):
                require(len(data[name]) <= 10000, "resource_limit")
        plan = prepare(files["plan.json"])
        require(loads(plan.data)["anchor_origin"] == "historical_migration", "invalid_scope")
        compare(plan, expected, data)
        checked("Dataset", data)
        meta = loads(files[MIGRATION])
        require(isinstance(meta, dict), "integrity_error")
        control = files[CONTROL]
        inputs = {name: files[retained(name)] for name in inventory(control)}
        # Internal replay checks consistency only. The caller supplies the
        # external *current* plan anchor separately, never inferred from meta.
        result = migrate(inputs, control, meta["original_v1_plan_digest"], meta["new_data_version"])
        chain = []
        pointer = data["plan_revision_ref"]
        visited = set()
        while pointer is not None:
            require(pointer not in visited, "integrity_error")
            visited.add(pointer)
            item = checked("PlanRevision", loads(files[pointer]))
            chain.append(item)
            pointer = item["previous_revision_ref"]
        for item in reversed(chain):
            number = item["new_data_version"]
            spec = files[prefix(plan.study, number) + ".spec.json"]
            result = revise(result, spec, number, item["new_plan_digest"], item["author_alias"],
                            item["reason"], item["recorded_at"], files.__getitem__)
        require(result == files, "integrity_error")
    except KeyError:
        raise Failure("integrity_error") from None
    return "historical_migration" if expected is not None else "unanchored"
