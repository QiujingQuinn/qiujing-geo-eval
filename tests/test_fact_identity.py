"""Cross-answer consistency of human fact identities. Synthetic paper samples."""

from copy import deepcopy
import unittest

from geo_eval.annotation import advance, replay
from geo_eval.planner import encode
from geo_eval.storage.manifest import manifest
from geo_eval.validation.diagnostics import Failure
from test_annotation import (BODY, NA, WHY, apply, citation, compact, digest, fixture,
                             label, observation, parent, read, template, view)


def pair(value=701, semantic="蓝砚纸样701", verdict="correct", *, plan=None, **second):
    refs = [citation(), citation(citation_id="C2", displayed_url="https://ink.invalid/2", position=2)]
    quote = str(value)
    base = parent([observation(raw_text=BODY, cites=refs),
                   observation(i=2, raw_text="标号是" + quote, **second)], plan)
    p = view(base)
    p["run_annotations"].append(label(2))
    p["claim_instances"].append(dict(p["claim_instances"][0], run_id="R2",
        claim_instance_id="Ink2", value=value, semantic_key=semantic, factual_label=verdict,
        spans=[dict(start=3, end=3+len(quote), quote=quote)], reason="第二条人工核对。"))
    p["expected_coverage"] += [
        dict(p["expected_coverage"][0], run_id="R2", coverage_id="C", match_state=verdict,
             claim_instance_ids=["Ink2"]),
        dict(p["expected_coverage"][1], run_id="R2", coverage_id="D")]
    return base, p


def independent(p):
    # No Gold relationship. Rely on separate verification references instead.
    for c in p["claim_instances"]:
        c.update(gold_snapshot_id=None, uncertainty_reasons={"gold_snapshot_id": NA})
    for row in p["expected_coverage"]:
        row.update(match_state="missing", claim_instance_ids=[])


