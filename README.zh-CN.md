# GEO Eval

[English](README.md) · 秋鲸 Quinn · v0.1.0 · 本地资格审核候选

软件发行名为 `qiujing-geo-eval`。本地 `geo_eval` 包按内置 GEO Eval 对象定义校验一份 UTF-8 JSON。CLI 可创建和检查本地计划、导入观测、核验草稿、迁移历史记录、交换私人 Claim Matrix 候选、记录人工裁决、冻结数据、生成报告并复算。

## 离线候选与支持边界

GEO Eval 衡量可见性、事实准确性、引用支持、覆盖度、时效性和稳定性。[GEO-02](https://github.com/QiujingQuinn/qiujing-research/blob/dfe3a99169c61deabff53c551633fdbdc8b90039/GEO/engineering-practice/02/geo-evaluation-framework.md) 提供度量框架，[MECH-03](https://github.com/QiujingQuinn/qiujing-research/blob/dfe3a99169c61deabff53c551633fdbdc8b90039/GEO/retrieval-and-recommendation/01/ai-citations-and-recommendations.md) 区分提及、推荐、展示引用与实际影响，[GEO-16](https://github.com/QiujingQuinn/qiujing-research/blob/dfe3a99169c61deabff53c551633fdbdc8b90039/GEO/engineering-practice/06/research-data-contract.md) 提供复算依据。迁移历史数据须在取得授权后从 QiujingQuinn/qiujing-research 的 dfe3a99169c61deabff53c551633fdbdc8b90039 取得 GEO/engineering-practice/06/repro 原件，核查 Git 对象、清单和独立 Plan 摘要。本工程不附历史夹具，缺原件无法完整复算历史研究。

D34 依据 D33 将 0.1.0 的完整工作流限定为 Windows AMD64、CPython >=3.14.11,<3.15、本地固定 NTFS、非同步私人目录与单写者。范围内仅实测 3.14.11，后续补丁须复查。此前 M5 候选曾通过 3.13.17 安装和兼容性测试，3.13 不在当前发行和维护范围。请将源码、安装环境与数据分别存放，勿使用命令目录或源码树作工作区。共享盘、多写者和 macOS 不受支持。Linux 3.14 仅做安装、纯计算和工作区安全拒绝验证，候选 CI 待执行。

### 安装与复算两条合成观测

在候选工程根用 PowerShell 操作，准备[发行锁](locks/release.lock)对应的本地 wheel、平台锁对应的依赖及独立核验的 pip wheel。新环境、工作区和临时目录均须私人独占。示例全程离线。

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

Plan 记录和集合已排序，键排序后按紧凑 ASCII 转义 JSON 编码，末尾不换行。tests/test_release.py 核查上述独立常量和回答原件摘要。将 answer.txt 与 JSONL 第一条比较。两次尝试一次超时，有效覆盖 1/2。唯一有效回答提及目标，重复出现的同一事实计一次，提及率和事实准确率各为 1/1。两项预期命中一项。两条边各自部分支持，完整支持为 0/2，联合可确认编号和纸样条件。核对 expected.json、两份证据的裁决及 result 和 replay 的六个输出摘要。虚构样本不能说明真实平台效果。

### D32 本地批处理测量

原 30 秒先导未达。优化后源码三次分别为 61.2995846、62.4713777、61.2712880 秒。本机批准阈值为每次 90 秒和 512 MiB。此前 M5 候选在同一 Windows 11 机器上的 3.14.11 安装件在 1,000 槽、996 个回答和 24,310 对上生成相同六份载荷。

| D32 | s | MiB |
|---|---:|---:|
| 1 | 64.8387121 | 320.4765625 |
| 2 | 69.483838 | 321.75390625 |
| 3 | 74.7892228 | 319.61328125 |

限本机单进程批处理，不外推至 3.13，不承诺实时监测、高并发或 SLA。参见[安全](SECURITY.md)、[权利](COPYRIGHT.md)与[变更记录](CHANGELOG.md)。

## 从源码根目录运行

在本地 Git 工程根使用 PowerShell，沿用 Windows AMD64 CPython 3.14.11 的 `.venv` 和 [pyproject.toml](pyproject.toml) 列出的五项依赖版本。要求 Python >=3.14.11,<3.15，此处源码命令使用 3.14.11。以下命令直接导入本地源码，无需安装项目自身。

```powershell
.\.venv\Scripts\python.exe -IB -X utf8 -c "import sys,runpy; sys.path.insert(0,'src'); runpy.run_module('geo_eval',run_name='__main__')" --help
.\.venv\Scripts\python.exe -IB -X utf8 -c "import sys,runpy; sys.path.insert(0,'src'); runpy.run_module('geo_eval',run_name='__main__')" --version
.\.venv\Scripts\python.exe -IB -X utf8 -c "import sys,unittest; sys.path.insert(0,'src'); unittest.main(module=None,argv=['unittest','discover','-s','tests','-v'])"
```

帮助命令打印用法，版本命令打印 `geo-eval 0.1.0`，均退出 0。缺少参数或参数不受支持时退出 2。最后一条命令运行合成测试，包含本地 Git 隔离检查。

## 本地计划快照

请使用本地固定 NTFS 卷中预先建立的私人非同步目录，与源码分离。只允许一名可信操作者写入。工作区及受管对象须归当前用户所有，允许访问的 ACL 条目仅限本人、Owner Rights、SYSTEM 及管理员组。拒绝共享及无法安全核验的访问。此版其他文件系统和操作系统没有存储后端。

显式指定工作区。文件参数为相对于该根的路径或根内绝对路径，须精确拼写，不允许父目录组件、链接、备用数据流或别名。输入放在独立 inbox，输出的新目录须已有父目录。`locks`、`staging` 和 `independent-anchors` 保留专用。示例路径请换成自己的私人工作区。

快照根及其任意下级均不可用作工作区。根或任一祖先存在 manifest.sha256 标记时拒绝启用。保留目录及其下级同样不可启用。独立测试工作区应位于这些目录之外。

```powershell
$root = 'D:\Private\Study'
$entry = "import sys,runpy; sys.path.insert(0,'src'); runpy.run_module('geo_eval',run_name='__main__')"
.\.venv\Scripts\python.exe -IB -X utf8 -c $entry --workspace $root --json plan --spec inbox/spec.json --out plan-v1
.\.venv\Scripts\python.exe -IB -X utf8 -c $entry --workspace $root --json validate --bundle plan-v1
$expected = Read-Host 'Independent SHA-256'
.\.venv\Scripts\python.exe -IB -X utf8 -c $entry --workspace $root --json validate --bundle plan-v1 --expected-plan-sha256 $expected
```

`plan` 接收完整事前 Plan，须显式列举至多 10,000 个槽。仅当 `queries` 是空数组时可加 `--queries inbox/queries.csv`。CSV 采用 UTF-8，可带 BOM，按内置 Schema 中 Query 属性的原顺序写表头。含逗号、引号或换行的单元格使用双引号包围，内部双引号重复书写。理由用 JSON 对象，仅可空字段允许空单元格。不自动生成问题或重复次数。

输出包括规范 `plan.json`、候选 `plan-sha256.txt`、原件 `provenance/spec.json`、可选原件 `provenance/queries.csv` 和按各文件原始字节生成的 `manifest.sha256`。规范化排序对象键、记录身份和唯一集合，保留其他数组顺序与字符串原文，输出紧凑 ASCII 转义 JSON，末尾无换行。日期按 UTC 比较。单文件及规范输出各限 32 MiB，整批 100 MiB。采集前独立保管摘要和时间记录，不能用包内值自证。

## 导入和检查草稿

沿用上面的 PowerShell 变量。请指定完整计划目录、独立摘要和新的输出路径。每项研究使用独立私人工作区。以下示例先导入首批记录，再追加一批 CSV。

```powershell
.\.venv\Scripts\python.exe -IB -X utf8 -c $entry --workspace $root --json import --plan plan-v1 --input runs.jsonl --format jsonl --out draft1 --data-version 1.0.0 --expected-plan-sha256 $expected --dry-run
.\.venv\Scripts\python.exe -IB -X utf8 -c $entry --workspace $root --json import --plan plan-v1 --input runs.jsonl --format jsonl --out draft1 --data-version 1.0.0 --expected-plan-sha256 $expected
.\.venv\Scripts\python.exe -IB -X utf8 -c $entry --workspace $root --json import --plan plan-v1 --input more.csv --format csv --citations refs.csv --parent draft1 --out draft2 --data-version 1.0.1 --expected-plan-sha256 $expected
.\.venv\Scripts\python.exe -IB -X utf8 -c $entry --workspace $root --json validate --bundle draft2 --expected-plan-sha256 $expected
```

* CSV 严格按 `RunInput` 属性顺序，另可提供按 `Citation` 属性顺序的独立 CSV。引号和 BOM 同 Query。仅可空字段允许以空单元格表示 null。整数写规范十进制，`uncertainty_reasons` 填 JSON 对象，采集状态填契约枚举原值。
* JSONL 为 UTF-8，每行一份包含 citations 数组的完整 `RunEnvelope`，禁止 BOM、空行及独立引用文件。每行不含 LF 最多 2 MiB，末行可省 LF。
* 原文可填 `raw_text` 或相对于输入文件所在目录的 `inbox/ink.txt`，两者同时提供须 UTF-8 字节一致。文件主名仅允许 ASCII 字母、数字、下划线和连字符。保留原换行。须说明 null、未知状态、展示不确定及采集不完整的理由。
* 每槽固定一个 run ID。尝试从 1 显式连续编号，同批不得重复。首次时间须在条件窗口内，含起点、不含终点。重试须有理由，时间不倒序，不能替换首次。仅首次 `success`、`zero_result` 和 `refusal` 可附原生引用，须在同批带上首次记录。三者均须有原文。除 success 外各状态须给原因。`timeout`、`error`、`inaccessible` 保留为失败。`not_run` 须有未执行依据，无尝试、时间或原文。缺行槽位保持待决，空引用仍待核验展示情况。

首版用 1.0.0。追加时须指定已核验、计划相同的父草稿和更高的 X.Y.Z 版本。复用相同父记录，冲突时拒绝整批。新版本即使重放记录也保留本批原件。程序在工作区内检查研究和版本标记，排除保留目录。既有目标须独立核验通过且全部载荷逐字节相同才返回 `no_op`。预检不加锁、不暂存、不提交，正式导入仍须核查权限和并发情况。Attempt 至多 10,000 个，单文件 32 MiB，含计划、父包及原文的输入总量 100 MiB，含清单的输出另限 100 MiB。

草稿含规范 `plan.json`、`dataset.json`、`provenance/` 下的批次原件和版本映射、`raw/` 下的 UTF-8 原文及 `manifest.sha256`。验证时重放原件并比对草稿。必填标注版本从 1.0.0 开始，标注数组为空。事实、来源、引用支持、需求和治理仍待复核。前瞻导入的来源证据 ID 与版本须为 null。历史资产使用下方独立流程。

`validate` 核对计划包或导入草稿、引用关系、窗口、原件、清单及可选的独立小写十六进制摘要。未给外部摘要时为 `diagnostic_only` 和 `unanchored`。摘要匹配仅涵盖计划。渠道适用性和证据仍须单独核验。`--require-frozen` 要求独立摘要及完整重放通过的冻结包。不能据此证明事实或来源。

全局 `--json` 输出一份 DiagnosticReport 加 LF。退出码 0 表示成功、相同重放或仅诊断，1 为内部错误，2 为参数或解析错误，3 为契约、冲突或不支持的数据集检查，4 为完整性或不安全路径，5 为 IO、锁或资源限制，6 为验证后复算不一致。省略该选项时输出人读摘要。修订须用新目标。保留中断暂存和遗留锁待人工检查，恢复前核对已提交版本清单与独立摘要。重命名不能保证断电持久性或抵御恶意共同写入。

文件系统测试需要在工程同级预先准备私人目录 `04-M2-Test-Workspace`，在其中创建隔离的合成案例并留存待查。创建链接需要已有权限，受阻或跳过不能证明拒绝链接有效。

## 历史草稿与私人候选交换

在单独的私人工作区沿用上述 PowerShell 变量。仅处理获授权的输入，在包外独立保存计划摘要。示例作者、理由和时间应替换为实际核验记录。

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

提供完整 GEO-16 v1 目录，包括固定 Schema、按路径排序且以 LF 换行的清单、原协议、参考文件、预期摘要文件及原文。程序核对结构、关系、计划和重算诊断，仅读取输入代码字节，不执行。已发表夹具还须匹配已知清单摘要。原资产依各自权利条款私人保存。草稿保留 Run 身份、时间和原文，每个 Run 最多映射一次首次 Attempt。原标注和证据边留存于 provenance。实体 ID 可以是名称占位。回顾性工作政策采用 1.0.0 规则和 0/0.5/1 权重，独立性与等待时限未知，不推断需求或风险规则。

仅可修订能重放的历史草稿。提交完整 Plan、更高数据版本及独立留存的新旧 v2 摘要。理由须指明原始依据或人工核验记录。补正范围包括待定实体信息、缺失限定、来源版本映射、未知环境字段及相应理由。新增 Gold 来源引用时加 `--assets inbox/support`，把所引 UTF-8 文件放在 `inbox/support/provenance/` 下。不得改动既有键、观测、样本、分母适用性、窗口或政策。验证会重建迁移和每次修订，核对父清单、上一版计划字节及排序后的 JSON Pointer。独立摘要匹配仅覆盖当前计划，历史先后与来源真实性仍须外证。普通导入拒绝历史草稿。历史计划修订须在首次标注导入前完成。

Claim Matrix 0.1.0 需要六表 JSON 快照（schema_version 为 1）和 ClaimMatrixMapping。提供原件字节摘要、权限、许可、证据性质、实体绑定和左闭右开区间两端带偏移的本地零点。时区与夏令时依据由操作者确认，不确定时日界留空。快照至多 4 MiB，每数组至多 5,000 行，每字符串至多 10,000 字符，整数值遵守可移植 53 位范围，同时执行 D30。缺实体映射不生成 Gold，未确认日界或访问情况保留待决，明确不可用的来源仍为不可用。私人输出包含 `sidecar.json`、原件 `provenance/cm-input.json` 和 `provenance/cm-mapping.json`，以及 `manifest.sha256`。真实资料限制披露。治理声明不证明事实正确、AI 展示引用、联合支持或完成复核。验证只作交换重放诊断，不接受计划摘要。候选不会自动写入 Plan 或 Dataset。

## 人工复核与冻结

请先完成观测导入或历史计划修订，使用独立保管的当前计划摘要。导出后暂停，将副本放到 `inbox/review.json` 手工编辑。全部复核完成后才运行冻结。

```powershell
.\.venv\Scripts\python.exe -IB -X utf8 -c $entry --workspace $root --json annotation-export --bundle draft2 --out template --expected-plan-sha256 $expected
.\.venv\Scripts\python.exe -IB -X utf8 -c $entry --workspace $root --json annotation-import --bundle draft2 --input inbox/review.json --assets inbox/assets --out annotated --data-version 1.1.0 --expected-plan-sha256 $expected
.\.venv\Scripts\python.exe -IB -X utf8 -c $entry --workspace $root --json freeze --bundle annotated --out frozen --data-version 1.2.0 --expected-plan-sha256 $expected
.\.venv\Scripts\python.exe -IB -X utf8 -c $entry --workspace $root --json validate --bundle frozen --require-frozen --expected-plan-sha256 $expected
```

1. 导出包含 `annotation-patch.json`、`locations.json` 与 `manifest.sha256`。按相对路径只读查阅输入包原文，保留 UTF-8、CRLF 及组合字符。位置按 Unicode 码点从零计，区间左闭右开。默认不复制完整回答。已有引文、裁决和来源元数据仍可能敏感。
2. 用实际作者别名、时间及理由替换模板的 `REPLACE-ME`、0001 年时间和模板理由。保留父清单摘要及规则版本。全局标注版本从 1.0.0 起递增，统一更新所有标注与需求裁决版本，包括沿用记录。提交全部数组，说明所有未知、空值、不可取得的清单和不适用标签。治理快照采用 `governance_as_of`。移除过期理由。移除待办代表作者在此 Patch 确认处理，请记录依据，包括历史缺项的核验情况。
3. 对首次尝试的成功、拒答和零结果逐条复核。负面推荐仍可提及目标。同一回答中等义事实合并并保留全部片段。核对 Gold 有效期、市场、实体和版本。有限定渠道时，确定性匹配要求 Query 的 constraints 与渠道精确相同。判定正确时按适用 Gold 统一值、单位与限定条件。无 Gold 时须另有合法独立依据。分别记录单边部分支持与人工联合判断，说明限定条件和冲突。不能凭引用推断事实正确。
4. 新文件只通过 `--assets` 提供，全部资产已留存时可省略。按引用放入 UTF-8 的 `raw/*.txt` 与 `provenance/*`，包括 Gold 依据。新增资产使用新路径，旧路径复用要求字节相同。保留来源版本、许可和披露限制。展示字段不改，只补录实际观察的最终网址。迟补引用还要求所选原文含展示网址，并提供采集记录 `provenance/display-<citation_id 的 UTF-8 SHA256>.json`，恰含 `citation_id, run_id, displayed_url, displayed_locator, position, display_status, raw_sha256, selected_attempt_id`。采集依据、权利与语义仍须人工核实。
5. 每个移除的裁决均须在 `withdrawals` 指明类型、ID 和理由。显式修订或撤回依赖项。终止 ID 不复用，仅固定需求键允许新裁决续接。撤回保留历史。`provenance/` 下的 `import-<hash>` 按研究和数据版本关联操作记录、父数据集与清单、适用的原始 Patch、已处理待办及资产摘要。`view-<hash>` 关联研究和标注版本，`event-<hash>.json` 保存各次完整裁决或撤回。请保留这些私人命名空间。历史文件计入每份快照的文件与批次上限。

冻结从合法草稿生成新版本，要求每槽一条 Run、选定人工视图、适用覆盖及总体裁决齐备、历史可重放、无待办。核验后仍无法判断的项目保留有理由的 unknown。尚未完成的工作列入待办，确认无法补齐的残缺清单用 `inaccessible` 说明。验证从原件和 Patch 重建。请在包外独立保管清单，以识别本地全套记录被协同替换。历史锚点仍属回顾性。未提供自动标注、网址访问或隐私删除。

## 评价冻结研究并复算

沿用同一私人工作区和包外独立保管的 Plan 摘要。历史流程请先将人工复核命令中的 `draft2` 换成 `revised`，设 `$expected = $next`，将标注导入及冻结的数据版本分别提高到 1.2.0、2.0.0。历史输入仅限私人保管。两条路径都要先确认当前计划与读取权限，分析 ID 避免敏感信息。配置仅接受下列两个字段。政策摘要覆盖完整规范 analysis_policy，不能用来授权变更计划。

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

本地打开 `report.md`，先看 `gates.json`。其他确定性文件为 `metrics.json`、`groups.json`、`details.csv` 和 `issues.csv`。按组 ID 和指标 ID 追查贡献对象。CSV 按 UTF-8 文本读取，非空的 unit_ids、label、reason_codes、object_type、message 用 JSON 解析，空字段表示 null。`analysis.json` 绑定输入清单、版本、政策摘要及六份哈希。八文件清单还覆盖记录标注版本、系统和计时的 `provenance/environment.json`。在包外保管清单摘要。文件与包内哈希可被同时替换，单靠包内记录无法证明来源。

study 描述全计划。比较时查看固定问题、版本、条件和时间窗的分层。核心与宏组的市场和语言值采用 UTF-8 文本 SHA-256。风险子组仅通过父组 ID 追溯来源。七态须结合重试数解读。缺窗时无法计算完整时间序列的样本标准差。宏平均对层内核心问题等权，缺失时仅提供已知部分诊断。相似度按精确 pair 比率等权平均，保留错误事实。单重复组超过 100 个有效回答时相似度为 incomplete，原因为 `resource_limit`。按覆盖数和原因码区分排除与未知。低质量即使稳定也不代表优质。

Wilson 95% 取 z = 1.959963984540054，仅用于有独立抽样依据、标签完整的二元计数。重复核心、延续会话或条件不可核实时不报区间。独立性理由须人工核查。逻辑界限另列。模板跟随 analysis_version。两条命令都从冻结原件恢复精确贡献，包括超出 D30 的字段。六份载荷不含环境时间。门槛失败或局部 pair 超限可正常退出 0。退出 6 表示验证后确定性字节仍不一致。核查诊断，新分析使用新目录。同目标重放须核对原环境记录和完整预期载荷。每文件上限 32 MiB，每批 100 MiB，超限可能无法导出。合成检查不能证明真实平台效果或保证性能。

## 内存评价

内部函数 `geo_eval.scoring.score(payloads, expected_plan, expected_manifest)` 接收按相对路径索引的已核验快照原字节（不含清单本身），以及包外独立保管的计划和清单 SHA-256。它核对载荷并重放冻结历史，返回锚点状态、组记录（指标、贡献与问题）及门槛裁决。每个 Run 取首次尝试，重试只增加事件数。

GEO-02 提及率计入人工标注的零结果和拒答。固定总体有未知标签时，保留逻辑界限和已知条件率。适用性未知时不推算总体界限。事实准确率和引用支持率分别以可判定实例和可判定边为条件。展示证据覆盖率和核心事实召回率统计确认命中。人工联合支持可以让一个事实计入一次充分覆盖，单边标签不变。展示来源不能证明事实真值或因果使用。需求覆盖每个需求只计一次权重，治理使用独立快照，过时回答按适用 Run 去重。历史 v1 条件提及率单列。

关键严重错误可直接导致规则失败，可见性不能抵消。混合规则按各自样本计算，确认比例不能单独通过精确门槛。比率用精确输入计算，最后舍入至小数点后 12 位，中点取偶。

D31 保留计划中的原始十进制字符串。加权可见性和需求覆盖率的精确贡献、权重或其和超出 D30 无损表示范围时，仅受影响的数值字段为 null，所在记录标记 `outside_d30`。真实零值保留为 0。未知标签与未知适用性各自保留原因。可计算的比率保持相应状态，门槛使用舍入后的机器值。

请保管冻结数据及独立摘要。评分时先校验精确贡献，输出前再从已验证的计划、选定裁决、对象身份及分组成员恢复权重，核对汇总、界限、条件率和机器值。单靠空字段无法还原权重。生成报告和复算时均重复上述校验。

两个事实集合均为空时，回答对以 `empty_union` 排除，明细贡献字段为 null，相似度不适用，不参与平均。仅一侧为空、另一侧非空时相似度为 0。

`geo_eval.metrics.stability` 的稳定性函数接收选定的重复样本、一个回答对或含精确比率的可比时间窗。离散度描述总体，窗间标准差使用样本分母。不设 GEO 总分。

### 事实身份一致性

在整个当前视图中一致使用人工指定的 `semantic_key`。同一键下已明确的实体及版本、属性、带类型的值、单位和限定不能冲突。D30 将 701 与 701.0 视为等值，区分文本、布尔和数字。在同一核心问题、问题 ID 与版本、条件和窗口内，若结构化身份明确相同，且同一 Gold 快照经确认对两条事实均适用，则在其有效期内须用同一键，即使观测时点不同。两条事实均未关联 Gold 时，仅在同一 UTC 时点要求同键。原文表达、片段、来源、引用支持或正确性裁决不同，不改变事实身份。

不同组、不同 Gold 快照或 Gold 适用性未明确时，不强求共用一键。实体未明确或单位未知时同样保留人工判断。明确不适用的单位表示已知无单位。请人工核对自然语言等价性并统一结构化字段，尚未完成的工作保留待办。`semantic_key` 冲突返回 `conflict`，退出码 3。请基于合法父版修订输入。替换已有身份须显式撤回旧 ID、创建新 ID 并复核依赖，保留原始记录。

## 能力边界

内部函数 `geo_eval.validation.check` 接收字节和可选对象定义名，默认校验 `Dataset`，返回结构诊断报告。该 Python 接口仅供内部使用。D0.4 设计中的 [Draft 2020-12 Schema](src/geo_eval/contract/geo-eval-contract.schema.json) 沿用 D0.2 标识和标题，数据契约版本为 2.0.0。引用仅在本地解析。校验涵盖日历日期、带偏移的日期时间和 HTTP(S) URI，全程无需联网。

URI 支持中文域名。主机之外的方括号和中文请使用百分号转义，中文按 UTF-8 编码，例如 `https://例子.测试/%5B%E4%B8%AD%5D`。

JSON 拒绝开头的 BOM、重复键、非法 Unicode 和非有限数字。单份输入最多 32 MiB，容器最多嵌套 64 层，键或字符串解码后最多 1 MiB UTF-8，诊断最多 1,000 项。

### 精确 JSON 数值（D30）

每种输入写法独立校验。系数从首个非零位起最多 64 位，计入尾零。显式指数须在 [−64, 64] 内，零也受此约束。只有不含小数点和指数的纯整数允许达到 65–128 位（不含符号），且第 65 位起必须全为零。

非零数的首位数量级须在 [−64, 127] 内。例如接受 `1e-64`，拒绝 `0.1e-64`。规范化输出普通十进制，去除小数部分多余尾零，正负零统一为 `0`。合法的等值写法产生相同字节，`1e64` 展开为 65 位整数后也能精确回读。单个规范化数字含符号最多 130 个 ASCII 字节，完整文档仍须单独检查容量。权重、阈值等十进制字符串的规则不变。

内部 check 成功只说明结构符合要求。合成测试不能证明平台效果、事实准确性或研究结论。

### 重放性能

一次计分或分析调用内，仅当规范字节、对象定义、固定 Schema、格式及数值规则完全相同时，重放才可复用已成功的纯结构校验。最多保留 32 项，输入字节合计不超过 32 MiB。首次读取严格解析，后续读取重新构造容器并保留精确十进制数。校验缓存不落盘。

重放仍完整重建历史并核对外部 Plan 摘要。每个已调度回答对均保留独立明细。报告核验重新推导分组与精确贡献。文件身份、权限、哈希、暂存回读与提交前输入复查均须执行。Windows 单进程先导目标为 30 秒和峰值工作集 512 MiB，实际耗时随机器与负载变化。

## 许可与反馈

原创代码、测试及 Schema 采用 [Apache-2.0](LICENSE)，秋鲸 Quinn 的原创技术文档采用 CC BY 4.0，完全原创的合成数据采用 CC0-1.0。第三方资产沿用各自许可。反馈及安全问题请通过私人渠道向维护者秋鲸 Quinn 提交脱敏复现材料。
