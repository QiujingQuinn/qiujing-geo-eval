# GEO Eval

[English](README.md) · 秋鲸 Quinn · 拟 v0.1.0 · 尚未发布

候选发行名为 `qiujing-geo-eval`。本地 `geo_eval` 包按内置 GEO Eval 对象定义校验一份 UTF-8 JSON。CLI 可创建和检查本地计划快照。

## 从源码根目录运行

在本地 Git 工程根使用 PowerShell，沿用 Windows AMD64 CPython 3.14.11 的 `.venv` 和 [pyproject.toml](pyproject.toml) 列出的五项依赖版本。目标范围为 Python 3.13–3.14，目前仅实测上述 3.14 环境。以下命令直接导入本地源码，无需安装项目自身。

```powershell
.\.venv\Scripts\python.exe -IB -X utf8 -c "import sys,runpy; sys.path.insert(0,'src'); runpy.run_module('geo_eval',run_name='__main__')" --help
.\.venv\Scripts\python.exe -IB -X utf8 -c "import sys,runpy; sys.path.insert(0,'src'); runpy.run_module('geo_eval',run_name='__main__')" --version
.\.venv\Scripts\python.exe -IB -X utf8 -c "import sys,unittest; sys.path.insert(0,'src'); unittest.main(module=None,argv=['unittest','discover','-s','tests','-v'])"
```

帮助命令打印用法，版本命令打印 `geo-eval 0.1.0 (unreleased)`，均退出 0。缺少参数或参数不受支持时退出 2。最后一条命令运行合成测试，包含本地 Git 隔离检查。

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

`validate` 核对上述快照布局、静态引用、窗口、基准范围、原件、清单及可选的外部小写十六进制摘要。未给外部摘要时为 `diagnostic_only` 和 `unanchored`。匹配仅涵盖计划。观测时点、渠道、证据、历史、完整数据集和冻结状态尚未核验。`--require-frozen` 始终拒绝。不能据此证明事实或来源。

全局 `--json` 输出一份 DiagnosticReport 加 LF。退出码 0 表示成功、相同重放或仅诊断，1 为内部错误，2 为参数或解析错误，3 为契约、冲突或不支持的数据集检查，4 为完整性或不安全路径，5 为 IO、锁或资源限制。省略该选项时输出人读摘要。修订须用新目标。保留中断暂存和遗留锁待人工检查，恢复前核对已提交版本清单与独立摘要。重命名不能保证断电持久性或抵御恶意共同写入。

文件系统测试需要在工程同级预先准备私人目录 `04-M2-Test-Workspace`，在其中创建隔离的合成案例并留存待查。创建链接需要已有权限，受阻或跳过不能证明拒绝链接有效。

## 能力边界

内部函数 `geo_eval.validation.check` 接收字节和可选对象定义名，默认校验 `Dataset`，返回结构诊断报告。该 Python 接口仅供内部使用。D0.4 设计中的 [Draft 2020-12 Schema](src/geo_eval/contract/geo-eval-contract.schema.json) 沿用 D0.2 标识和标题，数据契约版本为 2.0.0。引用仅在本地解析。校验涵盖日历日期、带偏移的日期时间和 HTTP(S) URI，全程无需联网。

URI 支持中文域名。主机之外的方括号和中文请使用百分号转义，中文按 UTF-8 编码，例如 `https://例子.测试/%5B%E4%B8%AD%5D`。

JSON 拒绝开头的 BOM、重复键、非法 Unicode 和非有限数字。单份输入最多 32 MiB，容器最多嵌套 64 层，键或字符串解码后最多 1 MiB UTF-8，诊断最多 1,000 项。

### 精确 JSON 数值（D30）

每种输入写法独立校验。系数从首个非零位起最多 64 位，计入尾零。显式指数须在 [−64, 64] 内，零也受此约束。只有不含小数点和指数的纯整数允许达到 65–128 位（不含符号），且第 65 位起必须全为零。

非零数的首位数量级须在 [−64, 127] 内。例如接受 `1e-64`，拒绝 `0.1e-64`。规范化输出普通十进制，去除小数部分多余尾零，正负零统一为 `0`。合法的等值写法产生相同字节，`1e64` 展开为 65 位整数后也能精确回读。单个规范化数字含符号最多 130 个 ASCII 字节，完整文档仍须单独检查容量。权重、阈值等十进制字符串的规则不变。

内部 check 成功只说明结构符合要求。合成测试不能证明平台效果、事实准确性或研究结论。

## 许可与反馈

原创代码、测试及 Schema 采用 [Apache-2.0](LICENSE)，秋鲸 Quinn 的原创技术文档采用 CC BY 4.0，完全原创的合成数据采用 CC0-1.0。第三方资产沿用各自许可。反馈及安全问题请通过私人渠道向维护者秋鲸 Quinn 提交脱敏复现材料。
