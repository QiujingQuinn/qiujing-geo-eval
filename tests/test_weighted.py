"""Original D31 and double-empty regression vectors."""

from copy import deepcopy
from decimal import Decimal, Inexact, localcontext
from fractions import Fraction
import unittest

from geo_eval.contract import loads
from geo_eval.metrics.core import Tally
from geo_eval.metrics.scopes import study
from geo_eval.metrics.stability import jaccard
from geo_eval.metrics.view import _project
from geo_eval.metrics.weighted import QC, WV, demand_basis, recover_weighted
from geo_eval.planner import encode
from geo_eval.scoring import validate_records
from geo_eval.validation.diagnostics import Failure

from test_metrics import dots, demand, fact, records, rule

TINY = "0." + "0"*64 + "1"
BIG = "1" + "0"*130


def trial(weights, labels):
    data = dots()
    demand(data, weights, labels)
    return data


def part(out, name=QC, role="included", index=0):
    return [d for d in out.details if d["metric_id"] == name and d["role"] == role][index]


class Weighted(unittest.TestCase):
    def check(self, data):
        view = _project(data)
        rows, gates = study(view)
        validate_records(rows, gates, view=view)
        return rows[0]

    def test_mixed_and_zero(self):
        out = self.check(trial(["1", TINY, BIG], ["yes", "no", "no"]))
        r = out.metrics[QC]
        self.assertEqual((r["status"], r["numerator"], r["denominator"], r["value"]),
                         ("measured", 1, None, 0))
        self.assertEqual(r["reason_codes"], ["outside_d30"])
        self.assertEqual(part(out)["weight"], 1)
        for i in (1, 2):
            p = part(out, index=i)
            self.assertEqual((p["unit_ids"], p["numerator"], p["denominator"], p["weight"]),
                             ([f"D{i}"], 0, None, None))
            self.assertEqual(p["reason_codes"], ["outside_d30"])
        row = self.check(trial([TINY, BIG], ["no", "no"])).metrics[QC]
        self.assertEqual((row["numerator"], row["denominator"], row["value"]), (0, None, 0))

    def test_sum_only(self):
        out = self.check(trial(["1", "0." + "0"*63 + "1"], ["yes", "yes"]))
        r = out.metrics[QC]
        self.assertEqual((r["numerator"], r["denominator"], r["value"]), (None, None, 1))
        self.assertEqual(r["reason_codes"], ["outside_d30"])
        self.assertEqual(part(out, index=1)["weight"], Decimal("1e-64"))
        self.assertEqual(part(out, index=1)["reason_codes"], [])
        part(out, index=1)["weight"] = None
        with self.assertRaises(Failure):
            validate_records([out], [])

    def test_cancellation_of_representation_limit(self):
        # Individual weights below D30 sum to exactly 10^-64.
        out = self.check(trial([TINY]*10, ["yes"]*10))
        row = out.metrics[QC]
        self.assertEqual((row["numerator"], row["denominator"], row["reason_codes"]),
                         (Decimal("1e-64"), Decimal("1e-64"), []))
        self.assertIsNone(part(out)["weight"])
        self.assertEqual(row["known_count"], 10)

    def test_unknown_weighted(self):
        data = trial([TINY, TINY, TINY], ["yes", "no", "unknown"])
        out = self.check(data)
        r = out.metrics[QC]
        self.assertEqual((r["status"], r["known_count"], r["unknown_count"]), ("unknown", 2, 1))
        self.assertEqual((r["lower_bound"], r["upper_bound"], r["conditional_value"]),
                         (Decimal(".333333333333"), Decimal(".666666666667"), Decimal(".5")))
        self.assertEqual(part(out, index=2)["reason_codes"], ["unknown_label", "outside_d30"])
        for key in ("lower_bound", "upper_bound", "conditional_value"):
            with self.subTest(field=key), self.assertRaises(Failure):
                copy = deepcopy(out)
                copy.metrics[QC][key] = Decimal(".4")
                validate_records([copy], [])
        data["plan"]["demand_population_state"] = "unknown"
        out = self.check(data)
        r = out.metrics[QC]
        self.assertEqual((r["unknown_applicability_count"], r["lower_bound"], r["upper_bound"],
                          r["conditional_value"]), (1, None, None, Decimal(".5")))
        self.assertNotIn("outside_d30", r["reason_codes"])
        part(out, role="unknown_applicability")["role"] = "excluded"
        with self.assertRaises(Failure):
            validate_records([out], [])

    def test_visibility(self):
        data = dots("yyn")
        data["plan"]["analysis_policy"]["appearance_weights"]["passing"] = TINY
        data["run_annotations"][0]["appearance"] = "passing"
        out = self.check(data)
        r = out.metrics[WV]
        self.assertEqual((r["numerator"], r["denominator"], r["value"]),
                         (None, 3, Decimal(".333333333333")))
        self.assertEqual(part(out, WV)["reason_codes"], ["outside_d30"])
        self.assertEqual(part(out, WV, index=2)["numerator"], 0)
        self.assertEqual(recover_weighted(_project(data), out.scope, WV).totals()[:2],
                         (1 + Fraction(1, 10**65), 3))
        part(out, WV)["label"] = "absent"
        with self.assertRaises(Failure):
            validate_records([out], [])
        data["run_annotations"][1]["appearance"] = "unknown"
        data["plan"]["analysis_policy"]["appearance_weights"]["substantive"] = "0.6"
        out = self.check(data)
        r = out.metrics[WV]
        self.assertEqual((r["lower_bound"], r["upper_bound"], r["conditional_value"]),
                         (0, Decimal(".2"), 0))
        self.assertEqual(part(out, WV, index=1)["reason_codes"], ["unknown_label"])

    def test_round_and_threshold(self):
        with localcontext() as ctx:
            ctx.prec = 2
            ctx.traps[Inexact] = True
            for a, b, expected, decision in [
                ("1234567890125", "8765432109875", ".123456789012", "pass"),
                ("1234567890135", "8765432109865", ".123456789014", "fail"),
            ]:
                data = trial([a+"0"*130, b+"0"*130], ["yes", "no"])
                t = rule(data, metric=QC, limit="0.123456789012")["thresholds"][0]
                t["operator"] = "lte"
                view = _project(data)
                rows, gates = study(view)
                validate_records(rows, gates, view=view)
                self.assertEqual(rows[0].metrics[QC]["value"], Decimal(expected))
                self.assertEqual(gates[0]["status"], decision)
                t["limit"] = "0.123456789011"
                self.assertEqual(study(_project(data))[1][0]["status"], "fail")

    def test_forged_records(self):
        out = self.check(trial([TINY, "1"], ["yes", "no"]))
        for field, value in [("unit_ids", ["D2"]), ("weight", 0), ("numerator", 0),
                             ("denominator", 0), ("reason_codes", []), ("label", "unknown")]:
            with self.subTest(field=field), self.assertRaises(Failure):
                bad = deepcopy(out)
                part(bad)[field] = value
                validate_records([bad], [])
        for changes in [dict(known_count=1, unknown_count=1), dict(value=1),
                        dict(denominator=1), dict(numerator=1)]:
            with self.subTest(fields=changes), self.assertRaises(Failure):
                bad = deepcopy(out)
                bad.metrics[QC].update(changes)
                part(bad, role="aggregate")["value"] = bad.metrics[QC]["value"]
                validate_records([bad], [])
        fake = deepcopy(out)
        fake.issues[0]["metric_id"] = "ops.valid_coverage"
        fake.issues[0]["code"] = "outside_d30"
        with self.assertRaises(Failure):
            validate_records([fake], [])
        for key in (QC, WV, "ops.valid_coverage", "citation.quality_summary"):
            with self.subTest(key=key), self.assertRaises(Failure):
                bad = self.check(trial(["2"], ["yes"]))
                bad.metrics[key]["reason_codes"].append("outside_d30")
                validate_records([bad], [])
        bad = self.check(trial(["1", TINY], ["yes", "no"]))
        bad.metrics[QC]["numerator"] = None
        with self.assertRaises(Failure):
            validate_records([bad], [])

    def test_replay_identity_and_scope(self):
        data = trial([TINY], ["yes"])
        out = self.check(data)
        view = _project(data)
        data["demand_assessments"][0]["achieved"] = "no"
        with self.assertRaises(Failure):
            validate_records([out], [], view=_project(data))
        out._weighted.clear()
        with self.assertRaises(Failure):
            validate_records([out], [])
        validate_records([out], [], view=view)
        out.scope["slot_ids"] = []
        with self.assertRaises(Failure):
            validate_records([out], [], view=view)

    def test_exact_internal_contributions(self):
        data = trial([TINY], ["yes"])
        view = _project(data)
        out = records(data)
        basis = demand_basis(out.gid, view, view.samples)
        # Different exact contributions have the same D30 projection.
        with self.assertRaises(Failure):
            Tally(out, QC, basis=basis).add("core_query", "D0", "yes", 1, weight=Decimal("2e-65"))
        tally = Tally(out, QC, basis=basis)
        tally.add("core_query", "D0", "yes", 1, weight=Decimal(TINY))
        tally.n *= 2
        with self.assertRaises(Failure):
            tally.emit()

    def test_d30_precision_boundary(self):
        for weight in ("1"+"0"*127, "9"*64+"0"*64, "0."+"0"*63+"9"*64):
            out = self.check(trial([weight], ["yes"]))
            self.assertEqual(out.metrics[QC]["denominator"], Decimal(weight))
            self.assertEqual(out.metrics[QC]["reason_codes"], [])
        for weight in ("1"+"0"*128, "9"*65, "0."+"0"*63+"9"*65):
            out = self.check(trial([weight], ["yes"]))
            self.assertEqual(out.metrics[QC]["reason_codes"], ["outside_d30"])
            self.assertEqual(out.metrics[QC]["value"], 1)

    def test_controlled_long_strings(self):
        for w in ("7"*4096, "0."+"0"*4096+"7"):
            out = self.check(trial([w, w], ["yes", "no"]))
            self.assertEqual(out.metrics[QC]["value"], Decimal(".5"))
            self.assertEqual(loads(encode(out.details)), out.details)


