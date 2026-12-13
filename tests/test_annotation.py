"""Original fictional color swatches. All decisions are explicit test inputs."""

from copy import deepcopy
import json
import unittest
from unittest.mock import patch

from geo_eval.annotation import advance, export, replay
from geo_eval.contract import FILE_LIMIT
from geo_eval.drafts import Draft
from geo_eval.operations import validate
from geo_eval.review import execute
from geo_eval.storage import locked
from geo_eval.storage.manifest import manifest
from geo_eval.validation.diagnostics import Failure
import test_cli
import test_history
from test_fixture import fixture, compact
from test_import import observation, citation, lines, explained
from test_storage import digest, inventory, Local

V = "1.1.0"
TIME = "2026-02-05T00:00:00Z"
WHY = dict(kind="unknown", reason="已核对，原记录无法区分。")
NA = dict(kind="not_applicable", reason="本例不适用。")
BODY = "砚🫐e\u0301\r\n701。再述701。"
META = dict(author_alias="Tester", recorded_at=TIME, reason="合成校对，纸样与标号一致。")
AL = [
    ("A", "推荐蓝砚。", "yes", "explicit"),
    ("B", "用棉纸才推荐蓝砚。", "yes", "conditional"),
    ("C", "蓝砚不值得选。", "yes", "negative"),
    ("D", "你说的是蓝砚。", "yes", "neutral"),
    ("E", "那家蓝砚也在桥边。", "unknown", "unknown"),
    ("F", "今天下雨。", "no", "none"),
    ("G", "我无法推荐蓝砚。", "yes", "none"),
    ("H", "蓝砚没有搜索结果。", "yes", "none"),
    ("I", "超时", None, None), ("J", "错误", None, None),
    ("K", "不可访问", None, None), ("L", "未执行", None, None),
]


def read(files):
    return json.loads(files["dataset.json"])


def template(parent, v=V):
    p = json.loads(export(parent)["annotation-patch.json"])
    p.update(META, annotation_version=v)
    for table in p.values():
        if isinstance(table, list):
            for row in table:
                for field in ("annotation_version", "assessment_version"):
                    if field in row:
                        row[field] = v
    return p


def label(i=1, mention="yes", rec="not_applicable", rubric="1.2.3"):
    row = explained(annotation_id=f"N{i}", run_id=f"R{i}", annotation_version=V,
                    rubric_version=rubric, annotator_alias="Tester", mention=mention,
                    appearance={"yes": "substantive", "no": "absent", "unknown": "unknown"}[mention],
                    recommendation=rec, reason="逐字复核语境和指代。", review_state="reviewed",
                    supersedes_id=None, claim_inventory_complete="yes", citation_audit_complete="yes")
    for field, value in row.items():
        if value in ("unknown", "not_applicable"):
            row["uncertainty_reasons"][field] = WHY if value == "unknown" else NA
    return row


def parent(rows=None, plan=None):
    d = Draft(compact(plan or fixture()))
    if rows is None:
        refs = [citation(), citation(citation_id="C2", displayed_url="https://ink.invalid/2", position=2)]
        rows = [observation(raw_text=BODY, cites=refs), observation("timeout", 2)]
    d.append("1.0.0", "jsonl", lines(*rows), None, None)
    return d.payload()


def materials():
    return {"provenance/shade1.json": b'{"shade":701}', "provenance/shade2.json": b'{"shade":702}',
            "provenance/review.json": b'{"review":"open"}',
            "provenance/s1": b"fictional lab code", "provenance/s2": b"fictional lab paper",
            "raw/color1.txt": b"code 701", "raw/color2.txt": b"on paper"}


