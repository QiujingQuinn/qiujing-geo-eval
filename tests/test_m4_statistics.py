"""Independent synthetic vectors for full Plan scheduling."""

import unittest
from decimal import Decimal as D
from itertools import combinations

from geo_eval.metrics.groups import calculate
from geo_eval.metrics.statistics import DESIGN, J, SD, wilson
from geo_eval.metrics.view import _project
from geo_eval.scoring import validate_records
from geo_eval.validation.diagnostics import Failure
from test_fixture import fixture
from test_metrics import dots, fact, rule, MR, WV, QC

DISP = "stability.repeated_mention_dispersion"


def paper(labels="yn"):
    data = dots(labels)
    plan = data["plan"]
    base = fixture()
    plan.update(conditions=base["conditions"], analysis_policy=base["analysis_policy"])
    plan["queries"][0] = dict(base["queries"][0], **plan["queries"][0])
    for s in plan["slots"]:
        s.update(condition_id="Bench", uncertainty_reasons={})
    return data


def split(data, at, by_core=False):
    p = data["plan"]
    if by_core:
        p["queries"].append(dict(p["queries"][0], core_query_id="Next", query_id="Next"))
    else:
        p["conditions"].append(dict(p["conditions"][0], condition_id="Then", window_id="Later",
                                    window_start="2026-02-02T00:00:00Z",
                                    window_end="2026-02-03T00:00:00Z"))
    for s in p["slots"][at:]:
        s.update(query_id="Next") if by_core else s.update(condition_id="Then")
    return data


def pick(rows, kind):
    return next(r for r in rows if r.scope["group_type"] == kind
                and "risk_rule_id" not in r.scope["group_keys"])


def compute(data, check=True):
    view = _project(data)
    records, gates = calculate(view)
    if check:
        for r in records:
            r._weighted.clear()
        validate_records(records, gates, view=view, complete=True)
    return records, gates


def metric(data, kind, key):
    return pick(compute(data, False)[0], kind).metrics[key]


