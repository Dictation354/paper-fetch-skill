# 三层测试

| 层级 | 责任 | 输入与执行边界 |
| --- | --- | --- |
| unit | 局部解析、状态、请求、错误分类、模型和渲染选项 | 最小来源片段或现有 contract scenario；依赖在边界 mock；允许临时文件和必要的线程 |
| integration | provider/service/CLI、acceptance、cache/artifact、安装器和进程契约 | 受控响应、代表性输入；真实浏览器仅使用已准备 runtime 和本地页面 |
| golden | 完整论文回放、HTML/XML 内容、资产集合、正负样本及来源 | 现有 canonical manifest/catalog/provider adapter；PDF 仅核对获取、身份、完整性、来源与原样传递。使用固定 Markdown 替换转换器，禁止真实 PDF 转换 |

首次运行前，用 `scripts/dev-bootstrap.sh` 准备仓库的 conda 开发环境。公式回放需要与源码配套的 MathJax 校验脚本。若安装版设置了 `PAPER_FETCH_FORMULA_TOOLS_DIR`，请在运行 Golden 和发布预检的终端中指向仓库已准备的工具目录。

```bash
export PAPER_FETCH_FORMULA_TOOLS_DIR="$PWD/.formula-tools"
PYTHONPATH=src .venv/bin/python -m pytest tests/unit -q
PYTHONPATH=src .venv/bin/python -m pytest tests/integration -q
PYTHONPATH=src .venv/bin/python -m pytest tests/golden -q
```

默认 pytest 和 `scripts/dev-preflight.sh` 执行 unit＋integration。发布前执行
`bash scripts/dev-preflight.sh --with-golden`，并完成部署说明中的 build/install
终验。`--with-golden` 与 `--fast`、`--skip-integration` 冲突即报错。
显式 golden 路径执行全部可执行样本，调试用
路径、nodeid 或 `-k`。不改变默认 worker 数，普通 PR/push CI 不运行 golden。

`tests/support/` 存放 transport、采集记录、服务调用和原文断言 helper，测试模块
不互相导入。原文证据仍由唯一 manifest 管理。golden 的 exact/ reviewed 内容
断言可显式使用 `support/replay.py`：同一 manifest 样本（含论文、路由和固定 adapter
选项）在本轮会话内构建一次，跨 worker 加锁复用；每次调用得到独立深拷贝。
临时结果不会写回 corpus，不跨会话复用。cache/retry/隔离和变更输入的测试直接
调用原构建器，保持独立运行。

全层保留默认网络和用户目录隔离。unit 收集及执行禁止真实进程、真实 PDF 转换、
整篇构建器及 canonical 全文输入读取；标记不能绕过边界。unit 可读取已登记的真实片段和
`_scenarios` 最小场景，并使用转换 mock。具体拦截入口见
[layer_policy.py](support/layer_policy.py)。

验证分层和证据规则的集成测试会启动独立的 pytest 子会话。同一配置下的用例共享子会话，
逐项核对 JUnit 结果。子会话最多使用两个 worker，外层仍按项目默认配置并行运行。

原生 macOS Solverr Chrome 生命周期门禁设置 `PYTEST_XDIST_AUTO_NUM_WORKERS=1`，单个用例仍可并发启动多个浏览器进程。测试复用预置的 Solverr 缓存，出版社 profile 在隔离目录中。

## 证据台账

`test-evidence.json` 是内部 v2 台账：每个模块声明默认分类，仅不同契约的测试
使用 `overrides`，新增普通测试无需逐函数登记。收集时直接应用分类；独立的
`test_evidence_ledger_integrity` 检查失效模块、例外和跨模块模板引用。
显式指定的路径全部位于 `tests/unit` 时，pytest 主进程跳过 Unit 禁止读取的真实全文 HTML、XML 和 Markdown 摘要，并将这些记录排除在可用目录之外。目录、文件和 node ID 可混用。真实片段和允许的场景样本仍校验摘要，来源声明、冲突、拒绝名单和合成来源提升检查仍生效。默认运行、混合路径、integration、golden 和独立目录验证执行完整校验。

主进程将已验证的目录与资产角色传给各 worker。每个 worker 继续审计收集期读取、共享 fixture、进程内缓存和跨 worker 构建缓存。
台账中模块默认的 `mechanism` 条目可省略 `reason`，表示仅验证最小片段、边界 mock 或流程契约。具体机制覆盖项必须写明理由，显式空理由无效。证据仅覆盖各项 `scope` 声明的机制，不能证明出版社原文完整性。
来源读取只证明使用了什么证据，不替代数值、对象归属、顺序和位置断言。

