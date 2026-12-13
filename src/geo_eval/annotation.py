"""Immutable annotation transitions, replayed from original drafts and raw patches."""

from .contract import FILE_LIMIT, loads
from .drafts import ABSENT, prefix, version
from .exchange import _original, checked, digest, document, require
from .judgments import TYPES, SOURCE, by, objects, validate_view
from .planner import encode
from .planner.relations import index, key
from .storage.manifest import manifest, parse
from .storage.resolver import BATCH_LIMIT
from .validation.diagnostics import Failure
from .validation.formats import utc
from .validation.paths import fold, relative

FIELDS = ("annotation_version", "sources", "citations", "pending_items",
          "governance_population_state", "governance_as_of", "uncertainty_reasons",
          *(table for table, _, _ in TYPES.values()))
TEMPLATE = dict(author_alias="REPLACE-ME", recorded_at="0001-01-01T00:00:00Z",
                reason="TEMPLATE ONLY. Replace author, time, reason and advance the version.")
LAYOUT = {"annotation-patch.json", "locations.json"}


def export(files):
    data = loads(files["dataset.json"])
    patch = {k: data[k] for k in FIELDS}
    # A retained migration can carry reasons for fields populated by a later revision.
    for field in ("parent_data_version", "plan_revision_ref"):
        if data.get(field) is not None:
            patch["uncertainty_reasons"].pop(field, None)
    patch.update(TEMPLATE, base_manifest_sha256=digest(manifest(files)), withdrawals=[],
                 rubric_version=data["plan"]["analysis_policy"]["rubric_version"])
    guide = dict(template=TEMPLATE, data_version=data["data_version"], plan_digest=data["plan_digest"],
                 instructions="Read only, paths relative to input bundle. UTF-8, preserve CRLF. "
                 "Quote Unicode code points [start,end). Review all pending work. "
                 "Submit an edited copy with full arrays and explicit withdrawals.",
                 runs=[{k: row[k] for k in ("run_id", "slot_id", "run_status", "raw_path",
                                            "raw_sha256")} for row in data["runs"]])
    return {"annotation-patch.json": document("AnnotationPatch", patch),
            "locations.json": encode(guide)}


def _events(data, patch, additions, parent):
    old, new = objects(data), objects(patch)
    removed = index(patch["withdrawals"], ("object_type", "object_id"))
    require(removed.keys() == old.keys() - new.keys(), "invalid_history")
    history = data["annotation_history"]
    latest = {}
    prior_runs = {}
    revisions = set()
    for e in history:
        identity = key(e, ("object_type", "object_id"))
        latest[identity] = e
        revisions.add(e["revision_id"])
        if identity[0] == "run_annotation":
            prior_annotation = loads(parent[e["payload_ref"]])
            if "run_id" in prior_annotation:
                prior_runs[prior_annotation["run_id"]] = identity[1]
    previous = loads(parent[prefix(data["plan"]["study_id"], data["data_version"]) + ".json"])
    if previous.get("operation") == "annotation-import":
        old_patch = loads(parent[prefix(data["plan"]["study_id"], data["data_version"]) + ".patch.json"])
        require(utc(old_patch["recorded_at"]) <= utc(patch["recorded_at"]), "invalid_history")
    if history:
        require(utc(history[-1]["recorded_at"]) <= utc(patch["recorded_at"]), "invalid_history")
    for r in data["run_annotations"]:
        prior_runs[r["run_id"]] = r["annotation_id"]
    # Bound expansion of repeated, user-supplied reason text before serialization.
    require(len(new) * len(encode(patch["reason"])) <= FILE_LIMIT, "resource_limit")
    for identity in sorted(new.keys() | removed.keys()):
        kind, oid = identity
        before = latest.get(identity)
        prior = before["revision_id"] if before else None
        if identity in removed:
            payload = dict(removed[identity], withdrawn=True)
            require(payload["reason"].strip(), "invalid_history")
            checked("WithdrawalPayload", payload)
            reason = payload["reason"]
            action = "adjudicate"
        else:
            payload = new[identity]
            fields = TYPES[kind][2]
            if identity in old:
                require(encode(list(key(old[identity], fields))) == encode(list(key(payload, fields))),
                        "conflict")
            elif before:
                require(kind == "demand_assessment", "invalid_history")
            if kind == "run_annotation":
                previous = payload["supersedes_id"]
                if identity in old:
                    require(previous == old[identity]["supersedes_id"], "invalid_history")
                elif previous is not None:
                    require(previous != oid and previous == prior_runs.get(payload["run_id"])
                            and ("run_annotation", previous) not in new, "invalid_history")
            reason = patch["reason"]
            revised = before or payload.get("review_state") == "adjudicated"
            action = "adjudicate" if revised else "review"
            if payload.get("review_state") == "draft":
                action = "propose"
        token = digest(encode([data["plan"]["study_id"], patch["annotation_version"], kind, oid]))
        revision = "R." + token
        require(revision not in revisions, "invalid_history")
        revisions.add(revision)
        path = "provenance/event-" + token + ".json"
        additions[path] = encode(payload)
        history.append(dict(event_id="E." + token, object_type=kind, object_id=oid,
                            revision_id=revision, prior_revision_id=prior, action=action,
                            reason=reason, payload_ref=path, author_alias=patch["author_alias"],
                            recorded_at=patch["recorded_at"],
                            uncertainty_reasons={} if prior else {"prior_revision_id": ABSENT}))


