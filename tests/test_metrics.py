"""Original paper-dot vectors. Tiny projections isolate arithmetic from replay."""

import unittest
from decimal import Decimal as D, localcontext, Inexact
from fractions import Fraction
from hashlib import sha256

import test_annotation as ink
from geo_eval.annotation import advance
from geo_eval.citation import audit, matches
from geo_eval.contract import loads
from geo_eval.metrics.core import Records, group, rounded
from geo_eval.metrics.dimensions import accuracy, coverage, outdated, overdue, visibility
from geo_eval.metrics.scopes import study
from geo_eval.metrics.stability import dispersion, jaccard, temporal_sd
from geo_eval.metrics.view import _project
from geo_eval.metrics.weighted import recover_weighted
from geo_eval.planner import encode
from geo_eval.scoring import score, verified_view, validate_records
from geo_eval.storage.manifest import manifest
from geo_eval.validation.diagnostics import Failure

MR = "visibility.mention_rate"
WV = "visibility.weighted_visibility"
REC = "visibility.explicit_recommendation_rate"
CR = "coverage.claim_recall"
QC = "coverage.query_coverage"
FA = "accuracy.factual_accuracy"
UR = "accuracy.unknown_rate"
CIR, TSR, CSR, CUR, ECC, CQ = ("citation." + k for k in (
    "presence_rate", "target_source_rate", "support_rate", "unknown_rate",
    "evidence_coverage", "quality_summary"))
OAR = "freshness.outdated_answer_rate"
OR = "freshness.overdue_review_rate"
NOW = "2026-04-10T00:00:00Z"
PAST = "2026-04-09T00:00:00Z"
TARGET = dict(exact_urls=["https://paper.invalid/a?q=2"], exact_hosts=["example.invalid"],
              match_policy="exact_host_or_url", redirect_policy="displayed_only", set_id="Set")


def dots(labels="y"):
    plan = dict(study_id="Dots", slots=[], queries=[], gold_snapshots=[], demand_rules=[],
                risk_rules=[], target_source_sets=[TARGET.copy()], demand_population_state="no",
                analysis_policy=dict(appearance_weights=dict(absent="0", passing="0.2",
                                                             substantive="1")))
    data = dict(plan=plan, runs=[], attempts=[], run_annotations=[], claim_instances=[],
                expected_coverage=[], sources=[], citations=[], claim_evidence_links=[],
                joint_support=[], governance_population_state="no", governance_reviews=[],
                demand_assessments=[])
    for i, mark in enumerate(labels):
        sid, rid = f"S{i}", f"R{i}"
        plan["slots"].append(dict(slot_id=sid, query_id="Dots", query_version="1.0.0",
                                  condition_id="Paper", risk_rule_id=None, gold_snapshot_ids=[],
                                  target_source_set_id="Set", expected_facts_state="yes"))
        data["runs"].append(dict(run_id=rid, slot_id=sid, run_status="success",
                                 citation_observable="yes", capture_complete="yes", timestamp=NOW))
        data["attempts"].append(dict(attempt_id=f"A{i}", slot_id=sid, status="success"))
        data["run_annotations"].append(dict(run_id=rid, claim_inventory_complete="yes",
            mention=dict(y="yes", n="no", u="unknown")[mark], citation_audit_complete="yes",
            recommendation="unknown" if mark == "u" else "none",
            appearance=dict(y="substantive", n="absent", u="unknown")[mark]))
    plan["queries"].append(dict(query_id="Dots", query_version="1.0.0", core_query_id="Core",
                                recommendation_eligible="yes"))
    return data


def fact(data, rid=0, **fields):
    i = len(data["claim_instances"])
    row = dict(claim_instance_id=f"F{i}", run_id=f"R{rid}", severity="low",
               requires_evidence="yes", semantic_key=f"Dot{i}", factual_label="correct",
               freshness_label="current", gold_snapshot_id="G0")
    row.update(fields)
    data["claim_instances"].append(row)
    return row