class Identity(unittest.TestCase):
    def conflict(self, fn, *args):
        with self.assertRaises(Failure) as error:
            fn(*args)
        self.assertEqual((error.exception.exit_code, error.exception.code, error.exception.field),
                         (3, "conflict", "semantic_key"))

    def accepted(self, base, p, plan=None):
        annotated = apply(base, p)
        frozen = advance(annotated, "2.0.0")
        self.assertEqual(replay(frozen, digest(compact(plan or fixture()))), "matched")
        self.assertEqual(read(frozen)["claim_instances"], p["claim_instances"])
        return annotated

    def test_a_key_collision(self):
        base, p = pair(702, verdict="incorrect")
        self.conflict(apply, base, p)
        p["claim_instances"][1]["semantic_key"] = "蓝砚纸样702"
        self.accepted(base, p)

    def test_b_split(self):
        base, p = pair(semantic="Other-key")
        self.conflict(apply, base, p)
        p["claim_instances"].reverse()
        self.conflict(apply, base, p)

    def test_different_spans_sources_links(self):
        base, p = pair()
        first, second = p["claim_instances"]
        self.assertNotEqual(first["spans"], second["spans"])
        first["verification_source_refs"] = first["verification_source_refs"][:1]
        second["verification_source_refs"] = second["verification_source_refs"][1:]
        self.assertEqual({r["run_id"] for r in p["claim_evidence_links"]}, {"R1"})
        self.accepted(base, p)

    def test_judgments_do_not_define_identity(self):
        base, p = pair(verdict="incorrect")
        p["claim_instances"][1].update(freshness_label="current", severity="high")
        self.accepted(base, p)
        p["claim_instances"][1]["semantic_key"] = "Other-key"
        self.conflict(apply, base, p)

    def test_d30_equal_number(self):
        base, p = pair(701.0)
        self.assertIn(b'"value":701.0', compact(p))
        self.accepted(base, p)
        p["claim_instances"][1]["semantic_key"] = "Other-key"
        self.conflict(apply, base, p)

    def test_d30_types_and_exact_decimals(self):
        base, p = pair()
        independent(p)
        first, second = p["claim_instances"]
        for a, b in [(701, "701"), (1, True), (False, 0), ("true", True)]:
            with self.subTest(a=a, b=b):
                first["value"], second["value"] = a, b
                self.conflict(apply, base, p)
        from geo_eval.contract import loads
        first["value"] = loads(b"1.0000000000000000000000000000000000000001")
        second["value"] = 1
        from test_annotation import materials
        self.conflict(advance, base, "1.1.0", encode(p), lambda n, required: materials()[n])

    def test_structured_differences(self):
        plan = fixture()
        entity = plan["entities"][0]
        plan["entities"] += [dict(entity, entity_version="2.0.0"), dict(entity, entity_id="Ochre")]
        base, p = pair(plan=plan)
        independent(p)
        for field, value in (("entity_id", "Ochre"), ("entity_version", "2.0.0"),
                             ("predicate", "shade2"), ("unit", "ml"), ("qualifiers", "canvas")):
            with self.subTest(field=field):
                q = deepcopy(p)
                q["claim_instances"][1][field] = value
                self.conflict(apply, base, q)
                q["claim_instances"][1]["semantic_key"] = "Another"
                self.accepted(base, q, plan)

    def test_no_gold_same_known_scope(self):
        base, p = pair(semantic="Other-key")
        independent(p)
        self.conflict(apply, base, p)

    def test_utc_instant_and_time_boundary(self):
        base, p = pair(semantic="Other-key", timestamp="2026-02-01T00:00:00Z")
        self.conflict(apply, base, p)
        base, p = pair(semantic="Later", timestamp="2026-02-01T01:00:00Z")
        self.conflict(apply, base, p)

    def test_same_gold_different_observation_times(self):
        base, p = pair(timestamp="2026-02-01T01:00:00Z")
        before = manifest(base)
        annotated = self.accepted(base, p)
        self.assertEqual(manifest(base), before)
        self.assertTrue(all(annotated[n] == body for n, body in base.items() if n != "dataset.json"))

    def test_no_gold_different_observation_times(self):
        base, p = pair(semantic="Later", timestamp="2026-02-01T01:00:00Z")
        independent(p)
        self.accepted(base, p)

    def test_unconfirmed_gold_does_not_establish_common_period(self):
        plan = fixture()
        gold = plan["gold_snapshots"][0]
        gold["validity_state"] = "unknown"
        gold["uncertainty_reasons"]["validity_state"] = WHY
        for slot in plan["slots"]:
            slot["expected_facts_state"] = "unknown"
            slot["uncertainty_reasons"]["expected_facts_state"] = WHY
        base, p = pair(semantic="Later", timestamp="2026-02-01T01:00:00Z", plan=plan)
        for claim in p["claim_instances"]:
            claim["factual_label"] = "ambiguous"
        for row in p["expected_coverage"]:
            if row["gold_snapshot_id"] == "G1":
                row.update(match_state="unknown", uncertainty_reasons={"match_state": WHY})
        self.accepted(base, p, plan)

    def test_gold_version_change_at_validity_boundary(self):
        plan = fixture()
        boundary = "2026-02-01T01:00:00Z"
        gold = plan["gold_snapshots"][0]
        plan["gold_snapshots"].append(dict(gold, gold_snapshot_id="G3", claim_version="2.0.0",
                                           valid_from=boundary))
        gold["valid_to"] = boundary
        plan["slots"][1]["gold_snapshot_ids"] = ["G2", "G3"]
        base, p = pair(semantic="LaterVersion", timestamp=boundary, plan=plan)
        p["claim_instances"][1]["gold_snapshot_id"] = "G3"
        p["expected_coverage"][2]["gold_snapshot_id"] = "G3"
        self.accepted(base, p, plan)

    def test_gold_version_boundary(self):
        plan = fixture()
        gold = plan["gold_snapshots"][0]
        plan["gold_snapshots"].append(dict(gold, gold_snapshot_id="G3", claim_version="2.0.0"))
        plan["slots"][1]["gold_snapshot_ids"] = ["G2", "G3"]
        base, p = pair(semantic="LaterVersion", plan=plan)
        p["claim_instances"][1]["gold_snapshot_id"] = "G3"
        p["expected_coverage"][2]["gold_snapshot_id"] = "G3"
        self.accepted(base, p, plan)

    def test_group_boundary_but_global_key(self):
        plan = fixture()
        plan["conditions"].append(dict(plan["conditions"][0], condition_id="Desk", platform="Desk"))
        plan["slots"][1]["condition_id"] = "Desk"
        base, p = pair(semantic="DeskKey", plan=plan)
        self.accepted(base, p, plan)
        self.conflict(apply, *pair(702, verdict="incorrect", plan=plan))

    def test_unknown_subject_or_unit(self):
        base, p = pair(semantic="Other-key")
        independent(p)
        for fields in (["entity_id", "entity_version"], ["unit"]):
            q = deepcopy(p)
            for c in q["claim_instances"]:
                c["factual_label"] = "ambiguous"
                for field in fields:
                    c[field] = None
                    c["uncertainty_reasons"][field] = WHY
            self.accepted(base, q)

    def test_manual_qualifiers(self):
        base, p = pair(semantic="Other-key")
        independent(p)
        p["claim_instances"][1]["qualifiers"] = "纸质样本，范围待辨"
        self.accepted(base, p)

    def test_immutable_parent_and_replacement(self):
        base, p = pair()
        original = manifest(base)
        a = apply(base, p)
        before = manifest(a)
        q = template(a, "1.2.0")
        q["claim_instances"][1]["semantic_key"] = "New"
        with self.assertRaises(Failure):
            apply(a, q)
        q["claim_instances"][1].update(claim_instance_id="Revised", semantic_key="蓝砚纸样701")
        q["withdrawals"] = [dict(object_type="claim_instance", object_id="Ink2", reason="重录。")]
        q["expected_coverage"][2]["claim_instance_ids"] = ["Revised"]
        b = apply(a, q)
        self.assertEqual(replay(b, digest(compact(fixture()))), "matched")
        self.assertEqual((manifest(base), manifest(a)), (original, before))
        self.assertTrue(all(b[n] == body for n, body in a.items() if n != "dataset.json"))

    def test_direct_freeze_and_replay(self):
        base, p = pair()
        a = apply(base, p)
        data = read(a)
        data["claim_instances"][1]["semantic_key"] = "Other-key"
        forged = {**a, "dataset.json": compact(data)}
        self.conflict(advance, forged, "2.0.0")
        # Rewrite original patch too. Replaying the transition must reject the
        # conflicting identity before comparing generated event bytes.
        name, = [name for name in a if name.endswith(".patch.json")]
        p["claim_instances"][1]["semantic_key"] = "Other-key"
        forged[name] = compact(p)
        self.conflict(replay, forged, digest(compact(fixture())))