def _assets(parent, data, patch, read):
    assets = {}
    used = set()
    verified = set()

    def take(path):
        relative(path)
        require(not fold(path).startswith(("provenance/import-", "provenance/event-", "provenance/view-")),
                "unsafe_path")
        if path in parent:
            body = parent[path]
            if path in verified:
                return body
            verified.add(path)
            if read:
                supplied = read(path, False)
                require(supplied is None or supplied == body, "conflict")
        else:
            require(path not in used, "conflict")
            require(read, "integrity_error")
            body = assets[path] = read(path, True)
            require(isinstance(body, bytes), "integrity_error")
            used.add(path)
        try:
            require(body.decode("utf8").strip(), "integrity_error")
        except UnicodeError:
            raise Failure("integrity_error") from None
        return body

    for path in sorted({g["provenance_ref"] for g in data["plan"]["gold_snapshots"]}):
        take(path)
    prior = index(data["sources"], SOURCE)
    current = index(patch["sources"], SOURCE)
    require(all(current.get(k) == v for k, v in prior.items()), "conflict")
    restricted = {s["raw_sha256"] for s in prior.values() if s["raw_sha256"]
                  and s["disclosure_scope"] == "restricted"}
    limits = {}
    for src in prior.values():
        limits.setdefault(src["evidence_id"], set()).add(src["disclosure_scope"])
    raw_answers = {r["raw_path"] for r in data["attempts"]}
    for identity, row in current.items():
        if identity not in prior and ("restricted" in limits.get(identity[0], ())
                                      or row["raw_sha256"] in restricted):
            require(row["disclosure_scope"] == "restricted", "invalid_scope")
        take(row["provenance_ref"])
        if row["raw_path"]:
            require(row["raw_path"] not in raw_answers, "unsupported_evidence")
            require(digest(take(row["raw_path"])) == row["raw_sha256"], "integrity_error")
    for row in patch["governance_reviews"]:
        take(row["provenance_ref"])
    prior_pending = by(data["pending_items"], "pending_id")
    for row in patch["pending_items"]:
        before = prior_pending.get(row["pending_id"])
        scope = ("object_type", "object_id", "field")
        require(not before or key(before, scope) == key(row, scope), "conflict")
        path = row["source_ref"]
        if path and path not in assets:
            if path not in parent or not fold(path).startswith("provenance/import-"):
                take(path)
            else:
                require(before and before["source_ref"] == path, "invalid_history")
    old = by(data["citations"], "citation_id")
    now = by(patch["citations"], "citation_id")
    require(old.keys() <= now.keys(), "conflict")
    runs = by(data["runs"], "run_id")
    for cid, row in now.items():
        if cid in old:
            original = old[cid]
            for field, value in original.items():
                if field in ("evidence_id", "evidence_version", "uncertainty_reasons"):
                    continue
                if field != "final_url" or value is not None:
                    require(row[field] == value, "conflict")
            if original["evidence_id"]:
                require(row["evidence_id"], "conflict")
        else:
            # Additional display must be documented in an original capture
            # tied to this selected answer, independent of the Source.
            run = runs.get(row["run_id"])
            require(run and run["raw_path"], "unsupported_evidence")
            ref = "provenance/display-" + digest(cid.encode()) + ".json"
            capture = loads(take(ref))
            expected = {k: row[k] for k in ("citation_id", "run_id", "displayed_url",
                                             "displayed_locator", "position", "display_status")}
            expected.update(raw_sha256=run["raw_sha256"], selected_attempt_id=run["selected_attempt_id"])
            require(encode(capture) == encode(expected) and row["displayed_url"]
                    and row["displayed_url"].encode() in parent[run["raw_path"]], "unsupported_evidence")
    return assets


def view_marker(study, number):
    return "provenance/view-" + digest(encode([study, number])) + ".json"