class EmptyPair(unittest.TestCase):
    def test_pair_contract(self):
        for left, right, expected in [("", "", None), ("", "a", 0), ("a", "", 0),
                                      ("ab", "bc", Decimal(".333333333333"))]:
            data = dots("yy")
            for i, keys in enumerate((left, right)):
                for key in keys:
                    fact(data, i, semantic_key=key)
            out = records(data)
            row = jaccard(out, *reversed(_project(data).samples))
            validate_records([out], [])
            detail = out.details[0]
            self.assertEqual(detail["unit_ids"], ["R0", "R1"])
            self.assertEqual(row["value"], expected)
            self.assertEqual(row["eligible_count"], int(expected is not None))
            if expected is None:
                self.assertEqual(row["status"], "not_applicable")
                self.assertEqual(detail["role"], "excluded")
                self.assertEqual(detail["reason_codes"], ["empty_union"])
                self.assertEqual((detail["numerator"], detail["denominator"]), (None, None))
            else:
                self.assertEqual(detail["role"], "included")
                self.assertEqual(detail["denominator"], len(set(left+right)))

    def test_noncontributing_rows_still_rejected(self):
        data = dots("yy")
        for field in ("numerator", "denominator"):
            out = records(data)
            jaccard(out, *_project(data).samples)
            out.details[0][field] = 0
            with self.assertRaises(Failure):
                validate_records([out], [])
        data["run_annotations"][0]["claim_inventory_complete"] = "unknown"
        out = records(data)
        jaccard(out, *_project(data).samples)
        validate_records([out], [])
        self.assertEqual(out.details[0]["reason_codes"], ["inventory_incomplete"])
        out.details[0]["denominator"] = 1
        with self.assertRaises(Failure):
            validate_records([out], [])