`template_gap: true` 标记曾登记的模板缺口，具体审阅、证据和剩余缺口使用 `template_review={status,scope,evidence_tests,remaining}`：
`mechanism` 证明局部机制，`covered` 关联该范围的离线内容测试，`partial` 列出具体缺口。
仅 `partial` 可有非空 `remaining`；引用必须指向已登记的内容测试，不能由机制或 live 代替。
review 不改变测试 kind 或资产来源。`evidence_cache` 与跨 worker golden cache 必须传播
read set。

来源分类、逐资产证据、签名 URL 回放、拒绝与撤回记录统一见
[Fixture conventions](fixtures/README.md)。测试运行结果保存在仓库外或已忽略的
本地运行目录，不作为当前测试的执行输入。

## 可选本地工具验证

工具应预先准备；以下命令不下载或安装图片工具。Windows 用 PowerShell 设置同名变量，
分别指向 `gswin64c.exe` 与 `vips.exe`：

```bash
PAPER_FETCH_TEST_GHOSTSCRIPT_BIN=/absolute/path/to/gs \
  PAPER_FETCH_TEST_VIPS_BIN=/absolute/path/to/vips \
  PYTHONPATH=src .venv/bin/python -m pytest tests/integration/test_offline_optional_tools.py -q
PAPER_FETCH_REVIEW_READER_ROOT=/path/to/LitRoot \
  PYTHONPATH=src .venv/bin/python -m pytest tests/integration/test_markdown_math_review.py -q
```