def advance(parent, number, raw=None, read=None, *, proofs=None):
    body = parent["dataset.json"]
    data = proofs.fresh("Dataset", body) if proofs is not None else loads(body)
    previous = data["data_version"]
    require(data["bundle_state"] == "draft", "invalid_state")
    require(version(number) > version(previous), "conflict")
    base = prefix(data["plan"]["study_id"], number)
    control = manifest(parent)
    extra = {base + ".parent.json": parent["dataset.json"], base + ".parent.sha256": control}
    record = dict(parent_manifest_sha256=digest(control), parent_data_version=previous,
                  data_version=number, operation="freeze" if raw is None else "annotation-import")
    if raw is None:
        require(not data["pending_items"] and data["annotation_version"] != "1.0.0",
                "analysis_incomplete")
        require(len(data["runs"]) == len(data["plan"]["slots"]), "analysis_incomplete")
        data["bundle_state"] = "frozen"
    else:
        patch = loads(raw)
        if isinstance(patch, dict):
            # Check path safety before schema errors for untrusted asset references.
            for table in ("sources", "governance_reviews", "pending_items"):
                rows = patch.get(table)
                if isinstance(rows, list):
                    for row in rows:
                        if isinstance(row, dict):
                            for field in ("raw_path", "provenance_ref", "source_ref"):
                                value = row.get(field)
                                if isinstance(value, str):
                                    parts = relative(value)
                                    root = "raw" if field == "raw_path" else "provenance"
                                    require(len(parts) == 2 and parts[0] == root, "unsafe_path")
        checked("AnnotationPatch", patch)
        require(patch["base_manifest_sha256"] == digest(control), "integrity_error")
        require(all(patch[k] != v for k, v in TEMPLATE.items()) and patch["reason"].strip(),
                "invalid_state")
        require(version(patch["annotation_version"]) > version(data["annotation_version"]), "conflict")
        require(patch["rubric_version"] == data["plan"]["analysis_policy"]["rubric_version"],
                "invalid_label")
        assets = _assets(parent, data, patch, read)
        extra.update(assets)
        extra[base + ".patch.json"] = raw
        remaining = {item["pending_id"] for item in patch["pending_items"]}
        resolved = sorted(p["pending_id"] for p in data["pending_items"]
                          if p["pending_id"] not in remaining)
        record.update(patch_sha256=digest(raw), resolved_pending_ids=resolved,
                      asset_sha256={k: digest(v) for k, v in assets.items()})
        marker = view_marker(data["plan"]["study_id"], patch["annotation_version"])
        require(marker not in extra, "conflict")
        extra[marker] = encode(dict(data_version=number, patch_sha256=digest(raw)))
        _events(data, patch, extra, parent)
        original_why = data["uncertainty_reasons"]
        data.update({k: patch[k] for k in FIELDS})
        why = data["uncertainty_reasons"]
        if "parent_data_version" in why:
            require(why["parent_data_version"] == original_why.get("parent_data_version"),
                    "invalid_scope")
            del why["parent_data_version"]
    record["annotation_version"] = data["annotation_version"]
    extra[base + ".json"] = encode(record)
    require(not extra.keys() & parent.keys(), "conflict")
    files = {**parent, **extra}
    data.update(parent_data_version=previous, data_version=number)
    validate_view(data, files)
    files["dataset.json"] = document("Dataset", data, proofs=proofs)
    manifest(files)
    return files


def replay(files, expected, *, proofs=None):
    """Peel off exact parent inventories. Rebuild forward without trusting events."""
    from . import history
    from .operations import _replay

    try:
        current = files
        steps = []
        remaining = BATCH_LIMIT

        def header(data):
            nonlocal remaining, base
            require(isinstance(data, dict), "invalid_schema")
            plan = data.get("plan")
            require(isinstance(plan, dict) and isinstance(plan.get("study_id"), str), "invalid_schema")
            number = data.get("data_version")
            require(isinstance(number, str), "invalid_schema")
            base = prefix(plan["study_id"], number)
            if base + ".parent.json" not in current:
                return False
            remaining -= len(current["dataset.json"]) + len(current[base + ".parent.sha256"])
            require(remaining >= 0, "resource_limit")
            return True

        base = None
        while True:
            data = _original("Dataset", current["dataset.json"], header, proofs)
            if base + ".parent.json" not in current:
                break
            number = data["data_version"]
            require(data["parent_data_version"] and version(data["parent_data_version"]) < version(number),
                    "invalid_history")
            control = current[base + ".parent.sha256"]
            parent = {name: current[name] for name in parse(control)}
            require(base + ".parent.json" not in parent and base + ".parent.sha256" not in parent,
                    "invalid_history")
            parent["dataset.json"] = current[base + ".parent.json"]
            require(len(parent) < len(current) and manifest(parent) == control, "integrity_error")
            steps.append((number, current.get(base + ".patch.json")))
            current = parent
        if "provenance/migration.json" in current:
            status = history.replay(current, expected)
        else:
            _, status = _replay(current, expected, proofs=proofs)
        for number, raw in reversed(steps):
            current = advance(current, number, raw, lambda name, required: files[name],
                              proofs=proofs)
        if current != files:
            if current["dataset.json"] != files["dataset.json"]:
                raise Failure("invalid_history")
            raise Failure("integrity_error")
        return status
    except KeyError:
        raise Failure("integrity_error") from None
