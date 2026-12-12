# GEO Eval

[English](README.md) · 秋鲸 Quinn · 拟 v0.1.0 · 尚未发布

候选发行名为 `qiujing-geo-eval`。本地 `geo_eval` 包按内置 GEO Eval 对象定义校验一份 UTF-8 JSON。CLI 仅支持帮助和版本信息。

## 从源码根目录运行

在本地 Git 工程根使用 PowerShell，沿用 Windows AMD64 CPython 3.14.11 的 `.venv` 和 [pyproject.toml](pyproject.toml) 列出的五项依赖版本。目标范围为 Python 3.13–3.14，目前仅实测上述 3.14 环境。以下命令直接导入本地源码，无需安装项目自身。

```powershell
.\.venv\Scripts\python.exe -IB -X utf8 -c "import sys,runpy; sys.path.insert(0,'src'); runpy.run_module('geo_eval',run_name='__main__')" --help
.\.venv\Scripts\python.exe -IB -X utf8 -c "import sys,runpy; sys.path.insert(0,'src'); runpy.run_module('geo_eval',run_name='__main__')" --version
.\.venv\Scripts\python.exe -IB -X utf8 -c "import sys,unittest; sys.path.insert(0,'src'); unittest.main(module=None,argv=['unittest','discover','-s','tests','-v'])"
```

帮助命令打印用法，版本命令打印 `geo-eval 0.1.0 (unreleased)`，均退出 0。缺少参数或参数不受支持时退出 2。最后一条命令运行合成测试，包含本地 Git 隔离检查。

## 能力边界

内部函数 `geo_eval.validation.check` 接收字节和可选对象定义名，默认校验 `Dataset`，返回结构诊断报告。该 Python 接口仅供内部使用。D0.4 设计中的 [Draft 2020-12 Schema](src/geo_eval/contract/geo-eval-contract.schema.json) 沿用 D0.2 标识和标题，数据契约版本为 2.0.0。引用仅在本地解析。校验涵盖日历日期、带偏移的日期时间和 HTTP(S) URI，全程无需联网。

URI 支持中文域名。主机之外的方括号和中文请使用百分号转义，中文按 UTF-8 编码，例如 `https://例子.测试/%5B%E4%B8%AD%5D`。

JSON 拒绝开头的 BOM、重复键、非法 Unicode 和非有限数字。单份输入最多 32 MiB，容器最多嵌套 64 层，键或字符串解码后最多 1 MiB UTF-8，诊断最多 1,000 项。

### 精确 JSON 数值（D30）

每种输入写法独立校验。系数从首个非零位起最多 64 位，计入尾零。显式指数须在 [−64, 64] 内，零也受此约束。只有不含小数点和指数的纯整数允许达到 65–128 位（不含符号），且第 65 位起必须全为零。

非零数的首位数量级须在 [−64, 127] 内。例如接受 `1e-64`，拒绝 `0.1e-64`。规范化输出普通十进制，去除小数部分多余尾零，正负零统一为 `0`。合法的等值写法产生相同字节，`1e64` 展开为 65 位整数后也能精确回读。单个规范化数字含符号最多 130 个 ASCII 字节，完整文档仍须单独检查容量。权重、阈值等十进制字符串的规则不变。

校验成功只说明结构符合要求。合成测试不能证明平台效果、事实准确性或研究结论。

## 许可与反馈

原创代码、测试及 Schema 采用 [Apache-2.0](LICENSE)，秋鲸 Quinn 的原创技术文档采用 CC BY 4.0，完全原创的合成数据采用 CC0-1.0。第三方资产沿用各自许可。反馈及安全问题请通过私人渠道向维护者秋鲸 Quinn 提交脱敏复现材料。