LitRoot 需已安装依赖；公式审阅工具用法见[部署指南](../docs/deployment.md#独立-markdown-公式审阅)。

原生 Darwin arm64 验证从安装入口准备 Solverr Chrome，再运行受管上下文及 profile 重开测试。

```bash
PYTHONPATH=src python -m paper_fetch.offline_setup --install-root <temp-dir> --prepare-browsers --non-interactive
PYTHONPATH=src python -m pytest tests/integration/test_chromium_runtime.py tests/integration/test_elsevier_solverr.py tests/integration/test_publisher_profiles.py -q
```

这些测试使用本地端点验证 Solverr Chrome 真实响应、下载和原生目录跨重启的 Cookie/localStorage。Windows 与 WSL 证据各自对应运行的平台。

## Live 测试

live 仅在本地具备合法访问条件时显式运行，依赖共享远端状态与浏览器线程边界，使用
`-n 0`。未启用 `PAPER_FETCH_RUN_LIVE=1` 时 publisher 测试跳过。
pytest 隔离用户目录、profile 和 storage-state，复用已由官方包管理器确认的浏览器依赖缓存；
出版社会话不写入共享 dependency cache。安装与准备见[部署指南](../docs/deployment.md#浏览器安装与准备)。

```bash
PAPER_FETCH_RUN_LIVE=1 PAPER_FETCH_LIVE_ARTIFACT_DIR=failures/live-publishers \
  PYTHONPATH=src .venv/bin/python -m pytest \
  tests/live/test_live_publishers.py \
  -q -n 0 --force-enable-socket -o junit_family=legacy --junitxml=failures/live-publishers.xml
```

publisher catalog 抓取用例只检查本地依赖、配置和凭据，直接执行 fetch；显式
CLI `browser-preflight` 保留为独立诊断。Oxford Academic 的 HTTP 正文测试可在没有可选资产浏览器时运行。
ESS Open Archive 直接检查平台所选浏览器的本地运行时。
报告保留 `preflight=null`、`preflight_seconds=0`；导航、readiness 与资产 timing 来自本次
fetch 的诊断，各资产时间之和不代表整次抓取墙钟时间。每个用例使用独立持久目录，
失败也保留结果与诊断。

publisher catalog 按默认 `body` 资产策略要求统一 acceptance 为 `complete`，记录每个 provider
终态、墙钟时间、readiness、导航和资产 timing。`live-acceptance.json` 按 runtime catalog
报告已执行和未执行项。只有结构化 challenge/auth/no-access 边界可 skip；解析失败、空壳和
未知错误仍为失败。skip 不代表 catalog 验证完成。严格本地/原图验收使用公开的两个严格参数。
普通 publisher live 不由 GitHub Actions 触发。

ESS Open Archive 样本取得同版本 `browser_pdf` 全文且资产验收完整时，允许只含
`weak_body_structure` 的降级，报告保留 `degraded`。
AIP 冷启动专项用五个独立 profile 验证 HTML 路线与完整 acceptance，按事件的阶段、组件和结果核对，
并将每轮结果写入 `aip-cold-stability.json`。

```bash
PAPER_FETCH_RUN_LIVE=1 PAPER_FETCH_RUN_AIP_COLD_STABILITY=1 \
  PAPER_FETCH_LIVE_ARTIFACT_DIR=failures/aip-cold-start \
  PYTHONPATH=src .venv/bin/python -m pytest \
  tests/live/test_live_publishers.py::test_aip_cold_start_stability_uses_html_for_five_fresh_profiles \
  -q -n 0 --force-enable-socket
```

IEEE 大型 GIF 专项独立运行，要求正文资产为 full-size、文件有效且由 Markdown 本地引用：

```bash
PAPER_FETCH_RUN_LIVE=1 PAPER_FETCH_RUN_IEEE_BROWSER_LIVE=1 \
  PAPER_FETCH_LIVE_ARTIFACT_DIR=failures/live-ieee-protected \
  PYTHONPATH=src .venv/bin/python -m pytest tests/live/test_live_ieee_protected.py \
  -q -n 0 --force-enable-socket -o junit_family=legacy --junitxml=failures/live-ieee-protected.xml
```

直连成功时核对 `direct_http`，浏览器恢复成功时核对平台所选后端及恢复 trace。
`asset-hashes.json` 保存目标和正文资产的 hash、size、fetcher、recovery 与 acceptance。
持续 AWS WAF 页面在 readiness 结束后以 `aws_waf_challenge` skip，不能视为成功访问。

补充材料点击专项使用新目录。`PAPER_FETCH_LIVE_CHROMIUM_PROFILE_SOURCE` 可指定已有合法状态的根目录，
测试从其中的 `<provider>/solverr/` 复制已关闭的持久 profile 到隔离目录。
无附件、缓存、skip 和访问阻断不算下载成功：

```bash
PAPER_FETCH_RUN_SUPPLEMENT_CLICK=1 PAPER_FETCH_LIVE_ARTIFACT_DIR=failures/supplement-click \
  PYTHONPATH=src .venv/bin/python -m pytest tests/live/test_live_supplement_click.py \
  -q -n 0 --force-enable-socket
```

Science 附件样本核对官方链接、落盘文件名、PDF 文件签名、60 页和首页 DOI。报告记录本次下载的字节数及 SHA-256。
Wiley 正文图件专项要求图片全部落盘、正文图为原图、公式无缺失且资产验收完整。直连核对落盘文件，
浏览器恢复还核对响应字节与会话复用。仅有公式图片回退时允许 `degraded`。
arXiv 专项要求摘要、HTML 正文和独立附件通过浏览器获取，允许同版本源码包和正文图直接通过 HTTP 下载。

live 结果保存在已忽略的 `failures/` 或仓库外，不用 `git add -f` 提交，也不作为 fixture。
诊断与上传目录按现有脱敏及 sentinel 检查；长期归档保留 JUnit、`live-acceptance.json`，
IEEE 专项再保留 `asset-hashes.json`。原始全文、图片和页面诊断仅用于对应失败的排查。

## 派生产物重建

Elsevier 已登记样本的派生结果由现有脚本重建：

```bash
PYTHONPATH=src:. .venv/bin/python scripts/refresh_elsevier_baselines.py
```

在临时副本运行。15 份 XML 使用 `scripts/refresh_full_read_baselines.py` 的通用回放与预期汇总逻辑。17 份 HTML 走 Elsevier 专用提取，其中已有完整文章的 13 份按 `article` 和 `markdown` 验收。每份样本完成计算后再写派生文件并维护原有输出哈希。保留源采集、资产、历史 API 记录与失败证据。

通用脚本可按登记样本 ID 重建并维护审阅契约的哈希。

```bash
PYTHONPATH=src:. .venv/bin/python scripts/refresh_full_read_baselines.py --sample SAMPLE_ID
```

## 随文附件离线验证

运行 `PYTHONPATH=src .venv/bin/python -m pytest tests/golden/test_attached_supplementary.py -q`。[回放测试](golden/test_attached_supplementary.py)按 Provider 能力声明核对样本覆盖。从原件确认附件所属论文、控件和目标地址，再分别模拟全部下载成功与首项失败。

- 成功时核对模型序列化往返、Markdown 相对路径、来源摘要和实际文件 SHA-256。删除一份文件后重新验收，确认能发现缺件。
- 首项失败时核对失败记录、其余文件和交付状态，防止把下载失败误判为没有附件。
