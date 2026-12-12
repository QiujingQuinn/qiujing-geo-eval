# GEO Eval

[简体中文](README.zh-CN.md) · 秋鲸 Quinn · Proposed v0.1.0 · Unreleased

The candidate distribution name is `qiujing-geo-eval`. The local `geo_eval`
package checks one UTF-8 JSON input against a built-in GEO Eval definition.
The CLI supports only help and version information.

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

A successful check establishes structure only. Synthetic tests provide no
empirical evidence about platforms, factual accuracy or research outcomes.

## Rights and feedback

Original code, tests and schema use [Apache-2.0](LICENSE). Original technical
documentation by 秋鲸 Quinn uses CC BY 4.0. Original synthetic data uses
CC0-1.0. Third-party licenses remain in effect. Send feedback or security
reports privately to the maintainer, 秋鲸 Quinn, using redacted reproductions.