def edge(data, fid, label):
    i = len(data["citations"])
    data["citations"].append(dict(citation_id=f"C{i}", run_id="R0", display_status="displayed",
        displayed_url="https://example.invalid/", final_url=None, evidence_id="E", evidence_version="1"))
    data["claim_evidence_links"].append(dict(run_id="R0", link_id=f"L{i}", citation_id=f"C{i}",
        claim_instance_id=f"F{fid}", relation_label=label))
    data["sources"] = [dict(evidence_id="E", evidence_version="1", available="yes", access_scope="synthetic")]


def demand(data, weights, labels):
    data["plan"]["demand_population_state"] = "yes"
    for i, (w, label) in enumerate(zip(weights, labels, strict=True)):
        data["plan"]["demand_rules"].append(dict(core_query_id=f"D{i}", weight=w))
        data["demand_assessments"].append(dict(core_query_id=f"D{i}", achieved=label))


def rule(data, name="Check", metric=MR, limit="0.8", accepted="exact", critical=()):
    config = dict(risk_rule_id=name, applicable_metrics=[metric], critical_claim_ids=list(critical),
                  thresholds=[dict(metric_id=metric, operator="gte", limit=limit,
                                   accepted_measure=accepted)])
    data["plan"]["risk_rules"].append(config)
    for slot in data["plan"]["slots"]:
        if not slot["risk_rule_id"]:
            slot["risk_rule_id"] = name
    return config


def records(data):
    return Records(group("study", [s["slot_id"] for s in data["plan"]["slots"]]))