def view(files):
    p = template(files)
    p.update(pending_items=[], governance_population_state="yes", governance_as_of=TIME)
    p["uncertainty_reasons"] = {"migration_ref": NA}
    p["run_annotations"] = [label()]
    manual = dict(reason="纸样按同一规则复核。", annotator_alias="Tester", annotation_version=V, run_id="R1")
    ids = [dict(evidence_id=f"E{i}", evidence_version=V) for i in (1, 2)]
    p["claim_instances"] = [explained(**manual, claim_instance_id="Ink1", entity_id="Ink",
        entity_version="1.2.3", predicate="shade1", value=701, unit="swatch", qualifiers="paper",
        semantic_key="蓝砚纸样701", gold_snapshot_id="G1", requires_evidence="yes", severity="low",
        factual_label="correct", freshness_label="historical", verification_source_refs=ids,
        spans=[dict(start=0, end=9, quote="砚🫐e\u0301\r\n701"), dict(start=12, end=15, quote="701")])]
    p["expected_coverage"] = [
        explained(**manual, coverage_id="A", gold_snapshot_id="G1", match_state="correct",
                  claim_instance_ids=["Ink1"]),
        explained(**manual, coverage_id="B", gold_snapshot_id="G2", match_state="missing",
                  claim_instance_ids=[])]
    for i, (c, ref) in enumerate(zip(p["citations"], ids), 1):
        c.update(ref, uncertainty_reasons={"final_url": NA})
        path = f"raw/color{i}.txt"
        p["sources"].append(explained(**ref, source_url=c["displayed_url"], retrieved_at=TIME,
            locator="line 1", origin_group=f"Group{i}", access_scope="synthetic", available="yes",
            raw_path=path, raw_sha256=digest(materials()[path]), disclosure_scope="synthetic",
            license_note="CC0", source_type="纸样", source_version_original=None,
            provenance_ref=f"provenance/s{i}"))
        p["claim_evidence_links"].append(explained(**manual, **ref, claim_instance_id="Ink1",
            link_id=f"L{i}", citation_id=c["citation_id"], relation_label="partially_supports",
            source_locator="line 1"))
    p["joint_support"] = [explained(**dict(manual, reason="标号和纸样条件互补，未发现冲突。"),
        joint_id="J", claim_instance_id="Ink1", link_ids=["L1", "L2"], state="sufficient")]
    p["demand_assessments"] = [explained(core_query_id="Hue", assessment_version=V, as_of=TIME,
        achieved="yes", reason="纸样可识别。", evidence_refs=ids, annotator_alias="Tester")]
    p["governance_reviews"] = [explained(review_snapshot_id="Review", gold_snapshot_id="G1",
        monitored="yes", active="yes", as_of=TIME, next_review_at=TIME, review_completed_at=None,
        review_for_deadline=TIME, review_state="incomplete", provenance_ref="provenance/review.json")]
    return p


def apply(files, p, assets=None):
    def asset(name, required):
        return (materials() if assets is None else assets).get(name)
    return advance(files, p["annotation_version"], compact(p), asset)


def drop(p, table, kind, field):
    for row in p[table]:
        p["withdrawals"].append(dict(object_type=kind, object_id=row[field], reason="归属误录。"))
    p[table] = []


