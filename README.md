# GEO Eval

[简体中文](README.zh-CN.md) · 秋鲸 Quinn · v0.1.0 · Local qualification candidate

The distribution name is `qiujing-geo-eval`. The local `geo_eval`
package checks one UTF-8 JSON input against a built-in GEO Eval definition.
The CLI checks local plans, imports drafts, migrates historical records
and exchanges private Claim Matrix candidates. It supports human review, freeze, evaluation and reproduction.

## Offline candidate and support boundary

GEO Eval measures visibility, factual accuracy, citation support, coverage, freshness and stability. [GEO-02](https://github.com/QiujingQuinn/qiujing-research/blob/dfe3a99169c61deabff53c551633fdbdc8b90039/GEO/engineering-practice/02/geo-evaluation-framework.en.md) defines the measurement framework. [MECH-03](https://github.com/QiujingQuinn/qiujing-research/blob/dfe3a99169c61deabff53c551633fdbdc8b90039/GEO/retrieval-and-recommendation/01/ai-citations-and-recommendations.en.md) separates mention, recommendation and observed citation from actual influence. [GEO-16](https://github.com/QiujingQuinn/qiujing-research/blob/dfe3a99169c61deabff53c551633fdbdc8b90039/GEO/engineering-practice/06/research-data-contract.en.md) informs replay. For historical work obtain authorized originals from QiujingQuinn/qiujing-research at dfe3a99169c61deabff53c551633fdbdc8b90039 under GEO/engineering-practice/06/repro. Verify Git objects, the manifest and the independent Plan digest. This project supplies no historical fixture. Missing originals preclude full historical replay.

D34 narrows D33 for 0.1.0. Full workflows require Windows AMD64, CPython >=3.14.11,<3.15, a local fixed NTFS volume, a private non-synced workspace and one writer. Only 3.14.11 has been tested in this range. Recheck future patches. The earlier M5 candidate passed installation and compatibility checks on 3.13.17. Python 3.13 is outside the release and maintenance scope. Keep checkout, environment and data separate. Never use the launcher directory or checkout as a workspace. Shares, multiple writers and macOS are unsupported. Linux 3.14 checks cover installation, pure computation and safe storage refusal only. Candidate CI is pending.

### Install and replay two synthetic observations

Start in the candidate checkout with PowerShell and reviewed local files. Use the exact wheel in [the release lock](locks/release.lock), the matching runtime lock and an independently verified pip wheel. Keep the new environment, workspace and temporary files private. The example requires no network.

~~~powershell
$python = Read-Host 'Full path to approved python.exe'
$wheelhouse = Read-Host 'Reviewed local wheelhouse with application and five dependencies'
$envDir = Read-Host 'New environment path outside the checkout and workspace'
$root = Read-Host 'Existing empty private NTFS workspace'
$abi = & $python -IB -c "import sys; print('cp%d%d' % sys.version_info[:2])"
& $python -IB -m venv --without-pip $envDir
if ($LASTEXITCODE) { throw 'venv' }
$py = Join-Path $envDir 'Scripts/python.exe'
$pipWheel = Read-Host 'Full path to pip-26.3-py3-none-any.whl'
if ((Get-FileHash -LiteralPath $pipWheel).Hash -ne 'f3b60b20ffaadd4415ed7957212a38ac63fa4c5fa375bd0f4a797777940fad13') { throw 'pip digest' }
$bootstrap = "import sys,runpy; sys.path.insert(0,sys.argv.pop(1)); runpy.run_module('pip',run_name='__main__')"
& $py -IB -X utf8 -c $bootstrap $pipWheel --isolated --disable-pip-version-check --no-cache-dir install --no-index --only-binary=:all: --require-hashes --find-links $wheelhouse -r "locks/win-$abi.lock" -r locks/release.lock
if ($LASTEXITCODE) { throw 'install' }
& $py -IB -X utf8 -c $bootstrap $pipWheel --isolated --disable-pip-version-check --no-cache-dir check
if ($LASTEXITCODE) { throw 'pip check' }
$cli = Join-Path $envDir 'Scripts/geo-eval.exe'
Copy-Item -Recurse -LiteralPath examples/swatch -Destination (Join-Path $root 'sample') -ErrorAction Stop
$h = 'b7c6227e97396982272419f68822a21a68c2b92d018b2e9d0153567269d81716'
if ((Get-FileHash -LiteralPath (Join-Path $root 'sample/plan.json')).Hash -ne $h) { throw 'plan digest' }
Push-Location $root
try {
    function Invoke-SwatchStep {
        & $cli --workspace $root --json @args
        if ($LASTEXITCODE) { throw "geo-eval $LASTEXITCODE" }
    }
    Invoke-SwatchStep plan --spec sample/plan.json --out plan1
    Invoke-SwatchStep import --plan plan1 --input sample/runs.jsonl --format jsonl --out draft --data-version 1.0.0 --expected-plan-sha256 $h
    Invoke-SwatchStep annotation-export --bundle draft --out template --expected-plan-sha256 $h
    Invoke-SwatchStep annotation-import --bundle draft --input sample/review.json --assets sample/assets --out reviewed --data-version 1.1.0 --expected-plan-sha256 $h
    Invoke-SwatchStep freeze --bundle reviewed --out frozen --data-version 1.2.0 --expected-plan-sha256 $h
    Invoke-SwatchStep validate --bundle frozen --require-frozen --expected-plan-sha256 $h
    Invoke-SwatchStep evaluate --bundle frozen --config sample/analysis.json --out result --expected-plan-sha256 $h
    Invoke-SwatchStep reproduce --bundle frozen --analysis result --out replay --expected-plan-sha256 $h
} finally { Pop-Location }
~~~

The Plan already has ordered records and sets. Hash compact, ASCII-escaped JSON with sorted keys and no final newline. The independent constant above and the original answer digest are tested in tests/test_release.py. Check answer.txt against the first JSONL record. Of two attempts, one timed out. Valid coverage is 1/2. The single answer mentions the target and repeats one correct fact, giving mention and factual accuracy 1/1 each. Only one of two expected facts appears. Each edge gives partial support, so zero of two edges fully support the claim. Together they establish its number and paper condition. Compare expected.json, the two reviews of supporting material and all six output hashes between result and replay. This fictional example provides no platform evidence.

### D32 local batch measurements

The original 30 second pilot failed. Optimized source runs took 61.2995846, 62.4713777 and 61.2712880 seconds. The approved local limits are 90 seconds and 512 MiB per run. The earlier M5 candidate installed on 3.14.11 produced the same six files for 1,000 slots, 996 answers and 24,310 pairs on the same Windows 11 machine.

| D32 | s | MiB |
|---|---:|---:|
| 1 | 64.8387121 | 320.4765625 |
| 2 | 69.483838 | 321.75390625 |
| 3 | 74.7892228 | 319.61328125 |

These are single-process batch observations. They imply no 3.13 performance result, real-time monitoring, concurrency guarantee or SLA. See [security](SECURITY.md), [rights](COPYRIGHT.md) and [change history](CHANGELOG.md).

## Run from the source root

Use PowerShell from this Git checkout with the existing Windows AMD64 CPython
3.14.11 `.venv` and the five versions in [pyproject.toml](pyproject.toml).
The Python requirement is >=3.14.11,<3.15. This source command uses 3.14.11.
These commands import local sources directly. No project installation is needed.

```powershell
.\.venv\Scripts\python.exe -IB -X utf8 -c "import sys,runpy; sys.path.insert(0,'src'); runpy.run_module('geo_eval',run_name='__main__')" --help
.\.venv\Scripts\python.exe -IB -X utf8 -c "import sys,runpy; sys.path.insert(0,'src'); runpy.run_module('geo_eval',run_name='__main__')" --version
.\.venv\Scripts\python.exe -IB -X utf8 -c "import sys,unittest; sys.path.insert(0,'src'); unittest.main(module=None,argv=['unittest','discover','-s','tests','-v'])"
```

Help prints usage. Version prints `geo-eval 0.1.0`. Both exit 0.
Missing or unsupported arguments exit 2. The last command runs synthetic tests,
including local Git isolation checks.

## Local plan snapshots

Use a pre-existing private, non-synced directory on a local fixed NTFS drive,
outside the checkout. Only a single trusted operator may write there. The
workspace and managed objects must belong to the current user. Allow entries
are limited to that user, Owner Rights, SYSTEM and Administrators. Shared
or unsupported access fails closed. Other filesystems and operating systems
have no storage backend in this version.

Supply the workspace path explicitly. File arguments are relative to that
root or absolute inside it. Use the exact path spelling, with no parent
components, links, alternate streams or aliases. Put inputs in a separate
inbox. The parent of a new output must exist. Reserve `locks`, `staging`
and `independent-anchors` for separate use. Replace the example path with
your own private workspace.

A snapshot root and all its descendants are off limits as workspaces.
A manifest.sha256 marker in the root or an ancestor blocks activation.
The reserved directories and their descendants are also off limits.
Keep independent test workspaces outside these trees.

```powershell
$root = 'D:\Private\Study'
$entry = "import sys,runpy; sys.path.insert(0,'src'); runpy.run_module('geo_eval',run_name='__main__')"
.\.venv\Scripts\python.exe -IB -X utf8 -c $entry --workspace $root --json plan --spec inbox/spec.json --out plan-v1
.\.venv\Scripts\python.exe -IB -X utf8 -c $entry --workspace $root --json validate --bundle plan-v1
$expected = Read-Host 'Independent SHA-256'
.\.venv\Scripts\python.exe -IB -X utf8 -c $entry --workspace $root --json validate --bundle plan-v1 --expected-plan-sha256 $expected
```

`plan` requires a complete prospective Plan with explicit slots (at most
10,000). Add `--queries inbox/queries.csv` only for an empty `queries` array.
Use UTF-8 with optional CSV BOM and the exact Query property order from
the pinned schema. Quote cells containing commas, quotes or line breaks,
double embedded quotes, and encode uncertainty reasons as a JSON object.
Only nullable fields may be empty. No questions or repetitions are generated.

Outputs include canonical `plan.json`, candidate `plan-sha256.txt`, original
`provenance/spec.json`, optional original `provenance/queries.csv` and
`manifest.sha256` over their file bytes. Canonicalization sorts object keys,
record identities and unique sets, preserves other array order and original
strings, and escapes JSON to compact ASCII without a trailing newline.
Timestamps compare in UTC. File and canonical output limits are 32 MiB
each, with 100 MiB per batch. Retain a separately secured digest and time
record before collection. Never use a value from the bundle as proof.

## Import and check a draft

Continue with the same PowerShell variables. Supply a complete plan directory,
an independent digest and a new output path. Use one private workspace per
study. The examples import a first batch and then append a CSV batch.

```powershell
.\.venv\Scripts\python.exe -IB -X utf8 -c $entry --workspace $root --json import --plan plan-v1 --input runs.jsonl --format jsonl --out draft1 --data-version 1.0.0 --expected-plan-sha256 $expected --dry-run
.\.venv\Scripts\python.exe -IB -X utf8 -c $entry --workspace $root --json import --plan plan-v1 --input runs.jsonl --format jsonl --out draft1 --data-version 1.0.0 --expected-plan-sha256 $expected
.\.venv\Scripts\python.exe -IB -X utf8 -c $entry --workspace $root --json import --plan plan-v1 --input more.csv --format csv --citations refs.csv --parent draft1 --out draft2 --data-version 1.0.1 --expected-plan-sha256 $expected
.\.venv\Scripts\python.exe -IB -X utf8 -c $entry --workspace $root --json validate --bundle draft2 --expected-plan-sha256 $expected
```

* CSV uses the exact property sequence of `RunInput` and optionally a separate
  `Citation` CSV. The Query quoting and BOM rules apply. Empty cells mean null
  only where allowed. Use canonical decimal integers, JSON objects for
  `uncertainty_reasons` and the exact enumerated strings for capture flags.
* JSONL requires one complete UTF-8 `RunEnvelope` with a citations array per
  line. No BOM, blank lines or separate citations file. Each line excluding
  LF is limited to 2 MiB. The last LF is optional.
* Supply `raw_text`, a path like `inbox/ink.txt` relative to the input file's
  directory, or both with identical UTF-8 bytes. The filename stem permits
  ASCII letters, digits, underscores and hyphens. Keep original line endings.
  Explain nulls, unknown states, uncertain displays and incomplete captures.
* Use one run ID per slot. Number attempts explicitly from 1 without gaps
  or repeated numbers in a batch. The first timestamp must fall in the
  condition window, including its start and excluding its end. Later attempts
  need a retry reason and nondecreasing time. They never replace the first.
  Only first `success`, `zero_result` and `refusal` answers have native
  citations. Include that first row in the same batch. All three need text.
  Every status except success needs a reason. Keep `timeout`, `error` and
  `inaccessible` as failures. Document `not_run` without an attempt, time or
  text. Omitted slots remain pending. Empty citations leave display review open.

Start at 1.0.0. Append to a verified draft with the same plan and an explicitly
higher X.Y.Z version. Identical parent records are reused. Conflicts reject
the batch. A new version retains original inputs even on record replay.
The workspace is checked for study/version markers, excluding reserved
directories. An existing target requires verified, byte-identical payloads
for `no_op`. Dry runs check without locking, staging or publishing. Recheck
permissions and concurrency at actual import. The limit is 10,000 attempts,
32 MiB per file, 100 MiB across inputs including plan, parent and raw assets,
and independently 100 MiB for the output with manifest.

Drafts contain canonical `plan.json`, `dataset.json`, original batch files
and version mappings under `provenance/`, UTF-8 originals under `raw/` and
`manifest.sha256`. Validation replays the originals and compares the draft.
The required annotation version starts at 1.0.0 with empty annotation arrays.
Review of facts, sources, citation support, demand and governance remains open.
Prospective imports require null source IDs and versions. Historical
assets use the separate workflow below.

`validate` checks a plan or import draft, references, time windows, originals,
manifest and optional independent lowercase hex digest. Without an external
digest the result is `diagnostic_only` and `unanchored`. A digest match covers
only the plan. Channel applicability and evidence require separate review.
`--require-frozen` requires an anchored, fully replayed frozen dataset. No truth or provenance is certified.

Global `--json` emits one DiagnosticReport and LF. Exit codes are 0 for
success, identical replay or diagnostics, 1 for internal errors, 2 for
arguments or parsing, 3 for contract, conflict or unsupported dataset
checks, 4 for integrity or unsafe paths, 5 for I/O, locks or limits, and 6 for a verified reproduction mismatch.
Without this flag, read the human summary. Use a new target for a revision.
Retain interrupted staging and stale locks for manual inspection. Verify the
last committed manifest and independent digest before recovery. A rename
cannot ensure power-loss durability or protect against hostile co-writers.

The filesystem tests require a pre-existing private sibling directory
`04-M2-Test-Workspace` and create isolated synthetic cases there. They
leave cases for review. Link creation requires existing permissions.
A blocked or skipped test supplies no evidence of link rejection.

## Historical drafts and private candidates

Reuse the PowerShell variables above in a separate private workspace.
Use authorized inputs and keep independent plan digests outside the bundles.
Replace the sample author, reason and time with the actual review record.

```powershell
$old = Read-Host 'Independent v1 plan SHA-256'
.\.venv\Scripts\python.exe -IB -X utf8 -c $entry --workspace $root --json migrate-v1 --input inbox/v1 --out historical --expected-v1-plan-sha256 $old --data-version 1.0.0
$parent = Read-Host 'Independent current v2 plan SHA-256'
$next = Read-Host 'Independent revised v2 plan SHA-256'
.\.venv\Scripts\python.exe -IB -X utf8 -c $entry --workspace $root --json revise-migrated-plan --bundle historical --spec inbox/revised.json --out revised --data-version 1.1.0 --expected-plan-sha256 $parent --expected-new-plan-sha256 $next --author Reviewer --reason 'Market confirmed in the original protocol' --recorded-at 2026-12-13T10:00:00+08:00
.\.venv\Scripts\python.exe -IB -X utf8 -c $entry --workspace $root --json validate --bundle revised --expected-plan-sha256 $next
.\.venv\Scripts\python.exe -IB -X utf8 -c $entry --workspace $root --json claim-matrix-import --input inbox/cm.json --mapping inbox/mapping.json --out candidates
.\.venv\Scripts\python.exe -IB -X utf8 -c $entry --workspace $root --json validate --bundle candidates
```

Supply the complete GEO-16 v1 directory with its pinned schema, sorted LF
manifest, original protocol, reference files, expected summary and raw files.
The adapter checks structure, relations, plan and recomputed diagnostics.
It reads input code as inert bytes. The published fixture also requires
its known manifest digest. Keep all original assets private under their
own terms. The draft preserves run IDs, timestamps, bytes and at most one
first Attempt per Run. Original annotations and links stay in provenance.
An entity ID can be a name placeholder. The retrospective working policy
uses 1.0.0 rules, weights 0/0.5/1 and unknown independence and timeout.
No new risk or demand rule is inferred.

Only a replayable historical draft can be revised. Provide a complete Plan,
a higher data version and the two independently recorded v2 digests. Cite
the original evidence or manual verification in the reason. Corrections
cover provisional entity details, missing scope, source version mappings,
unknown environment fields and related reasons. For a new Gold provenance
reference, add `--assets inbox/support` with the referenced UTF-8 file
under `inbox/support/provenance/`. Never change existing keys, measured
records, sample, denominator eligibility, window or policy. Validation
reconstructs the original migration and each revision with its parent
manifest, prior plan bytes and sorted JSON Pointers. A matching digest
covers the current plan. Historical timing and source authenticity still
require external records. Ordinary import excludes historical drafts.
Finish historical revisions before importing the first annotation patch.

Claim Matrix 0.1.0 needs a six-table JSON snapshot (schema version 1)
and a ClaimMatrixMapping. Use its exact byte digest, scope, license,
evidence kind, entity bindings and local midnight offsets for both ends
of each half-open interval. Document the time zone and DST basis yourself.
Leave boundaries empty when uncertain. Limits include 4 MiB per snapshot,
5,000 rows per array, 10,000 characters per string and portable 53-bit
integer values. D30 also applies. Missing entity bindings suppress Gold.
Unconfirmed dates or access remain pending. An unavailable source stays
unavailable. The private output contains `sidecar.json`, original
`provenance/cm-input.json` and `provenance/cm-mapping.json`, and
`manifest.sha256`. Actual material stays restricted. Governance declarations
establish neither facts nor AI citations, joint support or review completion.
Validation replays this exchange without a plan digest, for diagnostics only.
No candidate is added to a Plan or Dataset.

## Human review and freeze

Finish observation import or historical plan revisions before annotation.
Use the independent digest of the current plan. Pause after export to edit
a copy in `inbox/review.json`. Run freeze only after all reviews are complete.

```powershell
.\.venv\Scripts\python.exe -IB -X utf8 -c $entry --workspace $root --json annotation-export --bundle draft2 --out template --expected-plan-sha256 $expected
.\.venv\Scripts\python.exe -IB -X utf8 -c $entry --workspace $root --json annotation-import --bundle draft2 --input inbox/review.json --assets inbox/assets --out annotated --data-version 1.1.0 --expected-plan-sha256 $expected
.\.venv\Scripts\python.exe -IB -X utf8 -c $entry --workspace $root --json freeze --bundle annotated --out frozen --data-version 1.2.0 --expected-plan-sha256 $expected
.\.venv\Scripts\python.exe -IB -X utf8 -c $entry --workspace $root --json validate --bundle frozen --require-frozen --expected-plan-sha256 $expected
```

1. Export writes `annotation-patch.json`, `locations.json` and `manifest.sha256`.
   Read originals in the input bundle via the relative paths. Keep UTF-8,
   CRLF and combining marks intact. Use zero-based Unicode code points,
   with the end excluded. Full answers are not copied by default. Existing
   quotes, judgments and source metadata can still be sensitive.
2. Replace all three template fields (`REPLACE-ME`, the year 0001 timestamp
   and the template reason) with the actual author alias, time and rationale.
   Retain the parent manifest digest and rubric. Increase the global
   annotation version from 1.0.0 and update every annotation and assessment
   version, including copies. Submit all arrays and explain all unknowns,
   nulls, unavailable inventories and inapplicable labels. Use
   `governance_as_of` for the review snapshot. Remove obsolete reasons.
   Removing a pending item records a human resolution under this patch.
   Document the basis, including review of any retained historical gaps.
3. Review every success, refusal and zero result against the first attempt.
   A negative recommendation may still mention the target. Merge equivalent
   facts in one run and retain every span. Check Gold validity, market,
   entity and version. For a definite scoped match use the exact channel
   in Query constraints and normalize correct values, units and qualifiers
   to the applicable Gold. Use a separate verified source for facts without
   Gold. Record partial support separately from any joint judgment and
   explain conditions and conflicts. Never infer truth from a citation.
4. Supply new files only via `--assets`. Omit it if all assets are retained.
   Provide UTF-8 `raw/*.txt` and `provenance/*` files, including referenced
   Gold records. Use new paths for new assets and identical bytes for reuse.
   Keep source versions, license and disclosure limits. Retain displayed
   fields and record only observed final URLs. A late citation also requires
   the displayed URL in the selected raw text and a capture record named
   `provenance/display-<sha256 of UTF-8 citation_id>.json` with exactly
   `citation_id, run_id, displayed_url, displayed_locator, position, display_status, raw_sha256, selected_attempt_id`.
   Capture evidence, access rights and semantic decisions require manual verification.
5. Use `withdrawals` with type, ID and reason for each removed judgment.
   Revise or withdraw dependent records explicitly. Retired IDs stay closed
   except for a new decision on a fixed demand key. Withdrawal retains history.
   Under `provenance/`, `import-<hash>` binds study and data version to the
   transition, parent dataset and manifest, original patch when applicable,
   resolved items and asset hashes. `view-<hash>` binds study and annotation
   version. `event-<hash>.json` holds each full judgment or withdrawal.
   Keep these namespaces private and reserved. Each snapshot includes prior
   files and counts toward the same file and batch limits.

Freeze creates a new version of a verified draft. It requires one Run per
slot, the selected human view, all applicable coverage and population
decisions, replayable history and no pending work. Keep genuinely unresolved
judgments as explained unknowns after review. Use pending items for unfinished
work and `inaccessible` for confirmed irretrievable incomplete inventories.
Validation rebuilds from originals and patches. Retain independent manifests
to detect coordinated replacement of all local records. Historical anchors
remain retrospective. There is no automatic labeling, URL retrieval or privacy deletion.

## Evaluate a frozen study and reproduce it

Use the same private workspace and independent Plan digest. For a revised
historical draft, replace `draft2` with `revised`, use `$expected = $next`,
and raise the annotation-import and freeze data versions to 1.2.0 and 2.0.0.
Keep the historical inputs private. In either workflow check the current
Plan and authorization before reading it. Use a non-sensitive analysis ID.
Only the two fields below are allowed. The policy hash uses the entire
canonical analysis_policy. It cannot authorize a different plan.

```powershell
$bundle = 'frozen'
$policy = & .\.venv\Scripts\python.exe -IB -X utf8 -c "import sys,hashlib,pathlib; sys.path.insert(0,'src'); from geo_eval.contract import loads; from geo_eval.planner import encode; print(hashlib.sha256(encode(loads(pathlib.Path(sys.argv[1]).read_bytes())['analysis_policy'])).hexdigest())" (Join-Path $root "$bundle/plan.json")
if ($LASTEXITCODE -ne 0) { throw 'Policy digest failed' }
$config = Join-Path $root 'inbox/analysis.json'
if (Test-Path -LiteralPath $config) { throw 'Use a fresh config path' }
[IO.File]::WriteAllText($config, (@{analysis_id='Study.A1'; policy_sha256=$policy} | ConvertTo-Json -Compress), [Text.UTF8Encoding]::new($false))
.\.venv\Scripts\python.exe -IB -X utf8 -c $entry --workspace $root --json evaluate --bundle $bundle --config inbox/analysis.json --out analysis1 --expected-plan-sha256 $expected
if ($LASTEXITCODE -ne 0) { throw 'Review evaluation diagnostics' }
.\.venv\Scripts\python.exe -IB -X utf8 -c $entry --workspace $root --json reproduce --bundle $bundle --analysis analysis1 --out reproduced1 --expected-plan-sha256 $expected
```

Open `report.md` locally. Check `gates.json` before interpreting results.
The other deterministic files are `metrics.json`, `groups.json`, `details.csv`
and `issues.csv`. Follow a group and metric ID to the contributing objects.
Read CSV as UTF-8 text. Parse unit_ids, label, reason_codes, object_type and
message as JSON when present. Empty fields mean null. The original input
manifest, versions, policy digest and six hashes are bound in `analysis.json`.
The eight-file manifest also covers `provenance/environment.json` with the
annotation version, system and timing. Keep an independent copy of the
manifest digest. A coordinated rewrite of the files and internal hashes
cannot authenticate their origin.

The study describes all slots. Use fixed Query, version, condition and window
strata for comparisons. Market and language in core and macro keys are SHA-256
of UTF-8 text. A risk subgroup points to its parent only for provenance.
Read the seven statuses alongside the retry count. Missing windows block
complete temporal SD. Macro means give equal weight to each core in the
stratum. Missing cores leave only a conditional diagnostic. Similarity
averages exact pair ratios, including incorrect facts. Above 100 valid
answers per repeat group, similarity is incomplete with `resource_limit`.
Use coverage and reason codes to distinguish exclusions and unknowns.
Consistent low quality is still low quality.

Wilson 95% uses z = 1.959963984540054 for fully observed binary counts under
justified independent sampling. Repeated cores, continued sessions and
unverified conditions preclude the interval. Review the actual independence
rationale yourself. Logical bounds describe unknown labels separately.
The template follows analysis_version. The two commands rebuild exact
contributions even when a field is outside D30. The six payloads contain no
environment clock. A failed gate or a local pair limit can coexist with exit
0. Exit 6 means deterministic bytes differed after validation. Always inspect
the diagnostic. Use a new destination for a new analysis. Same-target replay
requires the original receipt and full matching payloads. Each file must fit
32 MiB and each batch 100 MiB. Resource limits can prevent export. No
performance guarantee or evidence of real platform effects follows from
synthetic checks.

## In-memory measures

The internal function `geo_eval.scoring.score(payloads, expected_plan, expected_manifest)`
takes verified snapshot bytes keyed by relative path, excluding the manifest,
and two independently retained SHA-256 digests for the plan and manifest.
It checks the inventory and replays the frozen history. It returns anchor
status, group records (metrics, contributions and issues) and gate decisions.
The first attempt supplies each Run. Retries only increase the event count.

GEO-02 mention rate includes zero results and refusals with human labels.
A missing label in a fixed population permits logical bounds and a separate
known-only rate. Uncertain eligibility prevents overall bounds. Factual
accuracy and citation support condition on decidable instances and edges.
Evidence coverage and claim recall count confirmed hits. Joint support can
cover a fact once without upgrading any edge. A displayed source alone
establishes neither truth nor causal use. Query coverage weights each demand
once. Governance uses a separate snapshot. Outdated answers count once per
eligible Run. Legacy v1 conditional mention rate remains separate.

A critical severe error can fail a rule regardless of visibility. Mixed
rules use their own samples. An exact threshold cannot pass on a confirmed
proportion alone. Ratios use exact inputs and round once to 12 decimal
places, ties to even.

Under D31 the plan keeps its original decimal strings. For weighted
visibility and query coverage, an exact contribution, weight or sum
outside D30 leaves only the affected numeric field null. Its record
carries `outside_d30`. A true zero stays zero. Unknown labels and
uncertain eligibility retain their own reasons. A computable ratio
keeps its status and the gate uses its rounded machine value.

Preserve the frozen data and independent digests. The scorer checks
exact contributions before output. It recovers the weights from the
verified plan, selected decisions, object IDs and group membership,
then checks the sums, bounds, conditional rates and machine values.
A null field alone cannot recover a weight. Report generation and reproduction repeat these checks.

A pair with two empty fact sets is excluded with `empty_union` and
null contribution fields. Its similarity is unavailable and the pair
does not enter an average. A single empty set against a nonempty set
has similarity zero.

The stability functions in `geo_eval.metrics.stability` take a selected
repeat sample, a pair, or comparable windows with exact rates. Dispersion
is a population description. Window SD uses the sample denominator.
There is no combined GEO score.

### Consistent fact keys

Use one human-assigned `semantic_key` consistently across the current view.
A key cannot mix conflicting known entities or versions, predicates, typed
values, units or qualifiers. D30 treats 701 and 701.0 alike and keeps text,
booleans and numbers distinct. Within the same core query, query ID and
version, condition and window, identical structured facts linked to the
same confirmed, applicable Gold snapshot must share a key throughout
its validity period, even when observation times differ. If neither fact
has a Gold link, the same-key requirement applies only at the same UTC
instant. Different wording, spans, sources, support and accuracy decisions
do not create a different identity.

Different groups or Gold snapshots, or uncertain Gold applicability,
do not force one shared key. Neither do unresolved entities or unknown units. An explicitly
inapplicable unit is a known absence. Check natural-language equivalence
and normalize structured fields manually. Keep unresolved work pending.
A `conflict` on `semantic_key` exits 3. Correct the input against a valid
parent. To replace an accepted identity, explicitly withdraw the old ID,
create a new one and review its dependents. Preserve the original records.

## Scope

The internal `geo_eval.validation.check` function takes bytes and an optional
definition name (default `Dataset`). It returns a structural diagnostic report.
Its Python interface is internal. The [Draft 2020-12 schema](src/geo_eval/contract/geo-eval-contract.schema.json)
in design D0.4 retains the D0.2 identifier and title. The data contract is 2.0.0.
All references are local. Checks include calendar dates, offset timestamps
and HTTP(S) URIs without network access.
Chinese domain names are supported. Use percent escapes for literal brackets
and UTF-8 text outside the host, e.g. `https://例子.测试/%5B%E4%B8%AD%5D`.

JSON excludes a leading BOM, duplicate keys, invalid Unicode and nonfinite
numbers. Limits are 32 MiB per input, 64 container levels, 1 MiB of decoded
UTF-8 per key or string and 1,000 diagnostic entries.

### Exact JSON numbers (D30)

Each input spelling is checked separately. The coefficient can have up to 64
digits starting at the first nonzero digit, including trailing zeros. An
explicit exponent must be in [−64, 64], even for zero. Only plain integers
without a decimal point or exponent can have 65–128 digits excluding the sign,
and every digit after the 64th must be zero.

For nonzero values the order of the leading digit must be in [−64, 127].
For example, `1e-64` is accepted and `0.1e-64` is rejected. Canonical output
uses plain decimal notation, removes redundant fractional zeros and writes
all zeros as `0`. Equal accepted values produce identical bytes. Even `1e64`
round-trips through its 65-digit expansion. Each canonical number takes at
most 130 ASCII bytes including the sign. Document size limits apply separately.
These rules do not change decimal strings used for weights or thresholds.

The internal check establishes structure only. Synthetic tests provide no
empirical evidence about platforms, factual accuracy or research outcomes.

### Replay performance

Within a single scoring or analysis call, replay can reuse a successful
structural check for identical canonical bytes, the same definition, pinned
schema, formats and numeric rules. It retains at most 32 entries and 32 MiB
of input bytes. Every first read uses the strict parser. Later reads create
fresh containers with exact decimals. No validation cache is saved to disk.

Replay still reconstructs the full history and checks the external Plan digest.
Every scheduled pair contributes its own row. Report verification rebuilds the
groups and exact contributions. File identity, permissions, hashes, staging
readback and the final input check remain mandatory. The single-process pilot
targets 30 seconds and 512 MiB of peak working set on Windows. Actual times
depend on the machine and its workload.

## Rights and feedback

Original code, tests and schema use [Apache-2.0](LICENSE). Original technical
documentation by 秋鲸 Quinn uses CC BY 4.0. Original synthetic data uses
CC0-1.0. Third-party licenses remain in effect. Send feedback or security
reports privately to the maintainer, 秋鲸 Quinn, using redacted reproductions.