class Math(unittest.TestCase):
    def calculate(self, data, *functions):
        view = _project(data)
        out = records(data)
        for fn in functions:
            args = {audit: (view, view.samples), coverage: (view, view.samples, view.samples),
                    overdue: (view,), visibility: (view.samples, view.plan["analysis_policy"])}
            fn(out, *args.get(fn, (view.samples,)))
        validate_records([out], [])
        return out

    def ratio(self, out, key, n, d, value, status="measured", reason=None):
        row = out.metrics[key]
        self.assertEqual((row["numerator"], row["denominator"], row["value"], row["status"]),
                         (n, d, D(value) if value is not None else None, status))
        if reason:
            self.assertIn(reason, row["reason_codes"])
        parts = [r for r in out.details if r["role"] == "included" and r["metric_id"] == key]
        if d is not None and key != CQ:
            self.assertEqual(sum(Fraction(p["denominator"]) for p in parts), d)
            if n is not None:
                self.assertEqual(sum(Fraction(p["numerator"] or 0) for p in parts), n)
        return row

    def test_v01(self):
        out = self.calculate(dots("y"*126+"n"*74), visibility)
        self.ratio(out, MR, 126, 200, ".63")
        self.assertEqual({r["unit_ids"][0] for r in out.details if r["metric_id"] == MR
                          and r["role"] == "included"}, {f"R{i}" for i in range(200)})

    def test_v02_v17_v28(self):
        data = dots("yynnnu")
        rule(data, "A")
        rule(data, "B")
        for slot in data["plan"]["slots"][2:]:
            slot["risk_rule_id"] = "B"
        rows, gates = study(_project(data))
        validate_records(rows, gates)
        m = self.ratio(rows[0], MR, None, 6, None, "unknown", "unknown_label")
        self.assertEqual([m[k] for k in ("lower_bound", "upper_bound", "conditional_value",
                                         "known_count", "unknown_count")],
                         [D(".333333333333"), D(".5"), D(".4"), 5, 1])
        self.assertEqual([r["numerator"] for r in rows[0].details if r["metric_id"] == MR
                          and r["role"] == "included"], [1, 1, 0, 0, 0, None])
        self.assertFalse(any(k.startswith(("legacy.", "camr.")) for k in rows[0].metrics))
        self.assertEqual([(g["risk_rule_id"], g["status"]) for g in gates],
                         [("A", "pass"), ("B", "pending")])
        self.assertEqual(rows[2].scope["slot_ids"], ["S0", "S1"])
        self.assertEqual(rows[3].scope["member_group_ids"], [rows[0].gid])
        self.ratio(rows[2], MR, 2, 2, "1")
        self.ratio(rows[3], MR, None, 4, None, "unknown")

    def test_v03(self):
        data = dots()
        for label in ["correct"]*7+["incorrect", "unsupported", "ambiguous"]:
            fact(data, factual_label=label)
        out = self.calculate(data, accuracy)
        self.ratio(out, FA, 7, 8, ".875", reason="undecided")
        self.ratio(out, UR, 2, 10, ".2")
        self.ratio(out, "accuracy.decision_coverage", 8, 10, ".8")
        self.ratio(out, "accuracy.confirmed_correct_rate", 7, 10, ".7")

    def test_v04(self):
        data = dots()
        for i in range(5):
            fact(data)
        for i in range(8):
            edge(data, i % 3, "supports")
        for fid, label in [(3, "contradicts"), (3, "unrelated"), (4, "unknown")]:
            edge(data, fid, label)
        out = self.calculate(data, audit)
        self.ratio(out, CSR, 8, 10, ".8")
        self.ratio(out, CUR, 1, 11, ".090909090909")
        self.ratio(out, ECC, 3, 5, ".6", "confirmed_only", "unknown_label")
        self.ratio(out, CQ, 24, 35, ".685714285714", "confirmed_only")
        self.assertTrue({"contradicts", "unrelated", "unknown_support"} <= {r["code"] for r in out.issues})

    def test_v05_zero_and_null(self):
        data = dots()
        fact(data)
        edge(data, 0, "unrelated")
        self.ratio(self.calculate(data, audit), CQ, 0, 1, 0, "confirmed_only")
        data["claim_evidence_links"][0]["relation_label"] = "unknown"
        data["sources"][0]["available"] = "no"
        out = self.calculate(data, audit)
        self.ratio(out, CUR, 1, 1, 1)
        self.ratio(out, CSR, 0, 0, None, "not_applicable", "empty_denominator")
        self.ratio(out, CQ, None, None, None, "not_applicable", "component_unavailable")
        self.assertIn("source_unavailable", {r["code"] for r in out.issues})

    def test_v06(self):
        data = dots()
        for _ in range(2):
            fact(data)
            edge(data, 0, "partially_supports")
        for i in range(2):
            data["joint_support"].append(dict(joint_id=f"J{i}", run_id="R0",
                                         claim_instance_id="F0", state="sufficient"))
        out = self.calculate(data, audit)
        self.ratio(out, CSR, 0, 2, 0)
        self.ratio(out, CUR, 0, 2, 0)
        self.ratio(out, ECC, 1, 2, ".5", "confirmed_only")
        self.ratio(out, CQ, 0, 1, 0, "confirmed_only")
        self.assertEqual({r["object_id"] for r in out.issues if r["code"] == "joint_sufficient"},
                         {"J0", "J1"})

    def test_v07(self):
        data = dots("ynnyy")
        data["runs"][3]["run_status"] = "zero_result"
        data["runs"][4]["run_status"] = "refusal"
        data["plan"]["gold_snapshots"] = [dict(gold_snapshot_id="G0", validity_state="yes",
            valid_from=PAST, valid_to=None, channel_scope=None)]
        for i, state in enumerate(["correct"]*3+["missing", "unknown"]):
            data["expected_coverage"].append(dict(run_id=f"R{i}", gold_snapshot_id="G0",
                                                   match_state=state, coverage_id=f"K{i}"))
        demand(data, ["1"]*10, ["yes"]*8+["no"]*2)
        out = self.calculate(data, coverage)
        self.ratio(out, CR, 3, 5, ".6", "confirmed_only", "unknown_label")
        self.ratio(out, QC, 8, 10, ".8")

    def test_v08(self):
        data = dots("y"*7+"n"*3)
        for i, keys in enumerate(("ab", "bc")):
            for key in keys:
                fact(data, i, semantic_key=key, factual_label="incorrect")
        samples = _project(data).samples
        out = records(data)
        self.assertEqual(dispersion(out, samples)["value"], D(".458257569496"))
        jaccard(out, *samples[:2])
        self.ratio(out, "stability.fact_jaccard", 1, 3, ".333333333333")
        windows = [("W1", "same", Fraction(1, 5)), ("W2", "same", Fraction(2, 5))]
        self.assertEqual(temporal_sd(out, windows)["value"], D(".141421356237"))
        self.assertIn(D(".3"), [d["value"] for d in out.details if d["label"] == "mean"])
        validate_records([out], [])

    def test_stability_boundaries(self):
        data = dots("yu")
        def pair():
            out = records(data)
            row = jaccard(out, *_project(data).samples)
            validate_records([out], [])
            self.assertEqual(out.details[0]["unit_ids"], ["R0", "R1"])
            return row
        self.assertEqual(pair()["status"], "not_applicable")
        fact(data)
        self.assertEqual(pair()["value"], 0)
        data["run_annotations"][1]["claim_inventory_complete"] = "unknown"
        self.assertEqual(pair()["reason_codes"], ["inventory_incomplete"])
        data["plan"]["slots"][1]["gold_snapshot_ids"] = ["OtherVersion"]
        self.assertEqual(pair()["reason_codes"], ["incomparable"])
        for marks, status in [("y", "not_applicable"), ("yu", "unknown")]:
            self.assertEqual(dispersion(records(data), _project(dots(marks)).samples)["status"], status)
        w = ("X", "v1", 1)
        for extra, status in [([], "not_applicable"), ([("Y", "v1", None)], "unknown"),
                              ([("Y", "v2", 1)], "unknown")]:
            self.assertEqual(temporal_sd(records(data), [w]+extra)["status"], status)

    def test_v09(self):
        data = dots("y"*200)
        for i in range(200):
            fact(data, i, freshness_label="outdated" if i < 18 else "historical")
        fact(data, 0, freshness_label="outdated")
        data["governance_population_state"] = "yes"
        for i in range(1000):
            data["governance_reviews"].append(dict(review_snapshot_id=f"G{i}", active="yes",
                monitored="yes", next_review_at=PAST if i < 70 else NOW, as_of=NOW,
                review_state="incomplete"))
        out = self.calculate(data, overdue, outdated)
        self.ratio(out, OR, 70, 1000, ".07")
        self.ratio(out, OAR, 18, 200, ".09")

    def test_v11_v20(self):
        data = dots()
        data["runs"][0]["run_status"] = data["attempts"][0]["status"] = "timeout"
        data["attempts"].append(dict(slot_id="S0", attempt_id="Retry", status="success"))
        rows, gates = study(_project(data))
        validate_records(rows, gates)
        self.ratio(rows[0], MR, 0, 0, None, "not_applicable")
        self.ratio(rows[0], "ops.valid_per_attempted", 0, 1, 0)
        self.ratio(rows[0], "ops.technical_failure_rate", 1, 1, 1)
        self.assertEqual(rows[0].metrics["ops.attempt_event_count"]["value"], 2)
        self.assertEqual(gates[0]["status"], "not_configured")
        data = dots("u")
        fact(data, factual_label="ambiguous")
        out = self.calculate(data, accuracy, visibility)
        self.ratio(out, FA, 0, 0, None, "not_applicable")
        self.ratio(out, UR, 1, 1, 1)
        self.ratio(out, MR, None, 1, None, "unknown")

    def test_v12(self):
        data = dots()
        rule(data, critical=["Dot"])
        data["plan"]["gold_snapshots"] = [dict(gold_snapshot_id="G0", claim_id="Dot")]
        f = fact(data, factual_label="incorrect", severity="critical")
        rows, gates = study(_project(data))
        validate_records(rows, gates)
        self.ratio(rows[0], MR, 1, 1, 1)
        self.assertEqual(rows[0].metrics["accuracy.severe_error_count"]["value"], 1)
        self.assertEqual(gates[0]["status"], "fail")
        self.assertEqual(gates[0]["claim_instance_ids"], ["F0"])
        f["severity"] = "unknown"
        rows, gates = study(_project(data))
        self.assertIsNone(rows[0].metrics["accuracy.severe_error_count"]["value"])
        self.assertEqual(gates[0]["status"], "pending")

    def test_confirmed_gate(self):
        data = dots()
        fact(data)
        t = rule(data, metric=ECC, limit="0")["thresholds"][0]
        for measure, limit, status in [("exact", "0", "pending"),
                                       ("confirmed_proportion", "0", "pass"),
                                       ("confirmed_proportion", "1", "fail")]:
            t.update(accepted_measure=measure, limit=limit)
            rows, gates = study(_project(data))
            validate_records(rows, gates)
            self.assertEqual(gates[0]["status"], status)

    def test_v13(self):
        data = dots()
        data["plan"]["queries"][0]["recommendation_eligible"] = "unknown"
        row = self.ratio(self.calculate(data, visibility), REC, None, None, None,
                         "unknown", "eligible_unknown")
        self.assertEqual(row["unknown_applicability_count"], 1)
        self.assertIsNone(row["upper_bound"])

    def test_manual_refusal_zero_and_recommendation(self):
        data = dots("yyyyyn")
        for a, label in zip(data["run_annotations"],
                             ["explicit", "conditional", "negative", "neutral", "none", "none"]):
            a["recommendation"] = label
        data["runs"][0]["run_status"] = "refusal"
        data["runs"][1]["run_status"] = "zero_result"
        rows, _ = study(_project(data))
        self.ratio(rows[0], REC, 1, 6, ".166666666667")
        self.ratio(rows[0], MR, 5, 6, ".833333333333")

    def test_v14(self):
        data = dots("yn")
        data["runs"][1]["citation_observable"] = "no"
        fact(data)
        fact(data, 1)
        out = self.calculate(data, audit)
        self.ratio(out, ECC, 0, 1, 0, "confirmed_only")
        self.ratio(out, CSR, 0, 0, None, "not_applicable")
        self.ratio(out, CIR, 0, 1, 0, reason="unobservable")
        self.assertIn(("F0", "no_displayed_attribution"),
                      {(i["object_id"], i["code"]) for i in out.issues})

    def test_v15(self):
        data = dots()
        fact(data)
        data["run_annotations"][0]["claim_inventory_complete"] = "unknown"
        out = self.calculate(data, accuracy, audit, outdated)
        for k in (FA, UR, ECC, OAR):
            self.ratio(out, k, None, None, None, "unknown", "uncertain_population")
        self.assertEqual(out.metrics[FA]["conditional_value"], 1)
        self.assertEqual(out.metrics[UR]["conditional_value"], 0)

    def test_v16(self):
        for url, exact, sub in [
            ("https://example.invalid/q", "yes", "yes"),
            ("https://notexample.invalid/q", "no", "no"),
            ("https://sub.example.invalid/q", "no", "yes"),
            ("https://paper.invalid/a?q=2", "yes", "yes"),
            ("https://paper.invalid/a?q=2#x", "no", "no"), (None, "unknown", "unknown")]:
            c = dict(displayed_url=url, final_url="https://example.invalid/")
            self.assertEqual(matches(c, TARGET), exact)
            self.assertEqual(matches(c, dict(TARGET, match_policy="host_and_subdomains_or_url")), sub)
            self.assertEqual(matches(c, dict(TARGET, redirect_policy="displayed_or_recorded_final")), "yes")

    def test_display_scope(self):
        data = dots()
        data["citations"].append(dict(run_id="R0", citation_id="C0", display_status="uncertain",
                                      evidence_id=None, evidence_version=None))
        out = self.calculate(data, audit)
        for key in (CIR, TSR):
            self.ratio(out, key, None, 1, None, "unknown")
        data["plan"]["target_source_sets"] = []
        data["runs"][0]["capture_complete"] = "no"
        out = self.calculate(data, audit)
        self.ratio(out, TSR, 0, 0, None, "not_applicable", "no_target_set")
        self.ratio(out, CIR, None, None, None, "unknown", "observation_incomplete")
        data["runs"][0]["capture_complete"] = "yes"
        data["run_annotations"][0]["citation_audit_complete"] = "unknown"
        self.ratio(self.calculate(data, audit), CSR, None, None, None, "unknown", "audit_incomplete")

    def test_v21(self):
        data = dots("yy")
        fact(data)
        for i in range(2):
            fact(data, i, freshness_label="unknown")
        row = self.ratio(self.calculate(data, outdated), OAR, None, 1, None,
                         "unknown", "only_unknown")
        self.assertEqual((row["lower_bound"], row["upper_bound"]), (0, 1))

    def test_governance(self):
        data = dots()
        data["governance_population_state"] = "yes"
        r = dict(review_snapshot_id="G", monitored="yes", active="yes", next_review_at=PAST,
                 as_of=NOW, review_state="complete")
        data["governance_reviews"].append(r)
        self.ratio(self.calculate(data, overdue), OR, 0, 1, 0)
        r["review_state"] = "unknown"
        self.ratio(self.calculate(data, overdue), OR, None, 1, None, "unknown")
        r["active"] = "unknown"
        self.ratio(self.calculate(data, overdue), OR, None, None, None, "unknown")
        data["governance_population_state"] = "unknown"
        self.ratio(self.calculate(data, overdue), OR, None, None, None,
                   "unknown", "governance_population_unknown")

    def test_weighted_unknown(self):
        data = dots()
        demand(data, ["2", "3"], ["yes", "unknown"])
        row = self.ratio(self.calculate(data, coverage), QC, None, 5, None, "unknown")
        self.assertEqual([row[k] for k in ("lower_bound", "upper_bound", "conditional_value")],
                         [D(".4"), 1, 1])

    def test_d30_weights(self):
        for w in ("0."+"0"*63+"1", "9"*60, "0."+"0"*64+"1", "1"+"0"*130):
            data = dots()
            demand(data, [w, w], ["yes", "no"])
            row = self.calculate(data, coverage).metrics[QC]
            self.assertEqual(row["value"], D(".5"))
            if len(w) in (67, 131):
                self.assertIn("outside_d30", row["reason_codes"])
                self.assertIsNone(row["numerator"])
            else:
                self.assertEqual(row["numerator"], D(w))
                self.assertEqual(row["denominator"], Fraction(D(w))*2)
            self.assertEqual(loads(encode(row)), row)

    def test_v30(self):
        data = dots()
        data["run_annotations"][0]["appearance"] = "passing"
        data["plan"]["analysis_policy"]["appearance_weights"]["passing"] = "0.1234567890125"
        t = rule(data, metric=WV, limit="0.123456789012")["thresholds"][0]
        t["operator"] = "lte"
        with localcontext() as ctx:
            ctx.prec = 2
            ctx.traps[Inexact] = True
            self.assertEqual(rounded(D(".1234567890135")), D(".123456789014"))
            rows, gates = study(_project(data))
            self.assertEqual(gates[0]["status"], "pass")
            self.assertEqual(rows[0].metrics[WV]["value"], D(".123456789012"))
            s = _project(dots("yyn")).samples
            self.assertEqual(dispersion(records(data), s)["value"], D(".471404520791"))
        t["limit"] = "0.123456789011"
        self.assertEqual(study(_project(data))[1][0]["status"], "fail")

    def test_v22_boundary(self):
        parent = ink.parent()
        draft = ink.apply(parent, ink.view(parent))
        frozen = advance(draft, "2.0.0")
        h = sha256(parent["plan.json"]).hexdigest()
        m = sha256(manifest(frozen)).hexdigest()
        for files, anchor in [(parent, h), (draft, h), (frozen, "0"*64),
                              (dict(frozen, **{"dataset.json": frozen["dataset.json"]+b" "}), h)]:
            with self.assertRaises(Failure):
                verified_view(files, anchor, sha256(manifest(files)).hexdigest())
        _, view = verified_view(frozen, h, m)
        with self.assertRaises(TypeError):
            view.samples[0].annotation["mention"] = "no"
        _, rows, gates = score(frozen, h, m)
        self.ratio(rows[0], CSR, 0, 2, 0)
        self.ratio(rows[0], ECC, 1, 1, 1, "confirmed_only")
        self.assertEqual(sha256(manifest(frozen)).hexdigest(), m)
        self.assertEqual(gates[0]["status"], "pass")

    def test_unrounded_components(self):
        data = dots()
        for _ in range(2):
            fact(data)
        for label in ("supports", "partially_supports", "unrelated"):
            edge(data, 0, label)
        out = self.calculate(data, audit)
        self.ratio(out, CQ, 2, 5, ".4", "confirmed_only")
        out.metrics[CSR]["denominator"] = 6
        out.metrics[CSR]["value"] = D(".166666666667")
        for d in out.details:
            if d["metric_id"] == CSR and d["role"] == "aggregate":
                d["value"] = D(".166666666667")
        with self.assertRaises(Failure):
            validate_records([out], [])

    def test_exclusions_and_eligibility(self):
        data = dots("yy")
        fact(data, requires_evidence="unknown")
        fact(data, 1)
        row = self.ratio(self.calculate(data, audit), ECC, None, None, None,
                         "unknown", "requires_unknown")
        self.assertEqual(row["conditional_value"], 0)
        self.assertIsNone(row["lower_bound"])
        data["plan"]["slots"][1]["expected_facts_state"] = "unknown"
        out = self.calculate(data, coverage)
        self.ratio(out, CR, None, None, None, "unknown", "expected_set_unknown")
        self.ratio(out, QC, 0, 0, None, "not_applicable")

    def test_v30_mention_threshold(self):
        data = dots("ynn")
        threshold = rule(data, limit="0.333333333333")["thresholds"][0]
        threshold["operator"] = "lte"
        rows, gates = study(_project(data))
        self.assertEqual(gates[0]["status"], "pass")
        self.assertIn(b'"value":0.333333333333', encode(rows[0].metrics[MR]))

    def test_v05_null_with_positive_coverage(self):
        # Isolate the harmonic mean when only one component is available.
        from geo_eval.citation import quality
        out = records(dots())
        a = dict(status="not_applicable", metric_id=CSR, value=None)
        b = dict(status="confirmed_only", metric_id=ECC, value=D(".6"))
        row = quality(out, a, b)
        self.assertEqual((row["value"], row["status"]), (None, "not_applicable"))
        validate_records([out], [])

    def test_mixed_gate_shared_core(self):
        data = dots("yy")
        demand(data, ["1"], ["yes"])
        data["plan"]["queries"][0]["core_query_id"] = "D0"
        rule(data, metric=QC)
        data["plan"]["slots"][1]["risk_rule_id"] = None
        rows, gates = study(_project(data))
        validate_records(rows, gates)
        self.ratio(rows[0], QC, 1, 1, 1)
        self.ratio(rows[2], QC, None, None, None, "unknown", "shared_demand_scope")
        self.assertEqual([g["status"] for g in gates], ["pending", "not_configured"])

    def test_exact_weight_conflict_frozen(self):
        plan = ink.fixture()
        plan["demand_rules"][0]["weight"] = "0."+"0"*64+"1"
        parent = ink.parent(plan=plan)
        frozen = advance(ink.apply(parent, ink.view(parent)), "2.0.0")
        _, rows, _ = score(frozen, sha256(parent["plan.json"]).hexdigest(),
                           sha256(manifest(frozen)).hexdigest())
        row = rows[0].metrics[QC]
        self.assertEqual(row["value"], 1)
        self.assertIn("outside_d30", row["reason_codes"])
        self.assertIsNone(row["denominator"])
        self.assertIsNone(row["numerator"])
        self.assertEqual((row["status"], row["known_count"], row["unknown_count"]),
                         ("measured", 1, 0))
        _, view = verified_view(frozen, sha256(ink.compact(plan)).hexdigest(),
                                sha256(manifest(frozen)).hexdigest())
        proof = recover_weighted(view, rows[0].scope, QC)
        tiny = Fraction(1, 10**65)
        self.assertEqual(proof.totals(), (tiny, tiny, 0, 0, 0))
        self.assertEqual((proof.parts[0].identity, proof.parts[0].weight), ("Hue", tiny))
        # Reconstruct solely from the verified current view and public records.
        for r in rows:
            r._weighted.clear()
            r.metrics = loads(encode(r.metrics))
            r.details = loads(encode(r.details))
        validate_records(rows, [], view=view)
        detail = next(d for d in rows[0].details if d["metric_id"] == QC
                      and d["role"] == "included")
        self.assertEqual((detail["weight"], detail["numerator"], detail["denominator"]),
                         (None, None, None))
        self.assertEqual(detail["reason_codes"], ["outside_d30"])
        detail["weight"] = 0
        with self.assertRaises(Failure):
            validate_records(rows, [], view=view)
        with self.assertRaises(Failure):
            loads(plan["demand_rules"][0]["weight"].encode())