class Relationships(unittest.TestCase):
    def setUp(self):
        self.base = parent()
        self.p = view(self.base)

    def reject(self, p, base=None, code=3):
        with self.assertRaises(Failure) as ctx:
            apply(base or self.base, p)
        self.assertEqual(ctx.exception.exit_code, code)

    def change(self, table, **kw):
        p = deepcopy(self.p)
        p[table][0].update(kw)
        self.reject(p)

    def test_a_to_l(self):
        plan = fixture()
        plan["queries"][0]["recommendation_eligible"] = "yes"
        plan["entities"][0]["canonical_name"] = "蓝砚"
        plan["demand_rules"] = []
        plan["demand_population_state"] = "no"
        plan["slots"] = [dict(plan["slots"][0], slot_id=f"Tile{i}", replicate_id=i,
                              expected_facts_state="no", gold_snapshot_ids=[]) for i in range(1, 13)]
        plan["slots"].sort(key=lambda r: r["slot_id"])
        states = ["success"] * 6 + ["refusal", "zero_result", "timeout", "error", "inaccessible", "not_run"]
        base = parent([observation(state, i, raw_text=AL[i-1][1] if i <= 8 else None)
                       for i, state in enumerate(states, 1)], plan)
        p = template(base)
        p.update(governance_population_state="no", pending_items=[],
                 uncertainty_reasons={"governance_as_of": NA, "migration_ref": NA})
        for i, (case, _, mention, rec) in enumerate(AL[:8], 1):
            row = label(i, mention, rec)
            row["reason"] = case + "。人工核对语气和对象。" + rec
            p["run_annotations"].append(row)
        result = advance(apply(base, p), "2.0.0")
        self.assertEqual(replay(result, digest(compact(plan))), "matched")
        self.assertEqual(read(result)["run_annotations"], p["run_annotations"])
        for i in range(9, 13):
            self.reject(dict(p, run_annotations=[*p["run_annotations"], label(i, "no", "none")]), base)
        p["run_annotations"][0].update(mention="no", appearance="absent")
        self.reject(p, base)

    def test_ineligible(self):
        self.change("run_annotations", recommendation="none", uncertainty_reasons={"supersedes_id": NA})

    def test_span(self):
        for a, b, quote in [(0, 0, ""), (0, 99, BODY), (0, 10, BODY[:9]), (12, 15, "702")]:
            self.change("claim_instances", spans=[dict(start=a, end=b, quote=quote)])

    def test_repetition(self):
        for kw in ({}, {"semantic_key": "另一个名称"}):
            p = deepcopy(self.p)
            p["claim_instances"].append(dict(p["claim_instances"][0], claim_instance_id="Another", **kw))
            self.reject(p)

    def test_gold(self):
        for kw in (dict(entity_version="1.0.0"), dict(value=True), dict(value=700),
                   dict(qualifiers="metal"), dict(gold_snapshot_id="G2")):
            self.change("claim_instances", **kw)

    def test_duplicate_coverage(self):
        self.p["expected_coverage"].append(dict(self.p["expected_coverage"][0], coverage_id="C"))
        self.reject(self.p)

    def test_coverage(self):
        self.change("expected_coverage", match_state="missing")
        self.change("expected_coverage", match_state="incorrect")
        self.change("expected_coverage", run_id="R2")
        self.change("claim_instances", factual_label="incorrect")

    def test_duplicate_edge(self):
        self.p["claim_evidence_links"].append(dict(self.p["claim_evidence_links"][0], link_id="L3"))
        self.reject(self.p)

    def test_edge(self):
        self.change("claim_evidence_links", evidence_version="9.0.0")
        self.change("claim_evidence_links", source_locator=None)
        self.change("claim_evidence_links", run_id="R2")
        self.change("joint_support", link_ids=["L1", "L1"])
        self.change("joint_support", link_ids=["L1", "L3"])

    def test_unknown_edge(self):
        self.p["joint_support"] = []
        source = self.p["sources"][0]
        source.update(available="no")
        source["uncertainty_reasons"]["available"] = dict(kind="inaccessible", reason="权限不足。")
        self.reject(self.p)
        edge = self.p["claim_evidence_links"][0]
        edge.update(relation_label="unknown", uncertainty_reasons={"relation_label": WHY})
        frozen = advance(apply(self.base, self.p), "2.0.0")
        self.assertEqual(read(frozen)["claim_evidence_links"][0], edge)

    def test_citation(self):
        for kw in (dict(displayed_url="https://x.invalid"), dict(display_status="uncertain"),
                   dict(displayed_locator="changed"), dict(position=2), dict(run_id="R2")):
            self.change("citations", **kw)
        self.p["citations"].clear()
        self.reject(self.p)

    def test_source(self):
        self.change("sources", source_url="ftp://ink.invalid")
        self.change("sources", disclosure_scope="public")
        a = apply(self.base, self.p)
        p = template(a, "1.2.0")
        p["sources"][0]["license_note"] = "rewrite"
        self.reject(p, a)
        p = template(a, "1.2.0")
        p["sources"].append(dict(p["sources"][0], evidence_version="2.0.0"))
        self.assertEqual(len(read(apply(a, p))["sources"]), 3)

    def test_demand(self):
        self.change("demand_assessments", core_query_id="Missing")
        self.change("demand_assessments", assessment_version="1.0.0")
        self.reject(dict(self.p, demand_assessments=[]))

    def test_governance(self):
        for kw in (dict(gold_snapshot_id="G3"), dict(review_for_deadline="2025-01-01T00:00:00Z"),
                   dict(as_of="2024-03-01T00:00:00Z"), dict(review_state="complete")):
            self.change("governance_reviews", **kw)
        self.p["governance_reviews"].append(dict(self.p["governance_reviews"][0], review_snapshot_id="B"))
        self.reject(self.p)

    def test_pending(self):
        self.reject(dict(self.p, run_annotations=[]))
        self.reject(dict(self.p, expected_coverage=[]))
        self.change("run_annotations", review_state="draft")
        p = template(self.base)
        draft = apply(self.base, p)
        with self.assertRaises(Failure):
            advance(draft, "2.0.0")

    def test_version(self):
        self.reject(dict(self.p, annotation_version="1.0.0"))
        self.reject(dict(self.p, rubric_version="1.0.0"))
        self.reject(dict(self.p, base_manifest_sha256="0"*64), code=4)
        self.change("run_annotations", annotation_version="1.0.0")

    def test_copy_history(self):
        a = apply(self.base, self.p)
        b = apply(a, template(a, "1.2.0"))
        frozen = advance(b, "1.3.0")
        self.assertEqual(replay(frozen, digest(compact(fixture()))), "matched")
        self.assertEqual(len(read(a)["annotation_history"]), 9)
        self.assertEqual(len(read(frozen)["annotation_history"]), 18)
        for name, body in a.items():
            if name != "dataset.json":
                self.assertEqual(frozen[name], body)
        for old, new in zip(read(a)["annotation_history"], read(b)["annotation_history"][9:]):
            self.assertEqual(new["prior_revision_id"], old["revision_id"])
            self.assertEqual(json.loads(b[new["payload_ref"]])["uncertainty_reasons"],
                             json.loads(a[old["payload_ref"]])["uncertainty_reasons"])

    def test_history_forgery(self):
        a = apply(self.base, self.p)
        b = apply(a, template(a, "1.2.0"))
        data = read(b)
        events = data["annotation_history"]
        for prev in [events[9]["revision_id"], events[1]["revision_id"], "orphan"]:
            events[9]["prior_revision_id"] = prev
            with self.assertRaises(Failure):
                replay({**b, "dataset.json": compact(data)}, None)
        with self.assertRaises(Failure):
            replay({**b, events[0]["payload_ref"]: b"{}"}, None)
        data = read(b)
        data["claim_instances"][0]["reason"] = "different"
        with self.assertRaises(Failure):
            replay({**b, "dataset.json": compact(data)}, None)

    def test_time_and_identity(self):
        a = apply(self.base, self.p)
        p = template(a, "1.2.0")
        self.reject(dict(p, recorded_at="2026-01-01T00:00:00Z"), a)
        p["claim_instances"][0]["semantic_key"] = "other"
        self.reject(p, a)

    def test_supersede(self):
        a = apply(self.base, self.p)
        p = template(a, "1.2.0")
        row = p["run_annotations"][0]
        row.update(supersedes_id="N1", uncertainty_reasons={ "recommendation": NA})
        self.reject(p, a)
        drop(p, "run_annotations", "run_annotation", "annotation_id")
        row.update(annotation_id="Next")
        p["run_annotations"] = [row]
        self.assertEqual(replay(apply(a, p), None), "unanchored")

    def test_withdraw(self):
        a = apply(self.base, self.p)
        p = template(a, "1.2.0")
        self.reject(dict(p, claim_instances=[]), a)
        drop(p, "claim_instances", "claim_instance", "claim_instance_id")
        self.reject(p, a)
        drop(p, "claim_evidence_links", "claim_evidence_link", "link_id")
        self.reject(p, a)
        drop(p, "joint_support", "joint_support", "joint_id")
        p["expected_coverage"][0].update(match_state="missing", claim_instance_ids=[], reason="更正归属。")
        b = apply(a, p)
        events = read(b)["annotation_history"][9:]
        self.assertEqual(sum(json.loads(b[e["payload_ref"]]).get("withdrawn", False) for e in events), 4)
        self.assertEqual(replay(b, None), "unanchored")
        q = template(a, "1.3.0")
        q["base_manifest_sha256"] = digest(manifest(b))
        self.reject(q, b)

    def test_resume_demand(self):
        a = apply(self.base, self.p)
        p = template(a, "1.2.0")
        drop(p, "demand_assessments", "demand_assessment", "core_query_id")
        p["pending_items"] = [r for r in read(self.base)["pending_items"] if r["field"] == "demand_assessments"]
        b = apply(a, p)
        q = template(b, "1.3.0")
        q.update(pending_items=[], demand_assessments=[dict(self.p["demand_assessments"][0],
                                                          assessment_version="1.3.0")])
        c = apply(b, q)
        events = [e for e in read(c)["annotation_history"] if e["object_type"] == "demand_assessment"]
        self.assertEqual(events[-1]["prior_revision_id"], events[-2]["revision_id"])
        self.assertEqual(events[-1]["action"], "adjudicate")

    def test_historical(self):
        files, anchor = test_history.fixture()
        with patch("geo_eval.legacy_contract.PIN", digest(test_history.STUB)):
            a = test_history.migrate(files, manifest(files), anchor, "1.0.0")
            b = test_history.update(a, test_history.change(a))
            p = template(b, "1.2.0")
            p.update(pending_items=[], run_annotations=[], expected_coverage=[])
            for i in (1, 4, 6):
                n = label(i, "unknown", "unknown", "1.0.0")
                n["annotation_version"] = "1.2.0"
                for field in ("claim_inventory_complete", "citation_audit_complete"):
                    n[field] = "unknown"
                    n["uncertainty_reasons"][field] = WHY
                p["run_annotations"].append(n)
                p["expected_coverage"].append(dict(run_id=f"R{i}", coverage_id=f"K{i}",
                    gold_snapshot_id="Number", annotation_version="1.2.0", match_state="unknown",
                    claim_instance_ids=[], reason="历史适用性无法确认。", annotator_alias="Tester",
                    uncertainty_reasons={"match_state": WHY}))
            frozen = advance(apply(b, p), "1.3.0")
            self.assertEqual(replay(frozen, digest(test_history.change(a))), "historical_migration")
            self.assertEqual(read(b)["plan_revision_ref"], read(frozen)["plan_revision_ref"])


