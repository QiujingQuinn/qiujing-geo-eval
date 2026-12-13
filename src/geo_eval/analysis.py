"""Frozen evaluation and independent recomputation via snapshot transactions."""

from datetime import datetime, timezone
from importlib.metadata import version
import platform
import re
import time

from . import __version__
from .contract import loads
from .exchange import checked, digest, document, require
from .metrics.groups import calculate
from .planner import encode
from .report import PAYLOADS, payloads
from .scoring import verified_view
from .storage import publish
from .storage.analysis import AnalysisBatch
from .storage.imports import Batch
from .storage.manifest import MANIFEST, manifest, parse
from .transfers import _control
from .validation.diagnostics import Failure
from .validation.paths import fold

ENV = "provenance/environment.json"
META = "analysis.json"
LAYOUT = {*PAYLOADS, META, ENV}
DEPS = ("attrs", "jsonschema", "jsonschema-specifications", "referencing", "rpds-py")


def metadata(view, aid, source, files):
    p = view.plan
    policy = p["analysis_policy"]
    keys = list(policy["group_keys"])
    return dict(analysis_id=aid, input_manifest_sha256=source, plan_digest=view.data["plan_digest"],
                analysis_version=policy["analysis_version"], software_version=__version__,
                rubric_version=policy["rubric_version"], group_keys=keys,
                settings=dict(group_keys=keys, policy_sha256=digest(encode_policy(policy))),
                outputs=[dict(path=k, sha256=digest(files[k])) for k in PAYLOADS],
                evidence_kind=p["evidence_kind"], environment_ref=ENV, uncertainty_reasons={},
                limitations=[p["anchor_origin"], "Descriptive only. Origin requires external evidence.",
                             "Synthetic results cannot establish real-world performance."])


def encode_policy(policy):
    return encode({**policy, "group_keys": list(policy["group_keys"]),
                   "appearance_weights": dict(policy["appearance_weights"])})


def environment(view, operation, start, elapsed):
    return dict(python=platform.python_version(), system=platform.system(),
                release=platform.release(), machine=platform.machine(),
                dependencies={k: version(k) for k in DEPS}, operation=operation,
                protocol_version=view.plan["protocol_version"], data_version=view.data["data_version"],
                annotation_version=view.data["annotation_version"],
                started_utc=start, validation_and_render_ns=elapsed)


def inspect(files, view, source):
    old = checked("Analysis", loads(files[META]))
    require(old["input_manifest_sha256"] == source and old["plan_digest"] == view.data["plan_digest"],
            "integrity_error")
    expected = metadata(view, old["analysis_id"], source, files)
    require(old["outputs"] == expected["outputs"], "integrity_error")
    require(files[META] == document("Analysis", expected) + b"\n", "invalid_state")
    env = loads(files[ENV])
    require(isinstance(env, dict) and files[ENV] == encode(env) + b"\n", "invalid_schema")
    template = environment(view, "evaluate", "", 0)
    require(env.keys() == template.keys() and env["operation"] in ("evaluate", "reproduce")
            and type(env["validation_and_render_ns"]) is int and env["validation_and_render_ns"] > 0
            and isinstance(env["dependencies"], dict) and set(env["dependencies"]) == set(DEPS)
            and all(isinstance(v, str) and v.strip() for k, v in env.items()
                    if k not in ("dependencies", "validation_and_render_ns"))
            and all(isinstance(v, str) and v.strip() for v in env["dependencies"].values()))
    try:
        start = datetime.fromisoformat(env["started_utc"])
        require(start.tzinfo == timezone.utc)
    except ValueError:
        raise Failure("invalid_state") from None
    for k in ("data_version", "annotation_version", "protocol_version"):
        require(env[k] == template[k], "invalid_state")
    return old["analysis_id"], env