class Vectors(unittest.TestCase):
    def test_v08(self):
        data = paper("yyyyyyynnn")
        rows, _ = compute(data)
        r = pick(rows, "repeat")
        self.assertEqual(r.metrics[DISP]["value"], D(".458257569496"))
        self.assertEqual(r.scope["group_values"], ["Core", "Dots", "1.0.0", "Bench", "Day"])
        self.assertEqual(len(r.scope["slot_ids"]), 10)
        self.assertEqual(len(rows), 6)

    def test_fixed_failure_and_unrun(self):
        d = paper("yyyy")
        d["runs"][2]["run_status"] = "timeout"
        d["runs"][3]["run_status"] = "not_run"
        rows, _ = compute(d)
        out = pick(rows, "repeat")
        self.assertEqual(out.metrics[MR]["value"], 1)
        self.assertEqual(out.metrics[DISP]["eligible_count"], 2)
        self.assertEqual(len(out.scope["slot_ids"]), 4)
        counts = {x["label"]: x["value"] for x in out.details if x["metric_id"] == J}
        self.assertEqual((counts["planned_pairs"], counts["actual_pairs"]), (6, 1))

    def test_stable_negative(self):
        rows, _ = compute(paper("nn"))
        out = pick(rows, "repeat")
        self.assertEqual((out.metrics[DISP]["value"], out.metrics[MR]["value"]), (0, 0))

    def test_one_third(self):
        data = paper()
        for i, keys in enumerate(("ab", "bc")):
            for key in keys:
                fact(data, i, semantic_key=key, factual_label="incorrect")
        self.assertEqual(metric(data, "repeat", J)["value"], D(".333333333333"))

    def test_empty_union(self):
        records, _ = compute(paper())
        out = pick(records, "repeat")
        pair = next(d for d in out.details if d["unit_type"] == "pair")
        self.assertEqual(out.metrics[J]["status"], "not_applicable")
        self.assertEqual((pair["role"], pair["numerator"], pair["denominator"]),
                         ("excluded", None, None))

    def test_equal_mean_single_empty_unknown(self):
        d = paper("yyyn")
        for i, keys in enumerate(("a", "ab", "b")):
            for key in keys:
                fact(d, i, semantic_key=key)
        self.assertEqual(metric(d, "repeat", J)["value"], D(".166666666667"))
        d["run_annotations"][-1]["claim_inventory_complete"] = "unknown"
        row = metric(d, "repeat", J)
        self.assertEqual((row["value"], row["conditional_value"], row["unknown_count"]),
                         (None, D(".333333333333"), 3))

    def boundary(self, n):
        data = paper("y"*n)
        for i in range(n):
            fact(data, i, semantic_key="Common")
        rule(data, metric=J)
        rows, gates = compute(data)
        out = pick(rows, "repeat")
        pairs = [tuple(d["unit_ids"]) for d in out.details if d["unit_type"] == "pair"]
        status = next(g["status"] for g in gates if g["group_id"] == out.gid)
        self.assertEqual(len(out.scope["slot_ids"]), n)
        self.assertEqual(out.metrics[MR]["value"], 1)
        if n <= 100:
            self.assertEqual(status, "pass")
            self.assertEqual(len(pairs), n*(n-1)//2)
            self.assertEqual(pairs, list(combinations(sorted(f"R{i}" for i in range(n)), 2)))
        else:
            self.assertEqual(pairs, [])
            self.assertEqual(status, "pending")
            self.assertEqual(out.metrics[J]["status"], "incomplete")
            self.assertIsNone(out.metrics[J]["value"])
            self.assertIn("resource_limit", out.metrics[J]["reason_codes"])

    def test_99(self):
        self.boundary(99)

    def test_100(self):
        self.boundary(100)

    def test_101(self):
        self.boundary(101)

    def test_limit_known_failure(self):
        data = paper("n"*101)
        rule(data)["applicable_metrics"].append(J)
        rows, gates = compute(data)
        self.assertEqual(next(g["status"] for g in gates
                              if g["group_id"] == pick(rows, "repeat").gid), "fail")

    def test_temporal(self):
        data = split(paper("ynnnnyynnn"), 5)
        self.assertEqual(metric(data, "temporal", SD)["value"], D(".141421356237"))
        data["runs"][-1]["run_status"] = "timeout"
        for r in data["runs"][5:]:
            r["run_status"] = "not_run"
        out = pick(compute(data)[0], "temporal")
        self.assertIsNone(out.metrics[SD]["value"])
        self.assertEqual(out.metrics[SD]["eligible_count"], 2)
        self.assertIn("missing_window", [i["code"] for i in out.issues])

    def test_temporal_round_only_once(self):
        d = split(paper("ynnn"), 3)
        # sqrt((1/3)^2 / 2), using a rounded MR gives ...395 instead.
        self.assertEqual(metric(d, "temporal", SD)["value"], D(".235702260396"))

    def test_parallel_modes(self):
        d = split(paper("ynny"), 2)
        p = d["plan"]
        for i in (0, 1):
            cid = f"Alt{i}"
            p["conditions"].append(dict(p["conditions"][i], model_or_mode="Wet", condition_id=cid))
            p["slots"][2*i+1]["condition_id"] = cid
        rows, _ = compute(d)
        series = [r for r in rows if r.scope["group_type"] == "temporal"]
        self.assertEqual(len(series), 2)
        self.assertTrue(all(r.metrics[SD]["value"] == D(".707106781187") for r in series))

    def test_unverified_macro(self):
        d = split(paper("yn"), 1, True)
        d["plan"]["conditions"][0]["platform_version"] = None
        row = metric(d, "macro", MR)
        self.assertIsNone(row["value"])
        self.assertIn("incomparable", row["reason_codes"])

    def test_condition_changes(self):
        for key in ("platform_version", "region", "model_or_mode", "interface", "language",
                    "authorization_state", "memory_state", "session_state", "account_alias",
                    "platform", "configuration_note"):
            with self.subTest(key=key):
                data = split(paper(), 1)
                data["plan"]["conditions"][1][key] = "Changed"
                self.assertIsNone(metric(data, "temporal", SD)["value"])

    def test_snapshot_changes(self):
        for key, val in (("gold_snapshot_ids", ["Other"]), ("target_source_set_id", "Set2"),
                         ("risk_rule_id", "Other"), ("query_version", "2.0.0")):
            data = split(paper(), 1)
            p = data["plan"]
            p["slots"][-1][key] = val
            if key == "query_version":
                p["queries"].append(dict(p["queries"][0], query_version=val))
            self.assertIsNone(metric(data, "temporal", SD)["value"])

    def test_deviation(self):
        d = split(paper(), 1)
        d["runs"][0]["configuration_deviation"] = "Different mode"
        self.assertIsNone(metric(d, "temporal", SD)["value"])

    def test_core_precision_and_missing(self):
        d = split(paper("ynnn"), 3, True)
        for name in (WV, MR):
            self.assertEqual(metric(d, "macro", name)["value"], D(".166666666667"))
        d["runs"][-1]["run_status"] = "not_run"
        m = pick(compute(d)[0], "macro").metrics[MR]
        self.assertEqual((m["eligible_count"], m["known_count"], m["unknown_count"],
                          m["value"], m["conditional_value"]), (2, 1, 1, None, D(".333333333333")))

    def test_mixed_scope_and_boundary(self):
        d = paper("yynnnu")
        rule(d, "A", limit="0.666666666667")
        for s in d["plan"]["slots"][3:]:
            s["risk_rule_id"] = None
        rule(d, "B")
        rows, gates = compute(d)
        main = pick(rows, "study")
        self.assertEqual(main.metrics[MR]["lower_bound"], D(".333333333333"))
        self.assertEqual(main.metrics[MR]["upper_bound"], D(".5"))
        self.assertEqual(main.metrics[MR]["conditional_value"], D(".4"))
        self.assertIsNone(main.metrics[MR]["interval"])
        children = {r.gid: r for r in rows if r.scope["member_group_ids"] == [main.gid]}
        self.assertEqual(len(children), 2)
        self.assertEqual({g["risk_rule_id"]: g["status"] for g in gates if g["group_id"] in children},
                         {"A": "pass", "B": "pending"})
        self.assertTrue(all(len(x.scope["slot_ids"]) == 3 for x in children.values()))
        self.assertNotIn(main.gid, {g["group_id"] for g in gates})

    def test_bad_members(self):
        view = _project(paper())
        for field in ("member_group_ids", "slot_ids", "group_keys"):
            rows, gates = calculate(view)
            rows[0].scope[field].append(rows[0].gid)
            with self.assertRaises(Failure):
                validate_records(rows, gates, view=view, complete=True)

    def test_shared_demand_and_exact_totals(self):
        d = split(paper("yyn"), 2, True)
        p = d["plan"]
        p.update(demand_population_state="yes")
        for core, weight in (("Core", "1"), ("Next", "0."+"0"*63+"1")):
            p["demand_rules"].append(dict(core_query_id=core, weight=weight))
            d["demand_assessments"].append(dict(core_query_id=core, achieved="yes"))
        records, _ = compute(d)
        self.assertIsNone(pick(records, "study").metrics[QC]["denominator"])
        self.assertEqual(pick(records, "macro").metrics[QC]["value"], 1)

    def test_d31_mutations(self):
        d = split(paper("yyn"), 2, True)
        d["plan"]["analysis_policy"]["appearance_weights"]["substantive"] = "0." + "0"*64 + "1"
        view = _project(d)
        for op in ("delete", "zero", "fake", "value", "gate", "summary", "macro"):
            rows, gates = calculate(view)
            r = pick(rows, "core_query")
            part = next(x for x in r.details if x["metric_id"] == WV and x["role"] == "included")
            self.assertEqual(part["reason_codes"], ["outside_d30"])
            if op == "delete":
                r.details.remove(part)
            elif op == "zero":
                part["numerator"] = 0
            elif op == "fake":
                part["denominator"] = None
            elif op == "value":
                r.metrics[WV]["value"] = 1
            elif op == "gate":
                gates[0]["status"] = "pass"
            elif op == "summary":
                r.metrics[WV]["numerator"] = 0
            else:
                pick(rows, "macro").metrics[WV]["value"] = 1
            with self.assertRaises(Failure):
                validate_records(rows, gates, view=view, complete=True)


class Wilson(unittest.TestCase):
    def test_v10(self):
        result = wilson(126, 200)
        self.assertEqual((result["lower"], result["upper"]),
                         (D(".561226299241"), D(".693873915901")))

    def test_v10_full_study(self):
        from geo_eval.metrics.groups import schedule, sequence
        d = paper("y"*126+"n"*74)
        p = d["plan"]
        p["analysis_policy"].update(independence="justified_bernoulli",
                                     independence_reason="Independent random draws per paper")
        template = p["queries"].pop()
        for i, slot in enumerate(p["slots"]):
            cid = f"Q{i}"
            p["queries"].append(dict(template, query_id=cid, core_query_id=cid))
            slot["query_id"] = cid
        view = _project(d)
        study, _ = next(sequence(view, schedule(view), {}))
        self.assertEqual(study.metrics[MR]["interval"], wilson(126, 200))

    def test_endpoints(self):
        self.assertIsNone(wilson(0, 0))
        self.assertEqual(wilson(0, 1)["upper"], D(".793450685623"))
        self.assertEqual(wilson(1, 1)["lower"], D(".206549314377"))
        self.assertEqual(wilson(0, 200)["lower"], 0)
        self.assertEqual(wilson(200, 200)["upper"], 1)

    def test_independent_and_repeated(self):
        d = paper()
        policy = d["plan"]["analysis_policy"]
        policy.update(independence="justified_bernoulli", independence_reason="Random separate draws per core")
        self.assertIsNone(metric(d, "study", MR)["interval"])
        split(d, 1, True)
        rows, _ = compute(d)
        row = rows[0].metrics[MR]
        self.assertEqual(row["interval"], wilson(1, 2))
        self.assertIsNone(row["lower_bound"])
        for name in (WV, QC, "accuracy.factual_accuracy", "citation.quality_summary"):
            self.assertIn(DESIGN, rows[0].metrics[name]["reason_codes"])
        self.assertIsNone(pick(rows, "macro").metrics[MR]["interval"])
        policy["independence_reason"] = "  "
        self.assertIsNone(metric(d, "study", MR)["interval"])

    def test_partial(self):
        d = split(paper("uy"), 1, True)
        d["plan"]["analysis_policy"].update(independence="justified_bernoulli",
                                             independence_reason="Random independent draws")
        r = metric(d, "study", MR)
        self.assertEqual((r["interval"], r["lower_bound"], r["upper_bound"]), (None, D(".5"), 1))