class Transactions(Local):
    invoke = test_cli.Commands.invoke

    def setUp(self):
        super().setUp()
        self.base = parent()
        self.anchor = digest(self.spec)
        self.put("base", self.base)
        self.before = inventory(self.root/"base")
        self.ws.write("inbox/edited", compact(view(self.base)))
        for name, body in materials().items():
            self.ws.write("assets/" + name, body)

    def put(self, path, files):
        for name, body in {**files, "manifest.sha256": manifest(files)}.items():
            self.ws.write(path + "/" + name, body)

    def ingest(self, **changes):
        kw = dict(operation="annotation-import", bundle="base", out="next", data_version=V,
                  expected_plan_sha256=self.anchor, input="inbox/edited", assets="assets")
        return execute(self.ws, **dict(kw, **changes))[1]

    def tearDown(self):
        self.assertEqual(inventory(self.root/"base"), self.before)

    def test_cli_flow(self):
        anchor = ("--expected-plan-sha256", self.anchor)
        base = ("--bundle", "base", *anchor)
        self.invoke(4, "freeze", "--bundle", "base", "--out", "bad", "--data-version", V)
        self.invoke(3, "freeze", *base, "--out", "bad", "--data-version", V)
        for result in ("created", "no_op"):
            r = self.invoke(0, "annotation-export", *base, "--out", "template")
            self.assertEqual(r["diagnostics"][0]["code"], result)
        folder = self.root/"template"
        self.assertEqual({p.name for p in folder.iterdir()},
                         {"locations.json", "annotation-patch.json", "manifest.sha256"})
        for f in folder.iterdir():
            self.assertNotIn(BODY, f.read_text("utf8"))
            self.assertNotIn(compact(BODY), f.read_bytes())
        args = (*base, "--out", "next", "--data-version", V, "--assets", "assets")
        self.invoke(3, "annotation-import", *args, "--input", "template/annotation-patch.json")
        self.invoke(0, "annotation-import", *args, "--input", "inbox/edited")
        self.invoke(3, "validate", "--bundle", "next", "--require-frozen", *anchor)
        for result in ("created", "no_op"):
            r = self.invoke(0, "freeze", "--bundle", "next", "--out", "done",
                            "--data-version", "1.2.0", *anchor)
            self.assertEqual(r["diagnostics"][0]["code"], result)
        frozen = ("--bundle", "done", "--require-frozen")
        self.invoke(4, "validate", *frozen)
        self.invoke(4, "validate", *frozen, "--expected-plan-sha256", "0"*64)
        self.invoke(0, "validate", *frozen, *anchor)
        self.assertEqual({f.name for f in (self.root/"done").iterdir()},
                         {"plan.json", "dataset.json", "manifest.sha256", "raw", "provenance"})

    def test_noop_conflict(self):
        self.assertEqual(self.ingest(), "created")
        self.assertEqual(self.ingest(), "no_op")
        self.ws.write("inbox/different", compact(dict(view(self.base), reason="另一份。")))
        self.denied(3, lambda: self.ingest(input="inbox/different"))
        self.denied(3, lambda: self.ingest(out="other"))
        self.denied(3, lambda: self.ingest(out="fork", data_version="1.5.0", input="inbox/different"))

    def test_assets(self):
        self.denied(4, lambda: self.ingest(assets=None))
        self.denied(4, lambda: self.ingest(assets="assets/../other"))
        (self.root/"assets/raw/color1.txt").write_bytes(b"wrong")
        self.denied(4, self.ingest)
        self.ws.write("inbox/invalid", b"HIDDEN")
        self.invoke(2, "annotation-import", "--bundle", "base", "--input", "inbox/invalid",
                    "--out", "next", "--data-version", V, "--expected-plan-sha256", self.anchor)

    def test_missing_asset(self):
        (self.root/"assets/raw/color1.txt").rename(self.root/"other")
        self.denied(4, self.ingest)

    def test_asset_collision(self):
        p = view(self.base)
        p["sources"][0]["provenance_ref"] = p["sources"][1]["provenance_ref"]
        self.ws.write("inbox/collision", compact(p))
        self.denied(3, lambda: self.ingest(input="inbox/collision"))

    def test_forged_frozen(self):
        files = apply(self.base, view(self.base))
        files["dataset.json"] = compact(dict(read(files), bundle_state="frozen"))
        self.put("forged", files)
        self.denied(3, validate, self.ws, "forged", self.anchor, True)

    def test_forged_history(self):
        files = apply(self.base, view(self.base))
        data = read(files)
        files[data["annotation_history"][0]["payload_ref"]] = b"{}"
        self.put("next", files)
        self.denied(4, validate, self.ws, "next", self.anchor)
        self.denied(4, self.ingest)

    def test_busy(self):
        with locked(self.ws, "Pigment"):
            self.denied(5, self.ingest)
        self.assertFalse((self.root/"next").exists())

    def test_token(self):
        def interfere(files):
            lock, = (self.root/"locks").iterdir()
            lock.write_bytes(b"other")
            return manifest(files)
        with patch("geo_eval.storage.build_manifest", interfere):
            self.denied(4, self.ingest)
        self.assertFalse((self.root/"next").exists())

    def test_change(self):
        def interfere(files):
            (self.root/"assets/raw/color1.txt").write_bytes(b"replaced")
            return manifest(files)
        with patch("geo_eval.storage.build_manifest", interfere):
            self.denied(4, self.ingest)
        self.assertFalse((self.root/"next").exists())

    def test_interrupt(self):
        for error in (KeyboardInterrupt, OSError):
            with patch.object(self.ws, "commit", side_effect=error):
                with self.assertRaises(error):
                    self.ingest()
            self.assertFalse((self.root/"next").exists())

    def test_ads(self):
        for name in ("assets/raw/color1.txt", "inbox/edited"):
            with open(str(self.root/name) + ":extra", "xb") as f:
                f.write(b"stream")
            self.denied(4, self.ingest)
        for op in ("annotation-export", "freeze"):
            self.denied(4, execute, self.ws, op, "base", "result:other", self.anchor, V)

    def test_limit(self):
        with (self.root/"inbox/large").open("xb") as f:
            f.truncate(FILE_LIMIT + 1)
        self.denied(5, lambda: self.ingest(input="inbox/large"))