def compare_payloads(old, fresh):
    # Exact regeneration verifies membership, D31 contributions and gates.
    # Distinguish an invalid object graph from valid rendering drift.
    for key in PAYLOADS[:5]:
        if old[key] == fresh[key]:
            continue
        if key.endswith(".json"):
            require(encode(loads(old[key])) == encode(loads(fresh[key])), "invalid_state")
        else:
            raise Failure("invalid_state")
    try:
        text = old["report.md"].decode("utf8")
    except UnicodeError:
        raise Failure("parse_error") from None
    require(text.endswith("\n") and "\r" not in text and text.startswith("# GEO Eval")
            and "<" not in text and "](" not in text, "invalid_state")
    require(all(old[k] == fresh[k] for k in PAYLOADS), "reproduce_mismatch")


def execute(ws, bundle, out, expected_plan_sha256, config=None, analysis=None):
    start, timer = datetime.now(timezone.utc).isoformat(), time.perf_counter_ns()
    require((analysis is None) != (config is None), "invalid_argument")
    require(re.fullmatch("[a-f0-9]{64}", expected_plan_sha256), "invalid_argument")
    target, path = ws.name(out), ws.name(bundle)
    require(fold(target.split("/")[-1]) not in {MANIFEST, "plan.json", "dataset.json",
                                                "sidecar.json", *LAYOUT}, "unsafe_path")
    ws.target(target)
    batch = AnalysisBatch(ws)
    old = None
    if config is not None:
        settings = checked("AnalysisConfig", loads(batch.read(ws.name(config)).data))
        aid = settings["analysis_id"]
    else:
        prior = ws.name(analysis)
        require(fold(prior) != fold(target), "conflict")
        old = batch.package(prior, [LAYOUT])
    control = _control(batch, path)
    names = set(parse(control))
    if not {"plan.json", "dataset.json"} <= names:
        # A complete plan-only snapshot is a state error. A missing or
        # misspelled manifest entry must first fail inventory verification.
        batch.package(path, [names])
        raise Failure("invalid_state")
    require(all(re.fullmatch(r"raw/[A-Za-z0-9_-]+\.txt|provenance/[A-Za-z0-9_.-]+", n)
                for n in names - {"plan.json", "dataset.json"}), "integrity_error")
    files = batch.frozen_files(path, names)
    source = digest(control)
    anchor, view = verified_view(files, expected_plan_sha256, source)
    require(view.plan["license_note"].strip() and
            all(s["license_note"].strip() for s in view.sources.values()), "unsupported_evidence")
    if old is not None:
        aid, _ = inspect(old, view, source)
    else:
        require(settings["policy_sha256"] == digest(encode_policy(view.plan["analysis_policy"])),
                "conflict")
    output = payloads(view, aid, source, *calculate(view))
    if old is not None:
        compare_payloads(old, output)
    output[META] = document("Analysis", metadata(view, aid, source, output)) + b"\n"
    op = "reproduce" if old is not None else "evaluate"
    env = environment(view, op, start, time.perf_counter_ns()-timer)
    output[ENV] = encode(env) + b"\n"
    inspect(output, view, source)
    manifest(output)
    existing = Batch(ws)

    def inspect_target(dest):
        require(ws.exists(dest + "/" + MANIFEST), "conflict")
        prior = existing.package(dest, [LAYOUT])
        # A target belonging to a different study/request is a conflict.
        # Reproduction still treats an old input binding mismatch as integrity loss.
        receipt = checked("Analysis", loads(prior[META]))
        require(receipt["analysis_id"] == aid and receipt["plan_digest"] == view.data["plan_digest"]
                and receipt["input_manifest_sha256"] == source, "conflict")
        _, saved = inspect(prior, view, source)
        # The original run's clock readings are intrinsic to the existing receipt.
        require(saved == dict(env, started_utc=saved["started_utc"],
                              validation_and_render_ns=saved["validation_and_render_ns"]), "conflict")
        output[ENV] = prior[ENV]
        return prior

    def stable():
        yield from batch.stable()
        yield from existing.sources.values()
        existing.check_layouts()

    return anchor, publish(ws, view.plan["study_id"], target, stable(), output, inspect_target)
