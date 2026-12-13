# GEO Eval

[简体中文](README.zh-CN.md) · 秋鲸 Quinn · Proposed v0.1.0 · Unreleased

The candidate distribution name is `qiujing-geo-eval`. The local `geo_eval`
package checks one UTF-8 JSON input against a built-in GEO Eval definition.
The CLI creates and checks local plans and imports observations into drafts.

## Run from the source root

Use PowerShell from this Git checkout with the existing Windows AMD64 CPython
3.14.11 `.venv` and the five versions in [pyproject.toml](pyproject.toml).
The Python target is 3.13–3.14. Only this 3.14 environment was tested.
These commands import local sources directly. No project installation is needed.

```powershell
.\.venv\Scripts\python.exe -IB -X utf8 -c "import sys,runpy; sys.path.insert(0,'src'); runpy.run_module('geo_eval',run_name='__main__')" --help
.\.venv\Scripts\python.exe -IB -X utf8 -c "import sys,runpy; sys.path.insert(0,'src'); runpy.run_module('geo_eval',run_name='__main__')" --version
.\.venv\Scripts\python.exe -IB -X utf8 -c "import sys,unittest; sys.path.insert(0,'src'); unittest.main(module=None,argv=['unittest','discover','-s','tests','-v'])"
```

Help prints usage. Version prints `geo-eval 0.1.0 (unreleased)`. Both exit 0.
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
Source IDs and versions must be null. Migration, annotation, freezing and
evaluation are unavailable. Unsupported historical assets block import.

`validate` checks a plan or import draft, references, time windows, originals,
manifest and optional independent lowercase hex digest. Without an external
digest the result is `diagnostic_only` and `unanchored`. A digest match covers
only the plan. Channel applicability and evidence require separate review.
`--require-frozen` always fails. No truth or provenance is certified.

Global `--json` emits one DiagnosticReport and LF. Exit codes are 0 for
success, identical replay or diagnostics, 1 for internal errors, 2 for
arguments or parsing, 3 for contract, conflict or unsupported dataset
checks, 4 for integrity or unsafe paths, and 5 for I/O, locks or limits.
Without this flag, read the human summary. Use a new target for a revision.
Retain interrupted staging and stale locks for manual inspection. Verify the
last committed manifest and independent digest before recovery. A rename
cannot ensure power-loss durability or protect against hostile co-writers.

The filesystem tests require a pre-existing private sibling directory
`04-M2-Test-Workspace` and create isolated synthetic cases there. They
leave cases for review. Link creation requires existing permissions.
A blocked or skipped test supplies no evidence of link rejection.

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

## Rights and feedback

Original code, tests and schema use [Apache-2.0](LICENSE). Original technical
documentation by 秋鲸 Quinn uses CC BY 4.0. Original synthetic data uses
CC0-1.0. Third-party licenses remain in effect. Send feedback or security
reports privately to the maintainer, 秋鲸 Quinn, using redacted reproductions.