class FurtherChecks(unittest.TestCase):
    def test_unknown_eligibility(self):
        plan = fixture()
        query = plan["queries"][0]
        query.update(recommendation_eligible="unknown", uncertainty_reasons={"recommendation_eligible": WHY})
        base = parent(plan=plan)
        p = view(base)
        for rec in ("none", "not_applicable"):
            p["run_annotations"] = [label(rec=rec)]
            with self.assertRaises(Failure):
                apply(base, p)
        p["run_annotations"] = [label(rec="unknown")]
        self.assertEqual(read(advance(apply(base, p), "2.0.0"))["bundle_state"], "frozen")

    def test_cross_answer(self):
        base = parent([observation(cites=[citation(), citation(citation_id="C2")], raw_text=BODY),
                       observation(i=2, raw_text=BODY, cites=[citation(3, run_id="R2")])])
        p = view(base)
        p["run_annotations"].append(label(2))
        for gid in ("G1", "G2"):
            p["expected_coverage"].append(dict(p["expected_coverage"][1], run_id="R2",
                                              gold_snapshot_id=gid, coverage_id=gid))
        apply(base, p)
        p["claim_evidence_links"][0].update(citation_id="C3", run_id="R2")
        with self.assertRaises(Failure):
            apply(base, p)
        p["claim_evidence_links"][0].update(citation_id="C1", run_id="R1")
        p["expected_coverage"][2].update(match_state="correct", claim_instance_ids=["Ink1"])
        with self.assertRaises(Failure):
            apply(base, p)

    def test_contradictory_coverage(self):
        base = parent()
        p = view(base)
        p["expected_coverage"][0].update(match_state="missing", claim_instance_ids=[])
        with self.assertRaises(Failure):
            apply(base, p)

    def test_pending_identity(self):
        base = parent()
        p = template(base)
        p["pending_items"][0].update(object_id="unrelated")
        with self.assertRaises(Failure):
            apply(base, p)
        p = view(base)
        p["run_annotations"][0].update(claim_inventory_complete="unknown")
        with self.assertRaises(Failure):
            apply(base, p)
        p["run_annotations"][0]["uncertainty_reasons"]["claim_inventory_complete"] = dict(
            kind="pending", reason="未核对")
        with self.assertRaises(Failure):
            apply(base, p)

    def test_duplicate_governance(self):
        base = parent()
        p = view(base)
        p["governance_reviews"].append(dict(p["governance_reviews"][0], review_snapshot_id="new",
                                              as_of="2026-02-05T08:00:00+08:00"))
        with self.assertRaises(Failure):
            apply(base, p)

    def test_capture_required(self):
        base = parent()
        p = view(base)
        p["citations"].append(citation(citation_id="Late"))
        with self.assertRaises(Failure):
            apply(base, p)
        receipt = {k: p["citations"][-1][k] for k in ("citation_id", "run_id", "displayed_url",
                    "displayed_locator", "position", "display_status")}
        path = "provenance/display-" + digest(b"Late") + ".json"
        assets = materials()
        receipt.update(raw_sha256=digest(BODY.encode()), selected_attempt_id="A.1.1")
        assets[path] = compact(receipt)
        with self.assertRaises(Failure):
            apply(base, p, assets)
        text = BODY + " " + receipt["displayed_url"]
        captured = parent([observation(raw_text=text, cites=[citation(), citation(citation_id="C2")]),
                           observation("timeout", 2)])
        q = view(captured)
        q["citations"].append(p["citations"][-1])
        assets[path] = compact(dict(receipt, raw_sha256=digest(text.encode())))
        self.assertEqual(replay(apply(captured, q, assets), None), "unanchored")

    def test_unobservable(self):
        base = parent([observation(raw_text=BODY, citation_observable="no"), observation("error", 2)])
        p = view(base)
        p.update(claim_evidence_links=[], joint_support=[], demand_assessments=[
            dict(p["demand_assessments"][0], achieved="unknown", evidence_refs=[],
                 uncertainty_reasons={"achieved": WHY})])
        p["claim_instances"][0]["verification_source_refs"] = []
        with self.assertRaises(Failure):
            apply(base, p)
        row = p["run_annotations"][0]
        row.update(citation_audit_complete="unknown")
        row["uncertainty_reasons"]["citation_audit_complete"] = WHY
        self.assertFalse(read(apply(base, p))["citations"])

    def test_uncertain_display(self):
        c = citation(display_status="uncertain")
        c["uncertainty_reasons"]["display_status"] = WHY
        base = parent([observation(raw_text=BODY, cites=[c, citation(citation_id="C2")]),
                       observation("timeout", 2)])
        p = view(base)
        p["citations"][0]["uncertainty_reasons"]["display_status"] = WHY
        with self.assertRaises(Failure) as error:
            apply(base, p)
        self.assertEqual(error.exception.code, "unsupported_evidence")

    def test_asset_reuse(self):
        base = parent()
        a = apply(base, view(base))
        q = template(a, "1.2.0")
        self.assertEqual(read(advance(a, "1.2.0", compact(q)))["annotation_version"], "1.2.0")
        assets = materials()
        assets["provenance/review.json"] = b"different"
        with self.assertRaises(Failure):
            apply(a, q, assets)
        q["sources"][1]["raw_path"] = "raw/../outside.txt"
        with self.assertRaises(Failure) as error:
            apply(a, q)
        self.assertEqual(error.exception.exit_code, 4)
