# 更新日志

> 历史记录：7.6.3 及更早版本的 MCP 接口和注册说明适用于当时版本；7.7.0 已迁移为 CLI＋Skill，安装器自动清理确认归属本工具的旧注册。

本文件是 [`CHANGELOG.md`](CHANGELOG.md) 的中文对照版，记录 `paper-fetch-skill` 所有值得关注的公共变更。

## 未发布

<!-- SCAFFOLD: changelog-unreleased -->

## 11.0.0 - 2027-01-02

- 更新 Python 和公式工具依赖。离线发布直接安装已校验的 Solverr 专用 wheel，避免禁网构建时重新下载。
- 各 Provider 独立提取 HTML/XML，统一论文模型记录阅读顺序、对象身份和最终位置。PDF 继续原样使用 pymupdf4llm 的转换输出。
- 结构化验收报告分别列出来源保真问题与交付错误，核对来源、请求、索引和实际文件的绑定。
- 改进章节层级与字节范围、公式替代表达、表格跨度、图片和附件的来源归属。保留两个抓取预设和五种任务用法。
- 启用 Solverr 1.11.0 原生服务和隔离依赖，浏览器安装包含 Selenium 与 Playwright。Linux 和 Windows x86_64 上的 AMS 继续用 Byparr。旧 chromium/ 登录目录不迁移，请用 `paper-fetch auth <provider>` 在 solverr/ 或 solverr-stealth/ 重新登录。
- 常规读取要求 manifest v7、验收 v5、对象索引 v2，章节索引和 CLI 回执保持 v3。HTML/XML 正文及独立附件要求提取修订 63。修订 62 及更早成品不再自动复用。用 `paper-fetch reextract --manifest PATH --output-dir NEW` 离线重建可信正文快照，保留原获取时间。
- AMS 核对原图的图号和分图，Oxford Academic 核验表格所需图片和缺件，Cambridge 区分已有 TeX 的备用位图与必须交付的图片型公式。

## 10.0.0 - 2026-12-30

- 图页、媒体重定向、离线重提取、补件和复用均核对文章、对象与媒体身份。区分限宽预览、明确原图和清晰度未知的图片，跨正文与附件检查重复图像，纠正独立来源区域的父节。HTML/XML 复用要求提取修订 52。
- PNAS 公式优先采用原页编号。Nature 图表引用按同篇原页的锚点归属，分开记录图表标题与说明。独立表页中的结构化表纳入对象索引，无需下载图片。提取修订号升至 51。
- 独立图页按对象核验图片，修正 Wiley 章节归属、PNAS 公式重复、整表位图与专栏登记，以及 PNAS 和 Science 图注字段。提取修订号升至 50。
- 统一使用 objects.json 记录来源对象、表示与文件，保留章节归属和渲染区间。
- 复用要求 v6 清单。旧来源快照经核验后可通过 reextract 离线重提取。
- 更新浏览器抓取依赖 anyio、curl-cffi、regex 和公式工具依赖 glob、minimatch 的锁定版本。

## 9.1.0 - 2026-12-29

- 正文抓取新增 `--save-source-snapshot`，可保存脱敏后的来源，`--artifact-mode all` 自动包含此功能。使用 `paper-fetch reextract` 可从完整快照离线重新提取正文，结果单独保存，原文和原快照保持不变。
- 新归档写入 v5 清单，继续读取 v3 和 v4。归档内的路径改为相对路径，整体移动论文库后可用 `lookup` 获取当前路径。直接读取清单的工具需适配 v5 的路径和请求字段。
- 新增按批次生成的归档索引。查找与复用会区分原始获取时间和提取修订号，按当前请求重新核验图片要求。只有明确标记为原图的正文图片才能满足原图要求。
- 提取修订号升至 48。章节索引 `sections.json` v2 记录父子关系和子节之后的父节续段，按节读取全部直属内容时请使用 `content_ranges`。图片索引可定位表格内的 HTML 图片。
- 更新 Patchright 至 1.66.1，更新公式工具依赖 glob 和 rimraf。

## 9.0.3 - 2026-12-29

- 支持用 `lookup --verify-assets --evidence-dir` 跨回执核验资产。使用 `fetch-assets --missing` 可对单篇或多篇论文补下载缺失或损坏的文件并复验。
- 批量抓取新增 `--stop-after-denials`，同一出版社连续拒绝访问达到阈值时暂停该出版社的后续任务。可用 `--batch-summary` 输出 JSON 汇总。两项功能默认关闭。
- PDF 下载改为流式写入临时文件，可配置 PDF 大小、页数和 arXiv 源码包解压上限。PDF 回退成功后仍保留浏览器退出信号。
- 提取修订号升至 47，排除 PNAS 播放器控件并识别单一规格图片。单个候选图片超出资源限制时，继续尝试其他候选。
- 更新 browserforge、NumPy、@isaacs/nonrecursive-glob-match、glob、minimatch 和 path-scurry 的锁定版本。Python 3.11 继续使用 NumPy 2.4.6。

## 9.0.2 - 2026-12-28

- 修复首次并发查询出版商时可能无法匹配对应全文来源的问题。
- 更新 annotated-types、regex、webcolors 和 glob 的锁定版本。

## 9.0.1 - 2026-12-27

- 明确科研问答中的技能使用规则。检索到关键论文后，即使用户未明确要求下载，也应主动获取并核验全文，区分全文证据与摘要或搜索片段。
- 更新 imagesize、regex、webcolors、glob 和 minimatch 的锁定版本。

## 9.0.0 - 2026-12-27

- **不兼容变更。** 将 `cacheable_read` 预设改为 `archive`，用 `attempt_id` 关联追踪事件。CLI 与 Python 接口变化见 [v9 迁移指南](https://github.com/Dictation354/paper-fetch-skill/blob/v9.0.0/docs/migration-v9.md)。
- 新归档写入 manifest v4，继续读取合法 v3 记录。回执保持 v2，验收报告保持 v3。补充材料统一从外层交付对象读取，保留非拉丁文字作者名。提取修订号升至 46。
- 使用 `lookup --doi DOI --manifest PATH` 核验指定正文快照，可加 `--verify-assets` 独立核验本地文件。章节索引支持按 UTF-8 字节范围读取。
- 诊断文件新增结构化补充材料清单。定向补图的详细结果和紧凑回执均提供文件大小及 SHA-256。修复 Frontiers 资产发现问题。

## 8.5.8 - 2026-12-26

- 新增 Cambridge Core 期刊论文支持。优先提取浏览器中的 HTML，必要时在同一会话获取 PDF。保留章节、附录、插图、图片表格和参考文献。页面脚本移除 TeX 时，从同次导航的原始响应恢复公式。使用 `--asset-profile all` 可同时获取补充附件。
- 保留参考文献 DOI 末尾的配对圆括号。提取修订号升至 45。
- 修复截断状态报告、资产索引和 arXiv 浏览器预检问题。Linux 和 Windows x86_64 的 AMS 浏览器后端依赖升级至 `invisible-playwright` 79.67.0 和 `invisible-core` 79.93.0。

## 8.5.7 - 2026-12-23

- Science 论文页已加载的读者来信（eLetters）和作者回复按页面顺序单独保存到 `body.md` 同目录的 `eletters.md`。保存成功后，CLI 回执提供 `eletters_path`。来信和回复不计入论文正文或全文验收。提取修订号升至 44。
- Linux 和 Windows x86_64 的 AMS 浏览器后端依赖 `invisible-playwright` 升级至 77.65.2。各平台离线包内置的 Node.js 升级至 26.15.1，公式工具依赖同步更新。

## 8.5.6 - 2026-12-22

- 修复 AMS 的 Byparr 后端在任务取消或超时后仍在后台执行 HTTP 请求的问题。
- 各平台的 Playwright 升级至 1.66.1。Linux 和 Windows x86_64 的 `invisible-playwright` 升级至 77.65.0，`invisible-core` 升级至 77.91.0。
- 新增对 RapidFuzz 4 的支持，更新公式工具依赖。PyMuPDF、pymupdf4llm 和 pymupdf-layout 的锁定版本升级至 2.3，部分 PDF 转换后的文本和排版可能随之变化。

## 8.5.5 - 2026-12-17

- 公式工具和离线包升级至 texmath 0.13.5。新版对格式错误的 MathML 和未声明的实体检查更严格。
- Linux 和 Windows x86_64 的 AMS 浏览器后端升级至 `invisible-playwright` 0.64.1。各平台离线包内置 Node.js 26.15.0，Windows 可选图片工具升级至 Ghostscript 10.08.1。
- Python 调用方改用 `render_html_markdown()`、`filter_inline_body_assets()` 和 `AssetDownloadOptions(document_fetcher=...)`，通过 `response.payload.reservation` 读取预算预留。元数据合并默认取首个非空值，请移除规则中的 `fill_empty` 和 `take_first_non_empty`。
- 自定义客户端须实现 `probe_status()`。浏览器诊断只做静态检查，进度与取消由调用方逐站调用 `preflight_browser_provider()` 处理。详见 [Python 迁移表](docs/architecture/overview.md#python-导入迁移)。
- 统一使用 `pymupdf` 和响应属性 `url`、`status`。CLI 参数、JSON 字段、PDF 转换和归档格式保持不变。

## 8.5.4 - 2026-12-16

- 各平台离线安装包和公式工具安装器将 texmath 升至 0.13.4，修正 MathML 转换后部分公式标识符中下划线的转义。提取修订号升至 43。
- Linux 和 Windows x86_64 的 AMS 浏览器后端更新至 `invisible-playwright` 0.64.0 和 `invisible-core` 74.88.0。
- Python 调用方可继续使用 `paper_fetch` 包根入口。部分内部模块已移除转发导入，模型类型改从 `paper_fetch.models.schema` 导入，抓取策略和异常改从 `paper_fetch.workflow.types` 导入。CLI 选项、JSON 字段和归档格式保持不变。

## 8.5.3 - 2026-12-15

- 浏览器组件 Scrapling 升至 0.5.4，移除对 `orjson` 的间接依赖。
- 单篇 DOI 可直接用 `paper-fetch fetch DOI` 抓取。网址和标题仍使用 `--query`，批量查询使用 `--query-file`。
- `lookup` 区分正文已核验和原请求的全部目标已满足。未命中时，`lookup.miss_reason` 会区分目录选择错误、归档校验失败和没有记录。
- 未取得全文时，回执可通过 `failure_details` 按执行顺序列出各次尝试的失败阶段、来源、HTTP 状态和重试信息。
- 改进 AMS 图表注中的公式提取、Wiley 的 MathML 恢复和旧版 PNAS 文章的原图识别。回执的 `acceptance.formula_summary` 区分原生公式图、转换回退和来源不明的图片。已确认的原生公式图通过本地文件校验后，不再因使用图片而降级。
- Python 调用方请从 `paper_fetch.workflow.batch_runner` 导入 `run_batch`，从 `paper_fetch.workflow.acceptance` 导入验收接口。`completion_callback` 现在直接接收 `BatchItemResult`。模型构建和渲染函数分别从 `paper_fetch.models.builders` 和 `paper_fetch.models.render` 导入。

## 8.5.2 - 2026-12-13

- 支持独立附件的 20 个来源在使用 `fetch --asset-profile all` 时同时验收正文和附件。附件不完整时保留可读正文和已下载文件，并在回执中报告失败。修复 AIP 附件的论文身份核对。
- 使用 `--reuse-existing` 时，即使整篇归档未命中，也可复用身份、质量和文件校验均通过的历史图片，仅下载缺图。`images.json` 记录每张复用图片的来源。
- 标题查询可结合作者姓氏和年份匹配 Crossref 元数据。AMS 支持通过 `fetch-assets --query` 在已授权的浏览器中发现图片。
- 分隔 Markdown 中相邻的行内公式，避免定界符冲突。区分默认和显式指定的 MathML 转换后端缓存，避免不同设置互相影响。
- `auth` 和 `browser-preflight` 使用浏览器原生 User-Agent，移除 `--browser-user-agent` 参数。出版社直连请求仍可通过 `PAPER_FETCH_BROWSER_USER_AGENT` 配置。
- Python 模块 `paper_fetch.workflow` 移除 `BatchRunner`、`BatchProgress`、`run_batch_async` 和 `progress_callback` 参数。批量调用使用 `run_batch`，通过 `completion_callback` 接收逐项完成事件。

## 8.5.1 - 2026-12-13

- 单篇和批量正文抓取新增 `--reuse-existing`。同 DOI、同设置的归档通过文件校验后可直接复用，回执通过 `resumed_from` 标明来源。默认流程仍会重新抓取。
- 修复 TIFF 源图写入临时文件时的 PNG 转换失败，避免 AMS 插图因文件扩展名回退到低分辨率图片。离线安装自检覆盖相同的临时文件格式。
- 支持从 AMS 旧式卷期网址直接解析 DOI，覆盖带年份、连字符和下划线的文章编号。
- 区分论文导出和 JSON 回执。向 `.json` 文件导出 Markdown 时给出提示，另存的归档副本可在验证归属和内容后独立更新。
- Python 锁文件更新至 filelock 4.5.2、flatbuffers 26.12.11、playwright-blocker 1.2.0 和 soupsieve 4.1.5。公式工具的间接依赖更新至 rimraf 6.1.5、glob 15.0.3、path-scurry 4.1.1 和 minimatch 11.0.13。

## 8.5.0 - 2026-12-12

- 标题查询无法确定唯一论文时，追加 Crossref 标题检索，合并候选并按 DOI 去重。仍有歧义时返回得分最高的五条。
- 批量抓取可在写入上一条结果时继续调度。归档索引按清单变化增量刷新，交付失败时不会发出成功回执。
- 资产回执分别统计合格预览和降级预览。独立附件任务的文本进度显示发现、落盘和失败数量。
- 将 Playwright 更新至 1.66.0。Linux 和 Windows x86_64 的 AMS 浏览器后端更新至 invisible-playwright 0.63.1 和 invisible-core 73.87.0。

## 8.4.12 - 2026-12-10

- 使用持久输出目录时先抓取新结果。新结果等级较低或抓取失败时，可交付经校验的历史全文。回执与清单同时记录历史来源和本次尝试。
- 同篇论文的主文件经历史清单验证归属和内容后可原子更新。历史结果排序和批量续跑保留正文的原始获取时间。
- 更早识别 Wiley 的稳定摘要页，并继续执行现有 PDF 回退。精简 Skill 的抓取与阅读指引。

## 8.4.11 - 2026-12-09

- 通过 `lookup` 校验并复用已交付的全文。`fetch` 获取新结果，并移除 `--prefer-cache` 和 `--reuse-from`。批量 `--resume-run` 仍可复用原批次中通过校验的结果。
- 每篇论文独立打开和关闭浏览器 context，登录态保存在各出版社的 profile 中。Wiley 按需加载文章信息面板，将资助信息纳入全文。
- 将 Python 最低版本提高到 3.11.5，使所有受支持版本都使用已修复的 Soup Sieve 4.1.4。POSIX 离线构建和安装采用相同的最低版本。
- 更新锁定的 Python 依赖 `curl-cffi`、`filelock`、`platformdirs`、`regex`，以及公式工具依赖 `brace-expansion`、`glob`、`minimatch`。Windows 内置运行时升级到 CPython 3.14.11 x64。

## 8.4.10 - 2026-12-08

- Springer 和 Nature 的附件可并行下载。符合条件的 Springer 正文 PDF、补充 PDF 和 Source Data 支持并行分段传输。服务端无法提供一致的文件版本时，回退到单连接下载。
- 显示 Springer 下载进度，在诊断中记录分段、重试以及 PDF 下载和转换耗时。
- 回执和清单区分补充材料索引与下载。Springer 正文使用 `--asset-profile all` 时同时验收随文材料的归档情况。正文回退到 PDF 时可复用已核实文章页发现的材料，并在图片索引中列出本地提取的图片。

## 8.4.9 - 2026-12-07

- Scrapling 升至 0.5.3，AMS 的 Byparr 依赖升至 InvisiblePlaywright 0.62.0 和 Invisible Core 72.86.0。若曾为旧版 InvisiblePlaywright 设置 `INVPW_TRUE_HEADLESS`，请取消设置。
- 更新锁定的 `regex` 和公式工具的 `glob` 依赖。

## 8.4.8 - 2026-12-07

- 批量抓取支持 `fetch --reuse-from DIR`，可从历史结果目录复用已验收的全文，并抓取剩余论文。回执和清单记录来源清单路径。
- 无版本 arXiv DOI 可匹配同篇论文的已验收全文，回执保留实际版本。指定版本时仍需精确匹配。
- 新抓取的内容与同名输出不同时，默认保留已有文件，`output_conflict` 回执指向新快照。可用 `--overwrite` 覆盖已有文件。
- 逐篇诊断和批次进度报告浏览器启动耗时。

## 8.4.7 - 2026-12-06

- AMS 正文先用当前浏览器 profile 抓取。站点要求认证时，交互式抓取在同一 profile 中完成认证和重开验证，再重试一次。非交互抓取返回 `auth_required`。
- Linux 和 Windows x86_64 的 AMS 抓取恢复使用 Byparr。对应平台的浏览器可选依赖和离线安装包包含 InvisiblePlaywright 和 Invisible Core。
- 修复 macOS 上 Chromium profile 重开和进程清理的问题。页面自动重载时在同一页面完成读取，调用侧漏收响应事件时保留实际导航的 HTTP 状态。
- 完善批量抓取控制和回执。认证期间让出全局执行槽，控制 stdin 提前关闭时报告取消事件，缺少书目证据时在回执中保留输入 DOI 和来源 trace。

## 8.4.6 - 2026-12-05

- 各受支持的平台统一使用 Scrapling Chromium。正文 HTML 候选共用就绪等待预算，正文判定未通过时继续尝试剩余候选。
- Springer 并行获取已验证属于同篇文章的独立表页。历史回放使用存档响应的最终 URL，核验表注归属和单元格段落顺序。
- 更新 `filelock` 至 4.3.3，Python 3.12 及以上使用 `pyee` 14.0.0。提取修订号升至 40，重新抓取时可刷新旧版缓存。

## 8.4.5 - 2026-12-04

- 批量抓取可以暂停派发，等待在途请求完成并落盘。用 `--resume-run` 续跑时复用通过校验的结果，只抓取其余条目。每次运行默认生成独立的批次汇总文件。
- JSONL 进度报告批次汇总路径，以及调度等待、浏览器 profile 等待和浏览器执行耗时。Science 等待浏览器 profile 时释放全局执行槽，其他来源可继续抓取。
- Springer 附件发现遇到 cookie 错误时重试，并区分发现未完成、确认无附件和仅有同行评审文件。Tellus B 的历史 DOI 路由到 Taylor & Francis。

## 8.4.4 - 2026-12-04

- The Innovation 通过官方 HTML 接口获取全文。批量阅读按 DOI 复用已验收正文。抓取和查找的紧凑回执给出公式替代表达数与缺失数。
- ESS Open Archive 按版本通过浏览器获取正文 PDF。附件可用 `--reuse-manifest` 校验并续传。`fetch` 拒绝重复的 `--query`，Springer 响应中断时保留连接错误分类。
- 提取修订号升至 39，重新抓取时可刷新旧版全文缓存。

## 8.4.3 - 2026-12-03

- 修复 HTML 和 XML 全文中公式、算法步骤、嵌套列表和插图前后的文字或链接遗漏。表头、列数不齐的行和表注保留在原表中。
- 作者标识和单位随对应作者显示，参考文献保留原编号、链接与附注。提取修订号升至 38，重新抓取时可刷新旧版全文缓存。
- 离线安装包内置的 Node.js 升至 26.14.0，Windows 图像工具 libvips 升至 8.19.0。

## 8.4.2 - 2026-12-02

- arXiv 通过浏览器核对官方摘要页和论文版本，再读取同版本 HTML。HTML 缺失或正文不足时获取 PDF。正文图片优先取自同版本源码包，选择 `all` 时也下载官方附件。
- 批量 `resolve`、`check` 和 `fetch` 的并发上限升至 16。浏览器正文来源的整篇抓取和 `fetch-assets` 每篇最多同时发起 4 个 HTTP 图片请求，符合恢复条件的图片按原图顺序通过浏览器重试。
- 修复 PNAS 正文表格被额外列为缺少 URL 的图片的问题，保留原表、题注与表注。提取修订号升至 34，重新抓取时可刷新旧缓存。
- 移除 `lookup --include-legacy`。单篇和批量查找均从 v3 manifest 校验并返回全文回执。CLI 包的公开导出收窄为 `main`。

## 8.4.1 - 2026-12-02

- 修复 HTML 和 XML 全文中图表内容遗漏或错位的问题。分图之间的说明文字保留在原位，表格保留对应的题注和表注，PLOS 正文中的图表引用保留原链接目标。
- Science 参考文献保留同一编号下的多条引文。作者信息中的 ORCID 链接随对应作者显示一次。
- 提取修订号升至 33，重新抓取时可刷新旧版缓存。
- 修复 Windows 从旧版升级时可能损坏 Codex 中文项目路径、导致 Codex 无法启动的问题。
- Playwright 升至 1.65.3，InvisiblePlaywright 升至 0.61.0 并配套使用 invisible-core 71.85.0，Scrapling 升至 0.5.2。原生公式转换器 texmath 升至 0.13.3.5，HTML/XML 解析器 lxml 升至 6.2.1。

## 8.4.0 - 2026-12-02

- 改进 19 个全文来源的 HTML 和 XML 提取。章节、参考文献及其注记按原文顺序呈现，多语摘要保留语言信息，图表和作者信息保留在所属位置。
- 改进 Nature 新闻文章和 SpringerLink 论文的全文获取。使用备用全文来源时保留原文章节，图像下载和渲染沿用来源中对应的图片。
- AMS 在全文标签页内定位正文，保留原位的图表、题注与作者注记。使用 Atypon 模板的出版社从各自的正文结构提取 Markdown。
- 提取修订号升至 32，重新抓取时可刷新旧版缓存。

## 8.3.1 - 2026-11-30

- 在同一出版社会话的新标签页打开补充文件 URL。直达失败后点击原附件控件一次，两种尝试各有 300 秒时限，结果按顺序写入逐篇回执。
- 取消论文资产默认的单文件和累计字节上限，继续执行显式配置的上限和 arXiv 源码归档保护。提取修订号升至 20，重新抓取时可刷新旧版缓存的资产结果。

## 8.3.0 - 2026-11-29

- Oxford Academic 结构化摘要保留一个原文标题，小节、段落和链接按原顺序呈现。Science 许可声明保留资助机构、项目编号和作者接受稿的许可条款。Springer 和 Nature 的伦理声明与利益冲突声明保留在各自的原文章节。
- 恢复 Copernicus XML 放在文末区的编号正文小节，保留书目中的显式数字标签。Copernicus XML 格式损坏或 AIP 页面仅提供 PDF 时，转入同篇论文的官方 PDF。
- Springer 独立表页无法提供表格时，原表位保留题注和官方链接。RSC 附件同时记录原始相对链接和解析后的下载地址。已下载的补充材料若能唯一匹配，Markdown 链接指向本地文件。
- 参考文献有已知 DOI 且显示文本中缺少它时，补上 DOI 链接；按输出预算缩短条目时保留完整 DOI。提取修订号升至 19，重新抓取时可刷新旧版缓存。

## 8.2.5 - 2026-11-29

- Linux 和 Windows x86_64 使用 Byparr 与 InvisiblePlaywright，macOS 及其他受支持的架构使用 Scrapling Chromium。浏览器扩展依赖和离线安装包按平台提供对应组件，Chromium 使用独立的出版社 profile。
- 点击下载补充材料时复用已核验的文章页与附件目录页。符合条件的图片直连下载和补充材料下载共享并发额度，点击、传输和超时诊断随逐篇结果落盘。
- 改进 arXiv 正文图片识别、IEEE 原图获取和 Copernicus 图片与补充材料并行下载。提取修订号升至 18，重新抓取时按新规则验收旧缓存。
- Copernicus 落地页、XML 和 PDF 共享全文请求期限，PDF 下载超时时记录下载耗时。
- 批量抓取失败时保留已解析的 DOI，并提示如何保留已有结果文件。符合条件的 Wiley Chromium 批量抓取在出版社导航超时后短时优先尝试 TDM PDF。

## 8.2.4 - 2026-11-28

- 修复 Chromium 只报告最终下载事件时 Science 和 PNAS 补充材料下载失败的问题。按点击链接的 DOI 和文件名核验同源下载地址，归档时保留已核验的文件名、原始链接和实际下载地址。

## 8.2.3 - 2026-11-28

- Linux、Windows 和 macOS 的出版社浏览器统一使用 Scrapling Chromium。`browser` 和 `full` 锁定 Scrapling 0.5.1（含 fetchers）、Patchright 1.64.4 和 Playwright 1.65.2。Chromium 使用独立持久 profile，从 Firefox 迁移后用 `paper-fetch auth <provider>` 重新登录。
- 更新兼容的 Python 和公式工具依赖，包括 2.2 版 PyMuPDF 相关包和 `brace-expansion` 5.1.0。
- 离线安装包内置 Chromium 运行时依赖。可在安装时预置浏览器，也可由首次浏览器操作按需下载。
- 在 AMS 网页完成人工验证后，`paper-fetch auth ams` 会重开同一 Chromium profile，确认保存的状态可用，再将其标记为可供后续请求使用。
- Chromium 发出下载事件但未报告对应网络响应时，仍可接收补充文件。
- 在同一浏览器会话中恢复 IEEE iframe PDF 和内联 `text/plain` 附件的原始字节。
- 修复 SpringerLink 将多语摘要、PDF 预览和附加信息中的文章要点误判为全文的问题。HTML 只有摘要时尝试同篇 PDF，PDF 不可用时保留摘要。提取修订号升至 17，重新抓取时按新规则验收旧缓存对应的论文。
- 明确 Skill 复用文件或回执、查询已知历史目录、抓取全文和解析身份的适用条件。新增 Unix 和 Windows 可执行示例，用于定位离线安装的 Python 并读取 PDF 附件。

## 8.2.2 - 2026-11-27

- 修复 macOS 上 Camoufox 下载 PNAS 补充材料时，附件链接在新标签页打开会超时的问题。

## 8.2.1 - 2026-11-27

- 多家出版社的 HTTP 资产下载上限提高至并发 4，仍受用户配置、单篇预算及同主机限额约束。需要浏览器恢复时，由页面所在线程串行执行。
- `fetch-assets` 先复用本地文件，再批量补取同篇缺图。结果按选择顺序返回，保留原资产 ID、正文位置及逐项失败原因。
- Science 图片索引复用带公式的正文图注。`sections.json` 新增 `subtree_end_line`，可直接读取含子节的整章。提取修订号升至 16，以便重新获取缓存中的旧图注。
- 完整正文落盘后，常规诊断省去重复的正文和摘要文本。`--artifact-mode all` 保留完整脱敏诊断。
- 改进出版社补充材料发现及点击下载与原文附件的匹配，覆盖 IEEE 多媒体附件、PNAS 文件名和 AIP 重定向。

## 8.2.0 - 2026-11-26

- 改进 HTML 和 XML 到 Markdown 的转换。多层表头与表体的合并方向不同时，能更准确地对齐数据列。正文图片优先按完整来源匹配本地文件，匹配有歧义时保留原链接。提取修订号升至 15。
- 改进 arXiv 官方 HTML 的章节划分，保留摘要后直接开始的无标题正文，并提取关键词、PACS 分类和作者注记。
- Elsevier XML 全文验收后，最多用 15 秒通过 Crossref 补全缺失的参考文献 DOI。正常零命中与服务故障分别记录，保留已匹配的 DOI 和原始引文顺序。
- 使用 `asset_profile=all` 时，Elsevier XML 补充材料保留来源附录标题、引介语和附件说明，附件优先链接已下载的本地文件。
- HTML 提取依赖 trafilatura 升级至 2.4.0，保留行内数学公式和表格锚点。

## 8.1.2 - 2026-11-25

- `lookup --query-file` 支持批量查找 DOI。启用 `--include-legacy` 后，可从 v8 和 v2 sidecar、旧 manifest 及带受管 frontmatter 的 Markdown 找回历史全文。历史结果仍标记为未经当前验收。
- 为公式图、插图和表格图记录 Markdown 位置。`fetch-assets --kind` 可按这三类图片筛选，紧凑回执在有位置记录时返回对应正文行号。
- 通过 NCBI 解析 PubMed 和 PubMed Central 链接，识别论文时排除浏览器验证页标题。`check` 探测失败时报告 provider、阶段、HTTP 状态、错误分类及是否可重试。
- HTTP 响应头和正文读取共用请求期限，全文抓取各次尝试记录耗时。为 Elsevier XML 参考文献 DOI 补全设定时限，保留到期前找到的匹配，并使用更严格的期刊引文证据。提取修订号升至 14。
- Linux 和 macOS 离线安装新增受管的 `~/.local/bin/paper-fetch` 启动器。指定 `--reuse-env-file` 后，两个离线 CLI 入口默认读取选定的外部环境文件，未激活安装环境的 shell 也适用。

## 8.1.1 - 2026-11-23

- 为成功、失败和取消的抓取逐条保存 `receipt.json`，使用 `--output -` 将正文写到 stdout 时也保留回执。文本进度显示回执目录，以及浏览器排队和执行耗时。
- `paper-fetch lookup` 支持在多个输出目录中查找已验收全文。启用 `--include-legacy` 后，可回退读取旧版 v2 sidecar 中的全文，并标记为历史结果、未经当前验收。
- 为 Wiley 公式图片资产记录从 1 开始的 Markdown 行号和列号，便于按阅读段落补取对应图片。
- 在 Wiley TDM 和 Copernicus 直连 PDF 的诊断中记录下载耗时、转换耗时和 Markdown 缓存状态。

## 8.1.0 - 2026-11-22

- 新增英国皇家化学会（RSC）期刊支持，识别 `10.1039/` DOI 和新旧两代文章 URL。先通过浏览器获取官方 HTML，必要时尝试同篇 PDF，可用 `paper-fetch auth rsc` 保存登录状态。
- 提取 RSC 正文、图文摘要、参考文献和补充材料，保留合并表格单元格、化学结构图和公式编号。提取修订号升至 13，新请求按当前提取规则处理。
- Linux 和 Windows x86-64 浏览器运行时升级至 InvisiblePlaywright 0.58.0 和 invisible-core 68.80.0。使用上游 POSIX 启动机制，并修复在新标签页打开 PDF 时的下载问题。
- 刷新 Python、Byparr 和公式工具的锁定依赖。trafilatura 保持 2.2.0。Camoufox 分支的 Playwright 锁定 1.62.0，Linux 和 Windows x86-64 分支锁定 1.65.2。

## 8.0.0 - 2026-11-19

本次稳定版提供 Linux x86_64 和 macOS 15+ Apple Silicon（均覆盖 CPython 3.11–3.14），以及 Windows x86_64（CPython 3.14）离线安装包。四个 macOS 安装包从原标签提交构建后补发至 v8.0.0。

### CLI、数据契约与缓存

- 将 `paper_fetch.cli` 拆分为子包，以强类型命令模型与显式输出规划统一驱动 `fetch`、`lookup`、`resolve`、`check`、`fetch-assets`、`auth`、`browser-preflight`、`doctor` 和 `update`。
- 新增 `paper-fetch lookup --doi DOI --output-dir DIR` 只读找回目录内未截断且快照完好的已验收全文，并为已完成全文生成从 1 起算的章节行号索引 `sections.json`（回执新增 `section_index_path`）。普通正文预设默认保持 `asset_profile=none`，仅 `--target supplementary` 默认下载附件。
- 将 `FetchAcceptanceReport` 与 `ManifestRecord` 升级至 schema v3（打包 `manifest-record-v3.schema.json`）：验收报告移除 `minimum_reader_schema_version`、`fetch.completed`、嵌套 `table`/`formula` 子分面、平铺的 `body_*`、`total` 与 `remote_links_preserved` 字段。正文资产计数从 `asset.body_assets` 读取，语义损失从 `content.semantic_losses` 读取。CLI 全文回执升级至 schema v2，精简身份和资产摘要。`fetch-assets --manifest` 要求 v3 manifest。`ManifestRecord` 移除顶层重复镜像的 `query`、`identity`、`doi`、`source`、`acquisition`、`fallback_codes`、`warning_codes`、`failure_codes`、`semantic_losses` 与 `asset_summary`，统一从 `record.request` 和 `record.acceptance` 读取，CLI `paper-fetch/receipt` 顶层便捷字段保持不变。
- 将 `FetchCache` sidecar 升级至 v8，仅写入单文件 `<doi>.<request_fingerprint>.fetch-envelope.json`，移除 `.paper-fetch-cache.json`／`.paper-fetch-mcp-cache.json` 缓存索引、缓存巡检模块与无指纹双写；读取时先精确匹配请求指纹，再按同 DOI 前缀扫描超集变体，经轻量头部过滤后再反序列化并核验目录内资产。

### 浏览器运行时、传输与安装

- 将原 `_playwright_browser` 与 `runtime_browser` 归位至 `providers.browser_runtime`（`html_fetcher`、`readiness`、`telemetry` 与 `sessions`），后端层拍平为单一 `ByparrBackend`；移除未使用的浏览器后端选择层、`RuntimeContext` 旧 `_camoufox_*` 转发属性及 `PAPER_FETCH_WILEY_PROFILE_DIR` 环境变量别名。
- 内聚化 HTTP 传输限流门控（`RequestRateGate` 统一管理同主机并发信号量、`Retry-After` 冷却与 QPS 时隙）及 HTML 资产两阶段下载状态机（`download`、`state`、`streaming`、`recovery`、`conversion`）；在 manifest `trace` 中记录 resolver、Crossref 元数据及 Springer HTML 请求、解析与正文提取阶段的 `duration_ms` 耗时。
- 移除 `legacy_cleanup` 模块及 Unix／macOS／Windows 安装、升级、卸载脚本对 7.6.3 之前旧 MCP 注册与 Codex 配置块的清理逻辑；精简 `docs/macos-adaptation-contract.toml` 至长期支持矩阵、安全不变量与原生证据边界；启用 Ruff `I`（isort）导入排序并同步 Skill 与架构文档。

## 7.7.2 - 2026-11-18

- `paper-fetch fetch-assets --compact` 输出单行版本化回执，包含逐图结果和实际文件的绝对路径。图注和下载诊断保存到独立的脱敏明细文件。普通调用继续输出详细 JSON。
- Skill 优先跨会话复用已有正文和图片。只缺图片时，从已有索引选出缺失项，再用原 manifest 一次补取。

## 7.7.1 - 2026-11-17

- 现代 AMS 文章 URL 可直接派生 `10.1175/` DOI，无需请求落地页，支持卷期与 AOP 的 HTML/PDF 路径；批量去重和缓存查询复用同一身份，再进入既有认证与获取流程。
- AMS 正文、补充材料及定向补图联网前必须有经人工认证和原生 profile 重开验证的保存状态。交互 CLI 先认证再继续，批量与跨进程按实际 profile 协调，提示写 stderr；非交互及 Python 返回 `auth_required`。兼容缓存与已有本地文件可直接复用。
- 三个抓取预设默认下载补充材料，显式禁止下载设置优先。schema-v1 回执新增 `target_satisfied`、脱敏 `error` 与资产验收原因码，保留生命周期状态及现有退出规则。
- 补充基于回执／manifest 的建库、内部阅读快照排除、公式定向补图及已安装 Python 的 PDF 阅读交接说明。

## 7.7.0 - 2026-11-16

### CLI 与 Skill 文件交付

- 移除 MCP 服务、协议依赖、console 入口、正文句柄、分页／导航及媒体转发；将可复用的缓存、文件核验与验收投影迁入协议无关模块。
- `fetch` 默认采用 `temporary_read`：将完整 Markdown、逐篇 manifest、诊断及图片索引保存到独立临时目录，stdout 返回含身份、验收、来源和绝对路径的版本化紧凑 JSON 回执。默认不下载正文图片、不使用持久缓存；显式输出、格式和资产选项优先。通过 `--output -` 显式导出正文到 stdout。
- 每个批量项完成后立即原子保存 manifest 并输出回执；保留按输入顺序生成的最终 JSONL、DOI 去重及取消后可独立读取的已完成结果。取得全文（含降级全文）返回 0，仅摘要、元数据或抓取失败返回 1，参数错误返回 2。
- 新增支持单篇／批量的 `resolve`、`check` 子命令，check 仅探测可用性。`fetch-assets --manifest` 复用已有论文身份与图片索引补取选定图片，不重新抓取整篇正文。缓存复用归入 fetch，旧索引仅兼容读取，新写入使用通用索引名。

### 浏览器协调与安装迁移

- 适配 Camoufox 159.0-beta.42：macOS 未启用系统代理时，正式浏览器及 GPU 探测在 Juggler 启动前显式采用直连，避免读取空 PAC 配置导致启动超时；保留已有系统代理配置和浏览器自动更新。
- 按规范化后的实际 profile 目录协调线程及多个 CLI 进程的浏览器任务。等待可取消、无排队超时，等待者让出批内执行名额；HTTP／API 路线与出版社限流保持独立。
- 取得 profile 使用权后建立浏览器预算，context 重用、重试及浏览器 fallback 共用剩余预算；排除切换 profile 的排队时间，区分并记录排队／执行阶段与耗时。抓取、补图、认证和预检继续由所属线程关闭 context 并释放租约。
- Unix／macOS／Windows 安装器、离线构建和分发验证不再生成 MCP 注册或 wrapper。安装、升级及卸载清理能够确认归属本工具的旧注册和 wrapper，涵盖自定义服务名；保留其他服务、原生登录态、论文及缓存。Skill `--check` 保持只读。
- Skill 主路径改为优先复用用户文件／已有结果、读取 CLI 回执、搜索与分段阅读本地正文，必要时定向补图。续读与报告依据实际交付和实际阅读的证据。将有效缓存、身份、验收及批量场景迁出协议专属测试，同步平台契约和验证流程。

## 7.6.3 - 2026-11-15

### 定向补取图片与阅读

- 新增 MCP `fetch_assets` 和 CLI `fetch-assets`，按 asset ID、已识别的图片 URL 或公式图片组补取指定论文图片；复用 provider 发现、下载校验与浏览器认证恢复，不重新抓取整篇正文或转换 PDF。
- 内容句柄保留图片索引与逐项获取结果，重复补取复用已有文件，正文快照、字符偏移和原始 acceptance 保持不变。按上限返回内联图片或本地路径，明确交付原因与临时文件归属；更新 skill，将问题所需的公式和图件面板交给宿主 reader 实际读取。

### 平台浏览器依赖与安装

- Windows／Linux x64 的 browser/full 安装不再包含 Camoufox，改用 InvisiblePlaywright 0.49.1、invisible-core 61.62.0 和 Playwright `>=1.58,<2`（锁定 1.65.2）；macOS 与既有 ARM 回退路径保留 Camoufox 0.5.9 和 Playwright `>=1.58,<1.63`（锁定 1.62.0）。Linux arm64 继续仅提供在线安装。
- 依实际引擎检查包、版本、状态并按需准备。Invisible 路径不导入或准备 Camoufox 浏览器及指纹模型，保留 Byparr 会话、原生认证目录、Cookie 同步、HTTP 请求及清理机制。
- 安装 smoke 与离线构建验证目标引擎，在 `components.invisible` 或 `components.camoufox` 记录实际包及 Playwright 版本，Invisible 另记录 core 版本；依实际安装集合生成依赖证据和 SBOM。同步平台契约，将依赖 Camoufox 包的测试移至对应平台的 integration 层。
- 更新 idutils、isbnlib2、jsonpointer、onnxruntime、Ruff 和 soupsieve 的兼容锁定版本，保留 Python／平台兼容分支及现有严格 pin；显式声明 Byparr 共用的 httpx 依赖。

## 7.6.2 - 2026-11-14

### MCP 内容交付与正文导航

- MCP 输出升级至 v4，fetch-envelope sidecar 升至 v7。acquisition 仅在结果顶层出现一次，单篇／批量从统一 acceptance 派生 fallback、warning、failure 三组原因码。manifest／完整 acceptance 保持 v2、cache index 保持 v3；旧 sidecar 按版本不匹配处理，不迁移。
- 精简补充材料和失败首包，将完整清单、来源 URL、逐项失败、acceptance 及 provider 原始诊断保留在可分页 diagnostics 快照；失败抓取同样提供诊断句柄，批量别名共享快照。公共参数校验统一返回结构化 `validation_error`，继续严格拒绝非法枚举、未知字段及越界值。
- 新增只读 `navigate_content`，提供保留 Markdown 的标题目录、章节范围和不区分大小写的字面搜索；返回原文 Unicode 码点偏移供 `read_content` 使用，不改写正文或重新获取。

### CLI、安装与诊断

- CLI 新增 `temporary_read`、`archive` 预设，仅补全未显式指定的选项，保留输出、资产和渲染参数覆盖。文本终态显示执行状态、acceptance、全文／摘要／元数据范围和实际路径；JSONL terminal 协议保持不变。
- MCP resource 与 `doctor --catalog [--json]` 共用运行时 catalog，直接表达补充材料 target、运行版本、解释器和安装来源；只有 catalog 可唯一对应时才提示规范 provider ID。
- PDF 转换器的导入和调用改为当前解释器启动的独立子进程，附带输出进入日志，Markdown 经独立结果通道原样传递，保留父进程转换缓存。diagnostics 记录实际 PDF 字节 transport 与最终 URL。
- Unix／Windows 直接注册和卸载 Codex MCP 时统一优先使用非空 `CODEX_HOME`，否则沿用宿主默认目录；认证错误保留 provider、人工检查／profile 重开阶段、实际窗口模式和原始 challenge reason。

### 元数据、身份与阅读说明

- 公开 `published` 字段直接替换为 `publication_dates=[{kind,value,source}]`，贯通全部 provider、合并、编解码、候选、渲染和文件命名。保留上游实际日期类型及多个日期，发表年份匹配排除 `created`，不保留旧字段兼容别名。
- 作者按完整姓名、首字母和仅姓氏证据一对一匹配，明确姓名冲突为零，保留现有置信度及分差阈值；贯通上游文献类型、relation、update-to 和关联 DOI，不自动替换身份或追加关联论文获取。
- skill 入口直接提供 fetch、分页和必要验收示例，补齐受管 CLI wrapper 发现及批量归档命令；移除固定重复 hash 和旧 bounded 字段检查，增加附件／DOCX 与指定图件交给宿主 reader 的短路径。

## 7.6.1 - 2026-11-14

- 为 Oxford Academic 接入独立 `target=supplementary`，覆盖 Python、CLI 及 MCP 单篇／批量入口；复用现有附件发现、签名链接去重和下载逻辑，不要求正文可读，保留论文身份校验与逐项失败报告。
- 精简 MCP 公共说明与工具描述，文本总量减少约 42%；保留工具用途、读写副作用及正文读取规则，参数、schema 和返回结构不变。

## 7.6.0 - 2026-11-13

### 原生抓取预设与 MCP 分页正文

- 单篇与批量抓取共用 `temporary_read`（默认）、`cacheable_read`、`archive` 预设；先展开预设，再合并显式参数，保留嵌套 strategy 和 `false` 覆盖。默认获取完整正文、全部参考文献并允许 metadata fallback，不请求正文资产；显式请求 body/all 资产时补齐下载参数，仍以显式覆盖为准。独立补充材料归档默认下载附件并保存材料索引。
- 抓取正文统一通过 `content_ref`、`read_content` 消费，保存 Markdown 后仍可分页读取；支持 Unicode 分页、批量别名句柄复用、闲置失效及容量限制。返回 `preset`、`effective_options` 和实际文件快照，缓存／输出 scope 必须来自请求路径或显式配置。业务载荷仅放在 `structuredContent`，显式请求的图片保留为独立媒体。
- 删除 `content_delivery` 和正文 inline 响应，移除批量抓取的 `detail`、`content_max_chars` 及片段统计；批量 JSONL 仍仅由显式 `batch_results` 启用。

### 统一模型与接口变更

- 完整 fetch envelope 仅保留一份 quality、acquisition 和结构化 trace，内嵌 article 只保存内容字段；独立 article 保留完整质量与来源信息。通过 `quality` 访问 envelope 质量，删除 `source_trail`、marker 转换、旧载荷投影、raw-only provider 适配及非 streaming transport 兼容分支。
- MCP 输出升级为 v3、fetch-envelope sidecar 为 v6、cache index 为 v3；旧版本缓存明确拒绝，不迁移或删除。acceptance／manifest 保持 v2，历史采集证据保留原字节；移除过时的兼容导入、构造器和包装入口，PDF 转换器输出保持不变。

### 原生浏览器 profile 与安装

- Provider 浏览器后端固定为 Byparr，继续按平台选择引擎；认证、预检和抓取共用 `publisher-browser-profiles/<provider>/` 原生目录，支持显式目录覆盖，凭证 scope 绑定实际使用的 profile 与可信摘要。
- 删除 JSON 浏览器状态模式、导入／导出设置及后端选择兼容别名；统一使用布尔开关 `--prepare-browsers` 准备所选平台引擎及 Byparr。安装和卸载只处理当前 skill 路径，同步技能、工具契约、部署说明及 macOS 适配门禁。
- 修正 Windows 升级门禁对固定 7.4.2 卸载器旧路径所有权的断言；在全新安装、同版覆盖升级和卸载中验证当前版本仅管理现行路径。

## 7.5.1 - 2026-11-12

### Provider 运行时与资产下载

- 分离 provider 静态定义与运行时懒加载，明确浏览器会话、各 provider 资产策略和结果组装的归属；保留 raw provider 适配、统一验收及资产预算预留的提交／回滚语义。
- IOP 在既有预算内调度 HTTP 资产下载，浏览器恢复仍在调用线程执行；改进 IEEE 资产与补充材料下载恢复，以及 Annual Reviews、MDPI 的补充材料点击处理。

### HTML 内容提取

- 保留 ACS 分段表格与分组表头、JATS 代码段、嵌套引用块、出版社图表标签及对象链接；DOM 规范化前与渲染后共用 MDPI 可见表格锚点映射。修正各出版社的局部提取和 arXiv 前置信息图标处理，PDF 转换器输出保持透传。
- 将提取修订号升级为 12，使缓存输出使用更新后的提取规则；更新受影响的 golden 基线与回归覆盖，保留采集来源记录；同步 provider 架构、提取和浏览器运行时文档。

## 7.5.0 - 2026-11-11

### 离线运行时与安装

- Linux x64、macOS arm64 和 Windows x64 独立打包官方 Node.js 26.13.0。公式工具、Playwright 与 Byparr 通过 `MATHML_TO_LATEX_NODE_BIN` 和 `PLAYWRIGHT_NODEJS_PATH` 共用包内运行时，保留显式环境覆盖及 Playwright 包内原始文件。安装器 manifest 统一锁定归档 URL 和官方 SHA-256，离线依赖证据与 SBOM 记录许可证、来源和实际可执行文件摘要。
- Windows 内置运行时升级为官方 CPython 3.14.10 x64，原生构建、依赖快照和证据目标改为 `windows-x86_64-cp314`，公开安装器文件名保持不变。原生门禁覆盖全新安装、从固定的 7.4.2 cp313 安装器升级、用户配置与下载文件保留以及宿主集成。
- Linux 离线安装默认使用 `/usr/bin/python3`，macOS 继续使用 PATH 中的 `python3`。新增 `--python <interpreter>`／`--python=<interpreter>`，优先级高于 `PAPER_FETCH_OFFLINE_PYTHON_BIN`；CLI 与 MCP 复用记录的解释器绝对路径，缺失或不兼容时在安装前明确提示。

### 依赖与公式工具

- InvisiblePlaywright 升级至 0.49.1、invisible-core 升级至 61.62.0；Byparr 私有 wheel 更新为 FastAPI 0.162.4、annotated-doc 0.0.6，并同步校验摘要。Python 锁文件更新 filelock 4.2.10、jsonpointer 3.11、markdown-it-py 4.3.0、regex 2026.11.9 和 soupsieve 4.1，保留解释器版本分支及 Python 3.11–3.14 支持。Playwright 1.62.0、trafilatura 2.2.0 和 pyee 13.0.1 保持不变。
- 公式依赖更新为 minimatch 11.0.7、balanced-match 5.0.0、commander 15.1.0，后两项 overrides 仅作用于对应上游包。公式 workspace 要求 Node.js ≥22.12.0，按锁文件核对所有已安装依赖版本，并通过 `npm ci` 更新旧的传递依赖；Node 版本过低时给出可选后端提示，保留核心安装。

- 在既有操作期限内等待新建的共享 Camoufox 页面注册到 Byparr 控制进程，修复文章与资产导航中跨进程页面事件的竞态。

## 7.4.2 - 2026-11-09

### 浏览器与 PNAS 获取

- 升级受管 Byparr 至 3.1.1。Windows/Linux x64 使用 InvisiblePlaywright 0.47.1 与匹配的 invisible-core 58.56.0；macOS 与 ARM 保留 Camoufox。沿用现有原生目录／JSON 状态归属、请求期限、取消和离线组件校验。
- PNAS 正文图片优先直连，失败后在已有浏览器 context 中优先请求原图字节，再尝试页面图片恢复；正文 readiness 在原预算内读取段落角色和文本。补充材料弹窗下载在关联页面事件前保留对应导航，避免漏掉重入的响应或下载事件。

### 文档与技能

- 对照代码修正浏览器平台分流、兼容后端值和 executable 约束；离线预置示例改为统一准备当前平台引擎与 Byparr。
- 修正技能中的单篇 MCP Markdown 默认覆盖、补充材料索引命名与紧凑 acceptance 字段说明；合并重复工作流、诊断和规则，保留五个预设、技能自包含及 PDF 转换输出透传边界。
- 精简用户、开发、测试和部署文档中的重复规则及过程性说明，集中维护主题契约与实现索引。

## 7.4.1 - 2026-11-08

本版本包含 7.4.0 记录的 Byparr＋Camoufox 统一浏览器路线及配置迁移变更；7.4.0 的正式发布未完成。

### macOS 发布门禁修复

- Byparr 原生浏览器测试向隔离子进程传递已预置的 Camoufox 依赖缓存，避免 macOS 门禁在每次启动时重新下载浏览器而耗尽请求预算。出版社 profile、cookies 和 storage state 继续隔离。
- 原生 macOS 门禁使用两个 pytest worker，限制浏览器及其 GPU 探测进程的同时启动；浏览器测试采用运行时默认请求预算，保留页面导航、原始响应、状态重开和取消验收。
- 弹窗与 iframe 自动验证测试等待真实下载事件后再清除 cookie 和开始下一阶段，避免旧弹窗的验证 cookie 覆盖新阶段的初始状态，并保留挑战证据与单次点击断言。
- 原生浏览器协议断开后等待其正常退出，避免所属进程提前终止 Firefox，导致 profile 中的 cookie 与 localStorage 未完成写盘。

## 7.4.0 - 2026-11-07

### 统一 Byparr 与 Camoufox 浏览器路线

- 全部浏览器出版社统一使用受管 Byparr v2.1.0＋Camoufox，覆盖正文、图片、附件、浏览器 PDF、预检和认证；Elsevier 浏览器阶段也支持 macOS。正文与资产阶段复用同一出版社 context，各阶段管理自有页面，运行时在所属线程释放会话。
- 自动处理受支持的 Cloudflare interstitial，导航和点击监控跟随原页面、弹窗、iframe 与重定向；同 context 串行解题，GET 恢复最多进行一次有界重试。保留真实 Response／Download、操作事件、请求期限与取消，登录、付费及其他挑战沿用访问限制。
- 源码安装按需准备锁定源码和私有依赖；各支持平台离线包内置完整上游源码、许可证、组件清单、摘要和适配记录，纳入 frozen snapshot、inventory、checksum 与 SBOM。复用 Camoufox 浏览器和指纹模型缓存，安装后提供统一准备及独立重试入口。

### 配置迁移

- 移除 FlareSolverr、系统 Chrome 与 ChromeDriver 路线。`PAPER_FETCH_<PROVIDER>_BROWSER_BACKEND` 的 `auto`、`camoufox`、`byparr` 均选择 Byparr＋Camoufox；旧 `flaresolverr` 值明确报错，改用 `auto` 或 `byparr`。删除 `PAPER_FETCH_CHROME_BINARY_PATH`，自定义 Camoufox executable 使用 `PAPER_FETCH_BROWSER_BINARY_PATH`；旧准备选项改为 `--prepare-byparr` 或 `--prepare-browsers byparr`。
- 保留既有状态归属：Windows/Linux x64 的 PNAS、Elsevier 在 `auto|byparr` 下继续使用过滤后 JSON；显式 `camoufox` 和其他支持的平台/provider 使用原生持久目录。状态模式独立于后端名称，不自动合并或迁移认证目录；旧 FlareSolverr 状态和历史采集来源保留原样。

### 依赖与使用说明

- 更新兼容的 Python 与公式 Node 锁定依赖，包括 cachetools 8.0.0、CycloneDX BOM 8.0.1、PyMuPDF／PyMuPDF4LLM／pymupdf-layout 2.1、Pydantic 2.14.3 和 Ruff 0.17.4；放宽 cachetools 与 CycloneDX BOM 的兼容上限。私有浏览器组件更新到 playwright-captcha 0.1.5、FastAPI 0.162.0、Starlette 1.10.0，并锁定所需依赖。
- 按主题集中安装、浏览器、provider、提取和测试说明，纠正 Elsevier API key 与浏览器状态、arXiv enrichment 和 AIP 获取描述；精简双语历史日志与技能说明，保留规则锚点、五个预设、自包含 skill 和 PDF 转换输出透传边界。

## 7.3.6 - 2026-11-05

### 离线安装流程与日志修复

- 每次安装只自动准备一次浏览器；终端可选配置和 Windows 组件选项只处理凭据、Ghostscript 与 libvips，图片工具安装仍默认不选。保留 Windows 五行请求协议及旧调用显式选择浏览器准备的能力。
- 按组件保存最新最终结果，进度状态仅实时显示；Python 校验明确报告就绪或不支持，已解决的缺项不再残留。浏览器结果增加稳定总体状态，只有选中的受支持后端全部就绪才报告成功。
- 统一 Linux、macOS 与 Windows 完成提示：清除旧结果，成功显示完成状态与结果路径，失败或取消保留核心安装并提供独立重试命令，跳过时显示手动准备入口。明确默认浏览器准备可能联网，跳过仅影响安装阶段，运行时按需准备保持不变。
- texmath smoke 改用捕获输出的 `--version`，成功静默、失败输出诊断；图片工具只报告一次带转换证据的就绪状态。仅在安装准备检查中将已知 Canvas/WebGL 随机回读警告缩为一行，保留指纹配置及其他警告。

## 7.3.5 - 2026-11-05

### Camoufox 准备修复

- 固定的 fpgen 模型下载请求失败时，回退到 GitHub 官方 Release API，获取同一 tag 和文件名的资产；保留 Camoufox 对压缩包及每个模型文件的 SHA-256 校验，校验失败不触发回退。
- 普通和持久 context 均在启动 Playwright 前准备指纹模型，覆盖自定义浏览器 executable，避免下载失败后产生已启动 Playwright 连接的退出清理报错。

## 7.3.4 - 2026-11-04

### 文档与技能指引

- 对照当前实现统一 CLI、MCP、浏览器后端和离线安装说明，修正浏览器按需准备、成功检查复用窗口、FlareSolverr 内置组件与状态存储，以及 Markdown 保存路径和缓存落盘语义。
- 精简技能中的固定预检、重复确认和额外验收流程，合并重复规则，保留五个预设、统一验收、来源追踪与合法访问约束。
- 删除版本迁移文档和历史收口记录，将现行文档中的沿革表述改为当前功能说明；修复导航与引用，保留完整中英文更新日志和回归证据。

## 7.3.3 - 2026-11-04

### 浏览器准备与离线组件

- 在 provider 实际需要浏览器时惰性准备后端。成功的在线准备检查复用 24 小时，失败或取消后允许重试；Camoufox 指纹模型沿用同一托管准备路径。
- Windows/Linux x64 离线包与冻结依赖快照内置固定的 FlareSolverr 源码、私有依赖、许可证和组件元数据。运行时本地校验内置组件，不再下载替代源码；浏览器与匹配的 ChromeDriver 继续独立准备。
- 安装完成后准备当前平台支持的全部浏览器后端，共用依赖处理，并通过真实后端执行临时空白页检查。后端选择由 provider 声明，Camoufox 与 FlareSolverr 复用公共 Playwright 页面流程。

- 在子进程中构建冻结浏览器组件，使 Windows 在清理临时目录前释放已加载的原生依赖文件。

- 冻结浏览器快照传输时保留上游隐藏文件；Windows 卸载清理运行时生成的指纹模型文件及空目录，保留用户数据与共享浏览器缓存。

### 运行时与批量资源归属

- CLI/MCP 通过共用执行会话管理批量请求归属、DOI 分组、结果分发与取消屏障。子请求状态保持独立，provider client 按需构造，浏览器会话在所属 worker 线程关闭。

## 7.3.0 - 2026-11-03

### 出版社浏览器目录与 FlareSolverr

- 认证、preflight 和抓取统一复用按出版社隔离的 Camoufox 原生持久目录，保留独占锁、旧 JSON 初始化及独立的可选 JSON 导出。认证完成后重开同一目录验证；能力缓存绑定实际使用的浏览器状态，无法取得有效摘要时不复用缓存。
- 为 Windows/Linux x64 的 PNAS 及 Elsevier 浏览器路线增加系统 Chrome 与固定版本 FlareSolverr 后端。源码、私有依赖和版本匹配的 ChromeDriver 共用 `flaresolverr/` 缓存，沿用摘要校验、文件锁和原子准备，结束后清理请求所属浏览器进程。macOS 和其他架构的 PNAS 继续使用 Camoufox，Elsevier 跳过浏览器路线。
- Windows/Linux x64 在核心安装后自动准备 FlareSolverr，覆盖升级和同版本重装。新增经确认的 Debian/Ubuntu 系统依赖与 Chrome 安装、非交互下载准备、有界的临时状态 CDP／空白页启动检查、结果汇总和独立重试入口。失败或取消保留核心安装；在线 `--lite` 与 macOS 跳过，运行时继续按需修复。离线安装器的该准备阶段可能联网。

### Elsevier 获取与来源保真

- 沿用 API XML → FlareSolverr HTML → API PDF → FlareSolverr PDF 顺序，保留实际响应状态、DOI/PII 身份核对及同 context 正文资产。补充 ScienceDirect 正文、MathJax 原始 MathML、原图和补充材料抽取，并以采集原文回放覆盖。
- Elsevier HTML/XML 输出保留来源章节编号、段落与列表归属、图注、双语摘要、书目顺序和结构化图文摘要。全文验收后仅通过有界、唯一匹配的 Crossref 查询补全空缺参考文献 DOI，保留来源引用及取消／期限语义。
- extraction revision 从 8 升至 11，使旧抽取缓存重新处理。PDF 输出继续遵守既有转换器边界，同步浏览器诊断、CLI/MCP 契约、随包 Skill 指引和 macOS 适配契约。

## 7.2.6 - 2026-11-01

### 浏览器版本选择

- browser/full extras 升级至 `camoufox==0.5.9`。`official/prerelease` 沿用上游排序，从正式版和预发布版中选择最新兼容浏览器；`official/stable` 仍仅接受正式版。本地 pin 复用采用相同渠道规则，保留版本/SHA pin、自定义 executable、更新间隔、进程锁与失败回退。

### 依赖更新

- 刷新 23 个兼容的锁定 Python 依赖，包括 Pydantic 2.14.2、python-dateutil 4.0.0、PyObjC 13.0、pytest 9.2.0、mypy 2.4.1 和 Ruff 0.17.3。保留 Playwright 1.62.0、trafilatura 2.2.0 及现有兼容约束。
- 原生 dual-context gate 可复用兼容的 stable/prerelease build，删除过时 addon 下载 hook，保留 runtime 与指纹模型复用。

## 7.2.5 - 2026-10-29

### 补充材料发现与认证修复

- 浏览器补充材料发现失败时保留原始原因、消息、详情及来源页，继续备用扫描并下载恢复出的显式附件，同时保持发现不完整。正文容器缺失仍允许从摘要页或付费正文页独立发现附件。
- 独立下载 Elsevier 补充材料时，仅向官方 HTTPS Object Retrieval 地址发送已配置的 API key。普通和流式下载均逐候选过滤请求头，并在跨源重定向时移除敏感认证；保留逐项失败和禁止下载时仅发现清单的行为。

### Linux 与 macOS 原地更新

- 替换受管组件前，在目标文件系统暂存完整新版并验证；运行时 marker、安装后必需的 skill 校验及已启用的 smoke 检查均在提交前完成。失败时恢复旧组件并保留原退出码，回滚失败则保留备份并报告位置。
- 运行时替换保留文献、用户自建文件和环境文件；成功后清理备份及源码/构建残留，再更新配置和宿主集成。

## 7.2.4 - 2026-10-27

### 独立获取补充材料

- Python API、MCP 单篇与批量抓取新增 `target="supplementary"`，CLI 新增 `--target supplementary`。独立核对论文身份，发现并下载出版社定义的补充附件、Source Data、Extended Data 和多媒体，不要求正文成功，也不获取正文 PDF。
- 返回结构化材料清单、逐项失败、发现完整性和来源记录，另存独立 Markdown 索引。区分完整发现后的空结果与发现失败；禁止下载时保留未归档清单。隔离正文与补充材料缓存请求，复用缓存前核验所需本地文件。
- 浏览器补充索引允许摘要页和正文付费页，保留附件访问限制与既有浏览器点击下载路径。同步验收、manifest schema、随包 Skill 指引及回归覆盖。

### 官方安装包更新

- 为官方安装环境新增 `paper-fetch update`。从 GitHub 最新正式 Release 中选择匹配当前平台和 CPython ABI 的安装包，校验 SHA256 后执行；当前版本相同或更新时跳过下载。
- Linux/macOS 复用当前 Python 和配置，通过既有安装器原地升级；macOS 解包前预检归档。Windows 启动已校验的图形安装向导，预选当前安装目录。源码和 pip 环境提示原有更新命令。

## 7.2.3 - 2026-10-25

### HTML 抓取与容器选择性能

- PNAS、Science 和 Wiley 正文就绪后，在浏览器所属线程的主上下文中同步读取 HTML、标题与 URL；出版社页面准备完成后重新捕获，导航竞态时回退原生读取，并保留取消传播与访问边界处理。
- 在单次只读 DOM 选择阶段复用容器评分与祖先选择结果；保留同分时的既有顺序，在可能修改文档的 refiner 前后清除评分缓存。
- 将 arXiv Atom 元数据与源码资产的独立请求间隔调整为一秒，保留并发 worker 的共享节流与 Retry-After 处理。

### 维护

- 精简随包 Skill 和专题参考，通过章节级指引按需读取预设、工具契约与验收规则。
- 分开记录 live 浏览器 preflight 与 fetch 耗时，保留 MCP 隔离环境，并在 Elsevier 旧 DOI live 检查中识别明确的访问限制。补充离线快照、评分复用覆盖，并同步 macOS 适配契约。

## 7.2.2 - 2026-10-24

### 浏览器更新间隔

- Fetch、认证、preflight 和直接准备调用共享滚动 24 小时的托管 Camoufox 更新检查记录。间隔内复用有效本地浏览器；缺失、损坏或不兼容时立即准备。检查失败也计时，跳过不延长间隔，取消不记录为完成；渠道、版本/SHA pin 或 Camoufox Python 包变化后重新判断。
- 在既有缓存锁内校验更新记录的路径归属和时间戳。记录缺失或无效时重新检查；写入记录失败保留准备结果，并向 stderr 报告诊断。

### PDF 依赖兼容性

- PDF extras 升级至 PyMuPDF 2.x 和 PyMuPDF4LLM 2.x，PyMuPDF、PyMuPDF4LLM 及 pymupdf-layout 均锁定为 2.0。保留上游转换输出和既有资产路径处理，不增加项目层格式清洗或内容修复。

### 维护

- 刷新 25 个兼容的锁定 Python 依赖，包括 cachetools 7.2.4、filelock 4.2.4、idutils 1.7.1、platformdirs 4.13.5、Pydantic 2.14.1 / pydantic-core 2.50.1、python-dateutil 3.0.0、httpx2 / httpcore2 2.16.0 和 Ruff 0.17.2。保留 trafilatura 2.2.0 与 Camoufox 兼容的 Playwright 1.62.0；Python 3.11.5 及以上解析 SoupSieve 3.0.4，较早的 Python 3.11 补丁版本使用 2.10。
- 将固定的 GitHub Actions 更新至 setup-python 7.1.0 和 setup-uv 10.3.2。

## 7.2.1 - 2026-10-23

### 浏览器运行时更新

- 将 browser/full extras 固定为 `camoufox==0.5.8`，托管浏览器默认跟踪 `official/prerelease`。通过 Camoufox 官方发现机制选择当前平台最新兼容版本，不自动升级 Python 包。保留显式渠道、版本/SHA pin 及自定义 executable，并在既有缓存锁内迁移仅有旧 active 的配置。
- 每次 CLI、MCP 和 Python API 抓取开始时检查并准备浏览器，包括纯 HTTP 请求和缓存命中。批量调度前统一准备一次，子任务及浏览器启动复用该结果，独立调用重新检查。更新失败时复用有效本地浏览器；没有可用浏览器时保留准备错误并继续 HTTP／缓存流程，实际需要浏览器时报告失败。core 缺少浏览器依赖或使用自定义 executable 时跳过托管更新；静态诊断保持只读，保留取消传播与批量终态记录。

### Oxford 行内图片

- 按 Oxford 原文位置保留图片、标识、图注和子图，避免在文末重复追加图片资产。每张原图只下载一次，原图失败时使用可用预览，无法获取资产时保留明确诊断与降级验收。
- 原生 dual-context gate 通过项目 preparer 准备兼容 prerelease 浏览器与指纹模型。

## 7.2.0 - 2026-10-23

### 原文保真与公式校验

- 渲染前使用随包提供的 MathJax 4.1.3 校验源 TeX。通过时保留内部命令、空白和环境；失败时只转换同一公式节点唯一配对的 MathML，并再次校验。没有可用回退时保留原 TeX 和诊断，通过既有质量与验收结果记录校验错误、转换后端及样式降级。
- 公式工具和离线安装包携带校验 worker、离线字形及 bbm、textcomp 支持。LitRoot 阅读器与独立 Markdown 检查器使用同步的同源引擎。保留嵌套美元符号、对齐方程、MathML 间距及控制词边界；纯货币数值保留为转义的普通文本。
- HTML/XML 提取保留原文章节、多语摘要、段落、列表、表格与表注、图注、科学行内格式、作者、参考文献及文末内容。DOM 清理前核验源 ID 和显式别名，保留引用和对象链接；输出没有对应本地锚点时使用已验证的来源页目标。
- PDF Markdown 以现有 pymupdf4llm 转换输出为边界，不再追加项目层的格式清洗或内容修复。刷新存档源基线，并将 extraction revision 更新为 8，避免把旧提取结果复用为当前输出。

### Codex skill 安装

- Codex 用户级 skill 安装到 `~/.agents/skills/paper-fetch-skill`，项目级安装到 `.agents/skills/paper-fetch-skill`；Windows 使用对应用户目录。新的 skill 目标不再由 `CODEX_HOME` 决定，MCP 配置位置保持原契约。
- 新 bundle 校验成功后才清理同 scope 旧副本。源码安装还兼容原自定义 `CODEX_HOME` skill 路径；卸载处理新旧目录，`--check` 保持只读并检查新目录。
- 精简 skill 触发描述和入口说明，更新 UI 元数据及浏览器准备提示；保留自包含 bundle、七份主题参考和自动发现。

### 维护

- 将锁定的 certifi 更新为 2026.10.19，修复发布依赖审计发现的 PYSEC-2026-4320。

## 7.1.1 - 2026-10-15

### 修复——浏览器正文等待与资产恢复

- Science 使用单次正常 HTML attempt，按实际引用目标 ID 检查非空、可抽取的引用文本。在现有 10 秒准备预算内合并读取引用与展开控件；预算耗尽时保留缺失引用诊断。
- AIP 的 governor 验证 URL 与可见验证证据同时确认终态挑战时，提前结束正文轮询；headed、headless 均保留挑战诊断。
- IOP 正文资产最多使用两个 HTTP worker，浏览器恢复与清理留在所属线程。恢复成功后，同 host 的待处理资产转入已验证的浏览器路线，并保留取消与下载预算清理。
- IEEE 原图链接索引仅在同一文章文档内复用，导航后失效。Taylor & Francis 批量读取表格控件、注入 DOM，保留逐表失败及既有处理上限。

### 维护

- arXiv 可选 Atom 元数据补充限制为一次请求尝试、10 秒 I/O 超时；普通网络失败保留已获取全文，取消与访问限制继续传播。独立元数据查询沿用原策略。
- 在当前抓取范围内复用 HTML availability 与付费墙分析，增加请求及浏览器阶段耗时诊断，并在对象 repr 中隐藏运行时环境变量值。

## 7.1.0 - 2026-10-11

### 调整——浏览器补充文件下载

- Science、Wiley、PNAS、IEEE、AMS、MDPI、Royal Society、Annual Reviews、ACS、IOP、AIP 和 Taylor & Francis 的浏览器补充文件改为串行点击文章页或附件目录中已有的控件下载。点击失败保留逐文件诊断，不再回退 HTTP 直链或 browser context request；纯 HTTP 分支和正文图片下载策略沿用现有行为。
- 下载事件和内联文件响应必须匹配本次控件目标及其重定向链。记录点击页、原始链接和最终地址，复用请求期限、取消、字节与类型验收、下载预算及原子落盘；每次尝试结束后恢复文章页、关闭本次 popup 并移除监听器。
- 保留各出版社的控件处理：Wiley supporting accordion、IOP 附件目录与 ID、IEEE Media 标签及文件名／附件 DOI 控件、Annual Reviews Supplemental 标签，以及 MDPI 可见链接或 supplementary modal。IEEE 跟踪参数不同的下载地址对应到已发现的同一附件，MDPI 保留模态框中实际点击的原始版本链接。

### 维护

- 刷新兼容范围内的 Python 锁定依赖：filelock 4.1.0、platformdirs 4.13.0、Pydantic 2.14.0 / pydantic-core 2.50.0、Ruff 0.17.0、SoupSieve 3.0.1、jsonpointer 3.2.1、pycparser 3.11、Python 3.12+ 的 NumPy 2.5.4，以及 ONNX Runtime 1.31.0。trafilatura 保留 2.2.0，Playwright 按 Camoufox 兼容约束保留 1.62.0。
- 固定的 GitHub Actions 更新至 upload-artifact 7.0.2、download-artifact 8.0.2 和 setup-uv 10.3.0。

## 7.0.4 - 2026-10-08

### 修复——Science 引用加载

- 使用 DOM 引用覆盖检查和一次原生滚动，等待延迟出现的 Science 参考文献列表及分批加载的引用。展开控件和轮询共用剩余请求预算，最多等待 10 秒；展开动作超时后继续检查，预算耗尽时报告实际缺失的引用目标。

### 维护

- 锁定的 Camoufox 更新至 0.5.8，同步其配对浏览器 `official/156.0.1-beta.36` 的说明。兼容范围内的锁定依赖更新为 cachetools 7.2.1、filelock 4.0.12、platformdirs 4.12.4、iniconfig 2.3.1、jsonpointer 3.2.0、opentelemetry-api 1.45.1、orjson 3.13.0 和 tomli 2.5.0。
- 保留 trafilatura 2.2.0 和现有 `<2.3` 上限：隔离验证确认 2.3.1 仍会改变行内 LaTeX 公式和表格引用的 Markdown 转义。

## 7.0.3 - 2026-10-05

### 浏览器运行时兼容性

- 锁定的 Camoufox 更新至 0.5.7，默认准备与 Python 包配对的浏览器（本版为 `official/156.0.1-beta.34`）。已安装的配对版本直接复用，不查询上游 release；缺少配对版本时不再回退到旧 active browser。用户显式选择的渠道或固定版本继续覆盖默认配对。
- 浏览器预检按配对规则检查本地 runtime，保持只读，不修改 active 配置。原生 macOS gate 改为先准备配对浏览器及 fpgen 指纹模型，再验证两种 context 模式。模型下载到 fpgen 包目录，不包含在 Python wheel 中；离线使用浏览器前须在该目录可写时完成准备。

### 维护

- 准备 texmath 时，`cabal update` 最多尝试三次，失败后分别等待 2、4 秒。连续更新失败仍停止 Cabal 编译，离线构建仍拒绝缺失 texmath；编译本身不重试。外部工具失败时输出受限长度的日志尾部，同时保留完整临时构建日志，便于排查发布失败。
- 刷新锁定的 Python 依赖，包括 MCP 2.3.0、filelock 4.0.11、Ruff 0.16.10 和 mypy 2.4.0。Camoufox 使用 fpgen 替代 BrowserForge。trafilatura 限定为 `>=2.0,<2.3`（锁定 2.2.0），避免 2.3.0 改变既有公式及表格引用的 Markdown 转义。

## 7.0.2 - 2026-09-27

### 依赖兼容性

- 允许 filelock 4.x 和 Playwright `<1.64`；开发锁文件更新为 filelock 4.0.4、Camoufox 0.5.6、Playwright 1.62.0。Camoufox 当前仍要求 Playwright `<1.63`。使用 Playwright 1.61 及以上版本时，需要准备 beta.30 或更新的 Camoufox 浏览器；下载前拒绝不兼容的候选，旧固定版本需要显式重新指定。原生 macOS gate 同步准备 beta.30。
- 固定的 Haskell setup action 更新至 2.12.1。
- 刷新所有可解析的 Python 依赖及 npm 锁文件，包括 MCP 2.2.0、Pydantic 2.13.5、urllib3 2.8.0 和 xmldom 0.9.12。setup-uv 升级至 10.2.0，texmath 升级至 0.13.3，配套 GHC 9.14.1 / Cabal 3.18.1.0；Windows 内嵌 CPython 和 libvips 的已校验资产分别更新至 3.13.15 / 8.18.7。

## 7.0.1 - 2026-09-27

### 修复——出版社图片与资产诊断

- Wiley 正文图片与公式位图改为在一个专用 Camoufox 会话中串行导航，保留原始响应字节，并核对响应、导航与已加载图片的归属。公式资产优先；候选共享单资产及请求预算，保留挑战恢复和预览回退证据，取消时清理会话。此路径不再追加直接 HTTP 重试、canvas 导出或独立图页发现；正文公式语义及验收标准保持不变。
- Taylor & Francis 图片导航改为等待响应提交后验收图片字节，避免反复等待 `DOMContentLoaded` 超时而丢弃原始响应、转入 canvas 输出。
- Elsevier XML 组装现在保留已下载图、表和补充文件的耗时、尺寸、下载层级、获取器及来源信息。浏览器图片诊断正确记录实际 Camoufox 后端，不再出现字符串 `"None"`。

## 7.0.0 - 2026-09-19

### 升级行为

- 确认同篇正文付费墙或官方全文 API 的 entitlement 拒绝后立即停止后续候选、重试、PDF 恢复和资产下载。允许降级时保留已收到的摘要及元数据，并返回真实来源和访问诊断；隐藏提示、其他论文提示、普通 403 和单个资产拒绝不据此阻断可读正文。
- PDF 正文以现有 `pymupdf4llm` 转换结果为边界，停止项目层的格式清洗和内容修复。不要依赖旧版修整后的标题、空白、引用或表格格式；允许的落盘资产路径改写仍保留。
- 提取修订号由 5 升至 6，6.2.4 及更旧的提取缓存不再作为当前结果命中，升级后的首次请求可能重新获取论文；已有文件不主动删除。迁移步骤见 [7.0 升级说明](https://github.com/Dictation354/paper-fetch-skill/blob/v7.0.0/docs/migration-v7.md)。

### 正文与资产修复

- 修复多家出版社 HTML/XML 中的行内语义、标题、引用、图表、公式及后置内容的丢失、重复或错位，保留对象身份与原文顺序。PLOS 按论文 DOI 和对象 ID 直接绑定已下载文件，未下载对象保留官方远程 URL；部分下载不缩减 acceptance 分母。
- 收敛 IEEE PDF wrapper、PNAS 正文等待、Science 引用展开和各 provider 图片候选等局部恢复行为，沿用现有请求预算、合法访问边界和来源追踪。

### 维护与兼容性

- CLI/MCP 参数、五个预设和公开结果格式沿用现有契约；本次主版本变化集中在访问终态、PDF 输出与缓存升级行为。

## 6.2.4 - 2026-09-13

### 新增——离线安装可选配置向导

- Linux/macOS 离线安装器与 Windows EXE 在核心安装成功后提供可选向导：安全保存 Elsevier/Wiley 凭据、检测或安装受支持的系统与图片工具，以及准备 Camoufox 并验证本地空白页启动。下载和安装默认关闭；非交互和静默安装跳过向导，可选步骤失败不影响核心安装成功状态。
- Linux 分别提供浏览器依赖与图片工具的 APT 安装选项，macOS 复用已有 Homebrew。Windows 固定并校验官方 Ghostscript EXE 与 libvips ZIP，验证实际图片转换并记录工具归属。升级保留凭据及可选工具，可选卸载清理保留用户新增文件和共享缓存；跳过 Camoufox 后仍保留既有运行时自动准备机制。

### 修复——Taylor & Francis 公式与原图

- HTML 提取依据明确的 DOM 语义区分公式引用和行内数学，保留公式编号及子项标题，并通过 acceptance 报告转换损失。官方全尺寸图片替换匹配的预览图；提取修订号递增，使旧提取缓存失效。

## 6.2.3 - 2026-09-12

### 修复——Wiley 补充材料下载

- 补充文件链接首次可见后立即通过页面 DOM 激活，避免面板在展开动画期间重新隐藏导致下载停滞。下载继续使用浏览器事件、对应响应元信息及共享请求预算。

### 修复——输出文件名中的出版年份

- CLI 和 MCP 自动文件名现在从出版日期任意位置提取首个不与其他数字相连的四位年份，支持 `20 October 2020`、`October 20, 2020` 等格式。缺失或无法识别的年份仍使用 `unknown`，出版日期元数据保留原值。

## 6.2.2 - 2026-09-09

### 变更——Camoufox runtime 自动准备

- CLI、MCP 和库调用的浏览器抓取、浏览器预检及交互认证现在在实际启动浏览器前自动准备 managed Camoufox。未固定版本时检查所选渠道的最新兼容版本；固定版本时只补全对应版本，有效本地副本直接复用且不查询版本。复用同一浏览器不会重复准备，无浏览器的请求不检查更新。
- 更新查询或安装失败时保留校验有效的本地 runtime；没有可用 runtime 时沿用现有 provider 错误处理报告准备失败。显式 executable 路径仍由用户维护，缺失的 Python 依赖仍需用户安装。

### 修复——managed runtime 安全与协议输出

- 准备操作通过进程锁串行修改共享 cache，锁内重新检查本地状态，只修复经路径校验的目标版本目录。更新失败时恢复原 active 配置，不清空 cache；配置损坏、不安全路径及 symlink/reparse 路径明确报错，macOS managed bundle 保留原生启动布局。
- 下载和准备输出写入 stderr，保持 MCP stdout 的 JSON-RPC 契约。`doctor` 和 `provider_status` 继续只读；安装器不下载浏览器 runtime，离线包不内置浏览器 binary。浏览器文档、agent/MCP 指引及 macOS 契约已同步启动前自动准备规则。

## 6.2.1 - 2026-09-08

### 新增——arXiv 官方附件

- `asset_profile=all` 现在在 HTML 和 PDF 路线下载同论文、同版本的官方 Ancillary files。摘要页身份核验会将无版本输入固定到明确版本，后续 metadata enrichment 保留该版本。附件在 `Supplementary Materials` 中只展示一次，并保留来源和逐文件失败证据。默认 `body` 及禁止资产落盘的请求不执行附件发现。

### 修复——出版社补充材料下载

- Wiley 补充文件改为在文章浏览器会话中点击匹配链接下载。折叠或重绘的面板在有界等待内重新展开，通过下载事件及对应响应获取文件字节和元信息；缺失链接、阻断页面和超时保留诊断，并受共享请求预算约束。
- Annual Reviews 从补充材料区获取官方 PDF、MPG 附件，并核对父论文 DOI。Frontiers 通过同篇 supplemental-data API 唯一匹配相对附件名，无匹配的文件仍明确标记为未归档。
- AMS 纳入正文引用的本篇补充附件，并按 URL 去重。IOP 同时识别 `SM` 和 `supp` 编号的附件链接。AIP ZIP 链接及 Taylor & Francis 下载链接现在提供正确的附件文件名。
- Oxford Academic 优先使用附件区链接，排除正文 PDF 和非 HTTP 导航；等价的 CDN 签名链接在下载前去重，实际下载保留完整 URL。
- Elsevier 不再下载已有 MathML 语义的公式位图，合并重复的 accepted-manuscript PDF 引用，并在生成补充材料链接时使用匹配资产的本地路径。

### 修复——浏览器正文等待与资产执行

- AIP 正文 readiness 在剩余请求预算内最多等待 90 秒，正文稳定后提前结束；超时仍保留诊断和 PDF fallback 的剩余预算。
- Browser 资产规划现在接收 provider client；Silverchair 图页恢复在两种受支持浏览器后端下均保留在调用线程执行。

## 6.2.0 - 2026-09-07

### 新增——CLI 实时进度与协作式取消

- 单篇和批量抓取新增 `--progress auto|text|jsonl|none`，在 stderr 输出进度，stdout 继续用于论文正文或 JSON。默认 `auto` 仅在终端显示文本；JSONL 按原始输入序号报告阶段、资产计数和终态 manifest record。
- `--progress jsonl --control-stdin` 支持通过命令取消单个输入或整批任务。取消保留已完成结果和原始输入顺序；重复 DOI 共享的工作仅在全部依赖输入取消后停止。终态事件在产物提交和工作线程清理后发送，最终批量 JSONL 仍是一次性生成的输入有序结果文件。

### 修复——Oxford Academic 正文内图片

- Oxford Academic HTML 现在在转换为 article model 前，将已下载的预览图链接改写为本地资产路径，保留图片在正文中的位置并避免重复图片。未下载图片保留远程链接，部分下载失败仍保留验收证据。

### 变更——论文技能触发与阅读指引

- 技能描述现在覆盖全文获取和可用性探测，包括代理为回答问题搜索证据时发现的明确论文候选；现有五个预设均补充了选择条件。
- 批量指引在身份解析前即执行每次最多 50 条的限制，保留原始 index，并在解析后跨块按规范 DOI 去重。完整阅读和比较任务复用合格本地正文，或沿用现有阅读预设逐篇获取；compact 结果和 bounded 截断片段不能视为已读全文。
- 仅探测可用性的任务按逐项证据、错误和未调度状态报告，不要求全文 acceptance，也不自动升级为抓取。Fetch/cache 示例显式选择接口支持的引用参数，既有授权、cache scope、落盘和来源边界保持不变。

## 6.1.6 - 2026-09-07

### 修复——Nature 扩展资产与 Wiley 图片获取

- Nature Extended Data 表格和图片现在归入 supplementary scope：`body` 排除它们，`all` 通过现有图片下载路径获取。表格匹配不再假定展示编号等于页面 URL 序号；老版表图须匹配页面标题、论文回链、图片 DOI 和表格内容容器。表图保留 Markdown 引用，未取得的扩展资产保留来源和结构化失败证据，进入统一验收。
- Wiley 公式位图现在接受大于零的自然宽高，并要求精确匹配目标图片 URL，避免替用页面中的其它图片。公式和正文 figure 图片导航改为等待导航 commit 与图片就绪，不再等待图片文档的 `DOMContentLoaded`。
- Wiley 正文 figure 现在优先获取出版社高清候选，页面导出与图片导航均要求实际加载的图片 URL 匹配当前目标。预览回退保留来源、尺寸和高清失败证据，并标记 `download_tier=preview`、`preview_accepted=false`，由统一 acceptance 报告质量降级。

## 6.1.5 - 2026-09-05

### 不兼容变更——统一 MCP 探测入口

- 删除独立 `has_fulltext` MCP 工具，不保留别名，工具总数从十个收敛为九个。单篇改用 `batch_check(queries=[query])`，从 `results[0]` 读取 `probe_state`、证据、警告和逐项错误；歧义候选现在位于逐项 error，不再使用旧单篇工具的顶层错误语义。
- `batch_check` 仅接受默认的 `mode="metadata"`，删除 article 抓取路径；保留 schema-v2 metadata 字段、输入顺序、规范 DOI 去重、逐项 context 隔离、共享 transport、provider lane 限流、取消与进度语义。底层 Python `probe_has_fulltext` 服务及 provider catalog resource 保持不变。
- 正文检查改用 `batch_fetch`，以每项 `acceptance` 判断结果。无需落盘时显式使用 `modes=["article"]`、`detail="compact"`、`save_markdown=false`、`no_download=true`、`prefer_cache=false`、`artifact_mode="none"`、`strategy={"asset_profile":"none"}`，且不传 `batch_results`；不改变 `batch_fetch` 现有默认值。

### 变更——技能工作流指引

- 在本地/cache 检查前确定任务意图和请求参数，临时阅读不要求选择缓存目录。保留五个预设，沿用用户明确选择和已有授权，避免重复确认。
- 按任务选择需要阅读的参考章节和验收报告细节，明确 runtime 准备与访问边界；获得已核验文本后继续完成用户要求的总结、比较、翻译或提取。

## 6.1.4 - 2026-09-05

### 修复——出版社浏览器与资产获取

- AIP 直接使用正常 HTML attempt，取消媒体拦截及 Adzerk/Crossmark 空脚本响应，保留现有非持久会话和正文 readiness 检查。
- IEEE 原图恢复现在复用浏览器会话中匹配的文章链接：图片通过站内查看器获取，表格图片链接通过临时浏览器标签获取。恢复过程验证原始响应字节，保留逐资产失败报告和预览降级。
- Springer/Nature 优先下载已知原图候选，仅在需要时请求图页；延后发现仍在同一次资产解析和预算内完成，保留表格页面补齐和预览降级来源。
- Science 最终页面现在采用当前候选中 URL、DOI 匹配的最新已完成主框架导航响应，避免初始拒绝响应覆盖随后成功加载的文章；iframe 和无关响应不能替换文章状态。
- PNAS 仅拦截精确匹配的侧栏统计接口，并记录 `blocked_sidebar_metrics_count`。三组冷会话对照未证明稳定提速，浏览器页面处理仍是性能限制；文档记录的 PMC 无浏览器实验尚未接入获取流程。

## 6.1.3 - 2026-09-04

### 变更——provider 与 browser 所有权

- 文章来源 provenance 现在读取 catalog 中各 route 显式声明的 source：优先按精确 route name 选择，并兼容只携带 route kind 的 PDF recovery payload。ACS、Science、PNAS 的通用 source 与 Wiley 共用的 browser source 保持不变。
- Browser landing page、provider 与资产 URL 检查统一复用 catalog hostname matcher，同时保留 provider domain、route host、候选构造集合及 MDPI/Frontiers 精确网络边界的不同语义。

### 变更——schema 与仓库维护

- MCP request schema 现在让 fetch、batch、cache 与 browser-preflight 路径字段复用同一个精确 optional-string 规范化 helper；路径值仍只去除首尾空白。同时删除 article-source rendering 中返回值相同的无效分支。

## 6.1.2 - 2026-09-03

### 修复——资产完整性与 provider 分页

- 普通 provider 抓取不再默认限制最多 128 个资产；单文件、累计字节、像素和 worker 上限继续生效，arXiv source archive 仍保留独立的 128 个 regular member 遍历门禁。显式有限文件预算继续执行；致命预算终止现在会为每个已准入但未完成的资产返回带 timing 的失败；普通流式图片只有在载荷实际为 EPS 或 TIFF 时才预留转换输出名额。
- IEEE references 现在可以继续抓取超过 20 页，并在达到已声明数量、遇到空页、短页、重复页或总 wall-clock deadline 时停止；landing page 声明存在 references 但未给出数量时也会抓取。
- Taylor & Francis 动态 CSV 表格和同页内嵌表格现在按每批 24 张持续 hydration，直到处理完全部已发现表格或页面 deadline 到期。deadline 截断会报告未完成表格数，离线 replay 也会恢复全部符合边界的同页表格 payload。
- 异步 MCP 抓取在成功、provider 失败和协作取消路径中，都会由 owner worker 线程关闭各自的 Camoufox manager。
- 文章渲染现在会把带 HTML 强调标记的 metadata 标题与 Markdown 强调形式的开头标题识别为等价，避免重复文章标题。
- 离线包验证的 DOI smoke test 现在使用受支持的 `paper-fetch fetch` 子命令。

## 6.1.1 - 2026-09-02

### 修复——ACS 资产与 AIP 浏览器稳定性

- ACS HTML 提取现在会在资产发现前从原始 Silverchair 正文恢复出版社的图片下载链接，并按资产身份去重；清理后的正文省略这些链接时仍可保留官方图片 rendition。
- AIP 浏览器尝试现在只对精确匹配的 Adzerk 与 Crossmark widget 脚本 URL 返回空 JavaScript；其它 URL 和资源类型继续正常加载，fulfill 失败时安全放行，避免第三方 TLS 间歇停滞阻塞正文就绪或产生 `insufficient_body`。

## 6.1.0 - 2026-09-02

### 修复——审计一致性

- 批量 MCP 抓取现在与单篇抓取一致地规范化可选字符串；仅含空白的共享 Markdown 文件名视为未指定，manifest 记录的也是规范化后的请求。
- 异步内联图片抓取只在复现所请求图片确有需要时把已有 article 字段保留到内部缓存；旧的不完整 sidecar 会安全 miss，公开 structured content 仍隐藏未请求的 article。
- Provider 资源 hook 对正文的更新现在会一致传播到 article 构建、workflow 落盘、acquisition 和 provider 返回正文。
- 删除未使用的 KaTeX 运行时依赖及安装检查；打包的 Node workspace 只保留 MathML→LaTeX 转换器及其传递依赖，同时维持 KaTeX 兼容的规范化目标。

### 破坏性变更——命令、MCP、批处理与 manifest 接口

- CLI 现在只支持子命令形式：请使用 `paper-fetch fetch ...`。删除根级 fetch 参数兼容层、CLI `--no-download`、持久化 `--run-manifest` / `--resume` 以及 `manifest audit|reconcile` 命令；不保留 provider artifact 与资产时改用 `--artifact-mode none`。
- CLI 与 MCP 批处理可以写入一份最终 `batch-results.jsonl`；只有全部输入取得终态后，才按输入顺序组装并原子提交。删除 append-only attempt、run summary、audit/reconcile 与 resume 语义，同时保留单批次内按 canonical DOI fan-out。目标结果文件已存在且内容不同时，仍需显式传入 `--overwrite` / `overwrite=true`。
- Schema-v2 manifest record 现在只公开当前 `record_status`、`acceptance` 与 `output_artifacts` 契约。删除旧顶层 `status`、`output_path`、`saved_markdown_path` projection 以及旧 acceptance/cache 迁移 shim；旧版、未知或不完整记录不再猜测或升级，而是 fail closed。
- 删除 `summarize_paper` 与 `verify_citation_list` MCP prompt 模板。Fetch、resolve、check、cache tools，静态 provider-catalog resource 以及 schema-v2 payload 契约均保持不变。

### 变更——浏览器与 transport 运行时

- Camoufox 现在是唯一 browser backend。删除 backend selector、通用 Chrome/CDP runtime 路径、浏览器自动安装/修复/更新，以及 CLI/MCP/环境中的 `browser_auto_prepare` 控制。Fetch、auth 与 preflight 只使用已经准备好的 runtime；需要安装时显式运行 `python -m camoufox fetch`。
- Browser preflight 不再向后续 fetch 发布短期 HTML 或 route hint。每次 fetch 都独立导航，并重新执行 identity、access boundary、正文与资产验收；storage state 仍是有意保留的可复用浏览器能力。
- 删除基于 `download_dir` 的 HTTP 文本磁盘缓存、条件式磁盘 revalidation、cache stat/timing collector 及其环境变量。HTTP GET 现在只在当前进程内有界复用，request safety、redirect 检查、retry policy 与资产限制继续执行。

### 变更——MCP cache 访问

- 删除动态 cache index/entry resource、cache resource-list notification 与 `batch_fetch` cache `resource_uri` 字段。Cache 访问现在通过显式 `download_dir` scope 内的 `list_cached` / `get_cached` 完成；静态 provider catalog resource 继续保留。
- 删除 cache `refresh` / `rescan` 模式与 loose-file discovery。Sidecar、Markdown 和资产在写入时增量注册；读取只信任当前 scoped index 以及当前 DOI、capability scope、stat 与 hash 证据，不再静默迁移旧版或损坏的 index。

### 变更——provider 与库契约

- 内置 provider 现在从一份固定且经过验证的 bundle 列表加载。删除动态注册、依赖 import order 的优先级、identity overlap priority、route-union 编译以及生成式 provider catalog/route governance 层；运行时网络策略只从精确声明的 route 编译。
- 删除仅用于兼容的 positional constructor、宽泛 keyword adapter、旧 urllib asset request 注入、通用 browser/PDF launch 参数、跨请求 singleflight 与其它私有 wrapper import。当前 typed request/options object 与单批次 DOI 去重仍是支持路径。

### 变更——维护工具与验证

- 用更小的 `docs/adding-a-provider.md` 流程取代 manifest/review/scaffold onboarding tree：定义 runtime bundle，添加 provider-local test，并加入代表性 golden replay 证据。删除 provider governance/drift/canary generator、递归 onboarding 自动化、Markdown review sidecar、live benchmark tooling 与生成式 route 文档。
- 删除仓库 coverage-focus、complexity-budget gate 与打包的 `paper_fetch_devtools` 质量层。确定性的 unit、integration、provider replay、package、platform 与 live-test 入口继续保留在各自范围内。

### 变更——发布与依赖 CI

- 删除可变的 `dependency-latest` 滚动发布、专用 token 路径和跨 revision release tooling overlay。稳定 `v*` 发布继续公开九个离线安装器与 `SHA256SUMS`，并保留冻结依赖证据、SBOM、secret scan 和 provenance attestation。
- 删除不 gate 的 provider canary 状态机；经合法授权的显式检查继续保留在 `tests/live`。
- 锁定依赖审计现在导出全部 extras，并让每个 `pip-audit` finding 直接失败，不再保留空的例外框架。
- Python 3.11 与 3.14 boundary job 现在每个 Python 版本只构建一次 wheel，并分别 smoke 隔离的 core/full 安装。
- Python distribution verification 现在检查 archive safety、必需 package/Skill payload、metadata、entry point 与完整 wheel `RECORD` 覆盖，不再维护签入仓库的精确源码 inventory。删除仓库根目录的旧 Windows PowerShell bundle installer；受支持的 Windows release artifact 仍是原生 setup executable。
- 离线构建器/安装器通过 `scripts/skill_integrity.py` 校验随包和已安装 Skill；`doctor` 只报告 runtime/provider 健康状态，移除 `--install-root` 与 installation-provenance 状态。

## 6.0.4 - 2026-08-29

### 修复——发布元数据

- 将生成的 provider catalog 工具版本与 6.0.4 项目元数据同步，保留 6.0.3 的 XML 空白处理行为。

## 6.0.3 - 2026-08-29

### 修复——XML 行内空白渲染

- Elsevier/JATS 共用的行内转换器现在会在组装 Markdown 前折叠出版社 XML 中仅用于源码排版的空白。运算符和强调标记附近的源码折行不再造成错误强调或意外块级解析，同时显式换行元素与既有的分离斜体下标修复保持原有行为。
- 含嵌入块的 JATS 段落同步应用相同空白规则。

## 6.0.2 - 2026-08-29

### 修复——Frontiers 原图与滚动发布

- Frontiers 正文图和公式图片现在会从 canonical landing page 发现并优先使用出版社提供的精确 `xml-images` 原图 URL。按 graphic stem 匹配可保持已下载全尺寸资产与渲染后的 Markdown 一致，并避免根据 DOI 后缀推导出错误的文章目录 URL。
- 滚动依赖发布的 `publish` job 现在会先 checkout 触发 workflow 的 commit，再调用仓库内的发布脚本。该 checkout 使用固定 action、浅克隆且不持久化凭证，避免 `prepare_release_assets.py` 因 `Errno 2` 失败；结构化 workflow 契约会持续保护执行顺序和信任边界。

## 6.0.1 - 2026-08-28

### 修复——发布流程

- 稳定版发布现在直接使用已验证的远端 tag，不再把对应 commit 重复作为 `target_commitish` 传入；即使不可变 tag 构建期间默认分支继续前进，也不会触发 GitHub 的 workflow 权限拒绝。

## 6.0.0 - 2026-08-28

### 变更——显式 capability 与更小的公开面

- Provider route 现在是 capability 唯一事实源。删除 provider 顶层 browser flag、自动 route 合成、源码树发现和动态 registry monkeypatch；内置 provider 由一份显式且保持 lazy import 的模块清单加载。
- MCP 工具继续返回既有 `CallToolResult.structured_content` 成功/错误 payload，但 `tools/list` 不再发布 `outputSchema`。Browser capability 与 preflight 状态直接从运行时 owner 派生，未知 preflight 状态 fail closed。

### 变更——仓库工具与发布

- 删除递归 onboarding agent 编排、私有 DAG/state/retry 机制、evidence sidecar、geography 专用 live/report 工具，以及生产 wheel 中的 Markdown review/quality 诊断。仓库继续保留确定性的 review bootstrap/finalize 和 golden fixture manifest 流程。
- Stable Release 精确公开九个安装包与 `SHA256SUMS`；Rolling prerelease 额外公开 `dependency-manifest.json`。Wheel、sdist、inventory、SBOM 与逐目标 evidence 仍作为构建期验证输入。
- 用从项目元数据、workflow、installer manifest 和 release asset owner 派生事实的精简合同，替换历史 macOS ledger。

不兼容 import 与协议变化见 [docs/migration-v6.md](https://github.com/Dictation354/paper-fetch-skill/blob/v6.0.0/docs/migration-v6.md)。

## 5.6.1 - 2026-08-27

### 修复——Windows 发布 lifecycle

- 修复 Inno Setup 两阶段卸载导致的原生 Windows release 失败：首阶段进程返回时，TEMP 中的第二阶段仍可能占用 `unins000.exe`，覆盖升级于是生成 `unins001.exe`，最终残留检查又与延迟清理发生竞态。
- 用官方 UninsIS 1.7.0 替换安装器侧自行维护的注册表与命令行解析，并固定 release archive、DLL 和许可证摘要。Windows builder 会在 Inno 编译前校验这些文件，并把 setup-time 组件写入 offline manifest、依赖证据与 CycloneDX SBOM。升级现在会 fail closed，直到旧卸载器完成并删除原 EXE，同时继续保留 `offline.env` 与其它用户内容；LGPL 许可证和 provenance notice 随安装器分发。
- 加强原生 lifecycle gate：覆盖升级后必须精确只有一个 `unins000.exe`；最终卸载后最多等待 60 秒，只有同时观察到 Inno 成功日志标记且全部 `unins*.exe/.dat/.msg` 消失，才执行精确卸载残留 allowlist 检查。

## 5.6.0 - 2026-08-27

### 技能完整性与发布构建

- 静态 Skill 以排序后的 regular-file 清单 SHA-256 标识内容；源码、staging、离线 manifest 和 host 安装统一拒绝缺失、额外、变化、symlink 和特殊条目，直接交付规范的 `agents/openai.yaml`。
- Codex/Claude/Antigravity 安装器新增只读 `--check`；`doctor` 显示预期/实际 Skill 版本，缺失或漂移的活动副本使 readiness 失败。
- wheel/sdist 由可复用 `package.yml` 构建，验证精确清单和独立安装。Stable release 只执行发布产物构建，与九目标 frozen resolver 并行，不运行或等待远端 unit/普通 CI；完整本地 unit 验证仍是发布操作前提。普通 CI 使用可复用 `verify.yml`，Dependency refresh 运行完整 unit。
- 将稳定标签解析为不可变 SHA，打包、依赖解析、离线构建、checkout、attestation 和发布统一使用该 SHA，发布前再次拒绝标签漂移。
- 解析 Linux x86_64、macOS arm64 CPython 3.11–3.14 与 Windows x86_64 CPython 3.13 frozen snapshot；按实际 staging 生成依赖清单、内容摘要和 CycloneDX 1.6 SBOM，证据生成使用锁定项目 venv。
- 固定并校验 Windows CPython 3.13.13 embeddable archive。稳定发布精确校验 wheel/sdist 及清单、九个安装器、十八个目标证据文件、合并依赖 manifest 与仅含 basename 的 `SHA256SUMS`。
- 验证最终 Windows EXE 的安装、覆盖升级、用户数据保留和卸载；只允许残留 `offline.env`、`downloads/` 与用户数据样本。Windows tooling overlay 作为整体固定到同一 revision。
- 更新兼容依赖，包括 MCP 2.1.1、imagesize 2.0.1 和 PyMuPDF4LLM 1.28.2；声明保留滚动兼容范围，lockfile 保留精确解析结果。

### 网络、缓存与输出行为

- 恢复按 hostname 复用的 urllib3 pool，保留公开 HTTP(S) URL 检查、安全重定向、敏感 header 清除和标准 cookie jar scope。catalog host 不隐含网络授权，显式调用方 allowlist 仍强制执行。
- 人类/MCP 日志及上传 artifact 统一脱敏；通知按请求归属路由，迟到 worker 不能向关闭或重叠 session 写日志。
- 私有 cache 绑定实际使用的凭据和浏览器状态，包括 provider、backend、canonical state path 与最终摘要。enrichment 前检查本地 DOI sidecar，只允许 private-to-public fallback，resource 读取时重新检查能力；复用未变化文件指纹并增量更新 index。
- artifact、sidecar、Markdown、index 与 run summary 使用路径锁、唯一 staging、fsync 和原子替换。同内容 non-overwrite 写入幂等，不同内容必须显式 overwrite；取消后阻止后续提交和进度。
- batch 保留输入顺序、索引、provider lane 与 terminal/not-scheduled 状态；canonical DOI 共享执行且 waiter 取消隔离。resume manifest 固定 fetch/output 语义，允许修改执行策略。
- 每篇共享资产预算：128 文件、单文件 32 MiB、总计 256 MiB、6400 万像素、最多四个 worker。浏览器字节、archive 遍历、转换和原子写入均有界，致命预算失败停止并清理 staging。
- 正文资产 route 使用 20 秒 direct attempt 与两个 worker 上限；每篇每 host 一次 direct probe 后可复用验证后的 browser path，保留逐资产计时、original/preview 来源与降级原因。
- Python、CLI、MCP、cache 与 manifest 新增可选 `require_local_body_assets`、`require_full_size_body_assets`，默认均为 false；full-size 隐含 local，未满足时降低 acceptance 而不丢弃已取得全文。
- Wiley 401/403 候选只有在正文稳定、DOI 精确匹配、无 challenge/no-access 且通过全文验收时才接受，并保留真实状态；PNAS readiness 对齐正文 parser，ACS 保留有界 empty-shell 诊断。
- 从 catalog 编译 route timeout、retry、pacing、acceptance 与并发策略；共享 transport scope 内 arXiv Atom/source 请求每三秒一次。强身份依据决定访问边界终止，无 DOI 时必须验证唯一 canonical landing identity。
- 补齐 MCP v2 cache asset facet 与 batch `route`/`failure_code`。新增 provider replay shard、route 证据 waiver、coverage gate，以及四条公开直连 route 的非阻断定时 canary。

## 5.5.0 - 2026-08-25

### 新增——精确抓取来源

- 保持兼容字段 `source` 的原值不变，并在 fetch envelope、article、Markdown front matter、acceptance、manifest v2、MCP fetch/cache/batch payload 与 cache-index entry 中新增 `acquisition={provider,route,representation,transport,fallback_used}`。精确 route 与 transport 由 provider route catalog 提供；事实缺失时保留 `null` 并把 provenance 判为 partial，不再从 `source` 猜测。
- FetchEnvelope sidecar 版本提升到 5，缺少 acquisition 的 v4 sidecar 会明确判为旧版并重新抓取；既有 Markdown 仍可读取且 `acquisition=null`。Provider waterfall 会标记最终胜出的 catalog route，同时不改变既有公开 `source` 或兼容 source-trail marker。
- Complete provenance 现在必须同时匹配 catalog route、source owner 与结构化 fallback trace，manifest 审计也会检测 Markdown acquisition 漂移。生成的 route 文档公开 `api|browser|http`，成功 trace 保留精确胜出路线，并由 core CI 覆盖这一增量协议；manifest 与 MCP wire schema 继续保持 v2。

### 修复——公式资产、公式回退与 Markdown 链接

- 修复 Wiley/Atypon display equation 的空 MathML 只暴露公式编号时的错误渲染：仍优先使用结构化 TeX，否则先使用出版社公式图片，再考虑可见文本；只有编号的公式明确保留 unavailable 状态，不再生成伪公式，完整 display-math 块也不会被 Markdown 后处理误删。
- 允许 figure caption 内显式命中 `math-N`、`_IEqN` 或 `_EquN` 的公式 URL 进入公式资产发现，同时保留正文主图，并继续把普通 equation 相关图片归为 figure。出版社只提供的公式位图继续如实记录为 `download_tier="preview"`，但作为 accepted preview 验收；公式固有的小尺寸或重复内容不再触发 placeholder 或 fidelity-degradation 误报，真实 payload 与路径故障仍保留诊断。
- 在资产验收前合并 Springer/Nature `media.springernature.com/lwNN/...` 尺寸别名与对应的 `/full/...` 下载记录。已成功归档的公式或正文图现在只计为一个本地逻辑资产，不再残留重复的 remote-only 记录并以 `missing_path`、`asset_below_request` 错误降级 Manifest 审计。
- 阻止根相对 publisher 资产被改写成不存在的 `../../cms/...` 路径。只有真实存在的本地文件才生成相对链接，已下载资产仍然优先；未匹配的 `/cms/...` 使用有效 publisher landing page 补成完整远程 URL，没有有效基址时保持原样。preview fallback 警告也改为 asset-neutral 文案。

## 5.4.1 - 2026-08-19

### 修复——Camoufox 兼容离线快照

- 将支持的 Camoufox 范围提升到 `>=0.5.5,<0.6`，并把开发与 CI 锁文件更新到 0.5.5。
- 移除 POSIX 离线构建器针对 Camoufox 的 `uv.lock` 精确版本覆盖。离线构建现在从已解析 wheelhouse 获取实际版本，同时继续要求唯一 Camoufox wheel，并核验 wheel METADATA、installed distribution 与 manifest 记录一致，避免包含较新兼容 Camoufox wheel 的冻结滚动快照被稳定源码中的旧锁错误拒绝。

## 5.4.0 - 2026-08-18

### 新增——Camoufox 运行时首次按需准备

- 为 CLI 浏览器路径新增托管 Camoufox 运行时的首次按需准备。`paper-fetch fetch`、`paper-fetch auth` 和 `paper-fetch browser-preflight` 只有在实际请求浏览器工作时才会准备缺失运行时，并复用 Camoufox 官方 CLI 完成安装、修复与更新检查。有效运行时最多每 24 小时检查一次更新；更新失败时继续使用原有有效运行时。
- 新增结构化准备进度、900 秒子进程超时、协作式取消、失败冷却和跨进程文件锁，使并发命令共享同一次安装尝试。任何修复前都会验证托管路径没有逃逸 Camoufox 根目录，也没有经过符号链接或 junction。

### 变更——显式浏览器联网策略

- 新增 `--browser-auto-prepare` / `--no-browser-auto-prepare`、`PAPER_FETCH_BROWSER_AUTO_PREPARE` 与 MCP 请求级 `browser_auto_prepare` 控制。CLI 浏览器命令默认开启；MCP 工具和直接库调用默认关闭，避免服务或嵌入模式仅因被调用就获取浏览器 binary。
- 显式自定义浏览器 binary 始终不受托管运行时变更影响；静态诊断、`provider_status`、离线安装器及离线包验证继续保持不下载浏览器。Linux、Windows 与原生 macOS CI 合约、回归覆盖、运维文档及随包 skill 指引已同步这一边界。

## 5.3.2 - 2026-08-17

### 变更——公式与发布完整性

- 将开发环境与随包公式资源的 KaTeX manifest 和 lockfile 从 0.18.1 同步更新到 0.18.4，纳入设置对象原型污染防护和解析修复。机器合约与 unit test 现在会拒绝两份依赖声明或锁文件之间的漂移。
- 固定的 `actions/attest-build-provenance` 从 v4.1.1 升到 v4.2.2，保留 subject-path 接口。

## 5.3.1 - 2026-08-10

### 修复——Wiley 浏览器访问判断

- 修复 Wiley 全文页和 Open Access 页面仅因当前页头把 `Institutional login` 提前到前 1,000 个可见字符内，就被误判为 `publisher_paywall` 的问题。现有 provider 正文 readiness 确认实质文章内容后，导航中的普通付费墙和 not-found 文本会交给正文感知的 availability assessor；challenge 页面、HTTP 401/402/403、HTTP 404、显式拒绝访问和摘要重定向仍会 fail closed。
- 对没有实质正文 readiness 的页面继续保留 `Institutional login` 通用 access-gate 信号，并新增端到端 Wiley browser-preflight、共享信号、Linux CI、原生 `macos-15` 与 macOS adaptation contract 回归。

## 5.3.0 - 2026-08-10

### 新增——浏览器复用与可观测性

- 为 PNAS、AMS、MDPI、Royal Society Publishing、Annual Reviews、ACS、IOP 和 Taylor & Francis 新增有界、一次性的进程内已验收 preflight HTML 复用。缓存同时绑定 provider、规范 DOI、候选 URL 与 browser runtime 指纹；正式 fetch 仍会重新执行 metadata、Markdown/资产抽取和 acceptance，challenge、空壳、PDF fallback、失败页面及未提交 storage-state 均不会复用。PNAS 与 AMS 还会短期保留当前 DOI 最近验收通过的 provider route 提示。
- 新增浏览器导航次数、被阻断资源类型与请求数、readiness 预算/结果、preflight 复用和候选重排 diagnostics。Catalog live 测试同步保留阶段耗时证据，并为 PNAS preflight 加正式 fetch 设置观察性的总耗时目标，不把性能波动误当成访问边界失败。

### 变更——浏览器与资产性能

- 将浏览器加载策略改为 provider 级配置：上述八个 opt-in provider 只阻断 image、font 与 media 请求，继续放行 document、stylesheet、JavaScript 和 API 流量。PNAS 改为按 canonical 候选顺序执行一次完整导航，并使用 8 秒正文 readiness 预算；MDPI 会在 PDF fallback 前继续尝试不完整的中间 HTML 候选，Royal Society Publishing 则直接识别当前 Silverchair 正文容器，不再固定等待。
- ACS、Annual Reviews 与 Royal Society Publishing 优先使用 download/media link、`srcset` 和原图属性暴露的高分辨率图片 URL。仍缺少原图时，在 runtime 所有的单个 Camoufox figure page 上串行发现，单页等待 2 秒并按 URL memoize；随后 direct asset download 继续使用常规并发。
- Taylor & Francis 同源 CSV 表格改为 4 个有界 worker 批量 hydration，共享总 deadline、保持输入顺序，并为每张失败表保留 embedded-data fallback，不再逐表串行请求。
- 在常规 Linux 与原生 `macos-15` CI 中增加同一组非 Science 浏览器性能和资产回归 gate，并同步 macOS 适配合约、审计与维护文档。

### 修复——运行时隔离与补充资产

- 将 AIP Camoufox cookie 与 storage-state 限定在所属 `RuntimeContext`：cold HTML retry 仍可在单次 fetch 内复用 transient seed，但不再跨 runtime 指纹边界发布 preflight HTML、cookie 或 storage-state。
- IEEE multimedia discovery 与 IOP supplementary index 解析现在按 request context 使用规范化、脱敏 URL memoize。签名参数轮换不再触发重复发现/下载，也不会进入 cache key；IOP 还会确定性复用成功的索引解析结果和稳定的抽取失败。

## 5.2.1 - 2026-08-08

### 变更——构建与发布完整性

- 新增独立的 `uv lock --check` quality gate；项目版本、依赖声明或 lock metadata 陈旧时，会在其余静态检查前直接令 CI 失败。
- 固定的 `haskell-actions/setup` 从 v2.11.0 升到 v2.12.0，包含 GHCup 0.2.6.2，保留 GHC 9.10.3、Cabal 3.12.1.0 与 texmath 0.13.2。

## 5.2.0 - 2026-08-07

### 新增——Taylor & Francis Online

- 新增 Taylor & Francis Online（`tandf`）支持：通过 browser-rendered article HTML 获取正文，有界加载同源 CSV 和同页已加载的 table payload，并支持 browser-seeded PDF fallback、provider 管理的 abstract-only 降级、图片、MathML 公式、补充材料与参考文献。

### 修复——Taylor & Francis 浏览器初始化

- 为 `paper-fetch auth tandf` 与 `paper-fetch browser-preflight --provider tandf` 增加已验证的开放文章目标；未传 `--url` 时，默认调用不再于目标解析阶段失败。
- 将文章范围内的 Taylor & Francis CMS 正文图 rendition 标记为可接受 preview；对超出共享宽高阈值、但内容有效的宽图不再误报资产保真度降级。

## 5.1.1 - 2026-08-06

### 修复——Elsevier XML 保真度

- 修复仅通过 `link` locator 暴露的 Elsevier 公式：在公式原位置解析并输出最高保真
  官方 object 图片；已下载的本地资源优先，无资产模式保留官方远程 URL，图片
  fallback 不做 OCR，并继续明确记录降级质量状态。
- Elsevier 与共享 JATS 路径现在按各自列模型独立解析每个 CALS `tgroup`。同一表题
  下的多个源分组按顺序渲染，保留分组前缀与全部行；只有真正退成可读列表的分组
  才记录降级。

## 5.1.0 - 2026-08-06

### 修复——批量请求 deadline

- 修复 CLI 与 MCP 批量任务在预先解析身份和等待 provider lane 时提前消耗单篇论文
  request deadline 的问题。每个 fetch worker 现在会获得完整的新请求预算，同时保留
  item-local 解析缓存和共享 transport，避免 browser route 仅因抓取前的批量等待而
  错误降级为 metadata-only。

## 5.0.1 - 2026-08-04

### 变更——依赖兼容

- 将锁定的 `trafilatura` 升级到 2.2.0，并同步 Royal Society Publishing
  表格 golden contract；统计表头中的字面量管道符现在保留为合法的 GFM
  `\|` 转义，避免被误解析为额外列。
- 刷新当前兼容范围内的锁定依赖：`apify-fingerprint-datapoints` 0.14.0、
  `cachetools` 7.1.7、`cffi` 2.1.1、`coverage` 7.15.3、
  `cryptography` 50.0.0、`filelock` 3.32.2、`isbnlib2` 3.11.21、
  `pip` 26.2、`ruff` 0.16.1 和 `uvicorn` 0.52.1；其中
  `cryptography` 更新修复 `CVE-2026-69247`，锁定全依赖图的漏洞审计恢复通过。

## 5.0.0 - 2026-08-03

### 新增与破坏性变更

- 基于 v4.1.0（`fc3bd96e8d781667a2e86e90dc6e8e35a8a26fa7`）重建 macOS 适配，提供机器契约与 Windows/WSL portable gate；`/mnt/*` WSL checkout 只提供静态证据。

- MCP 成功/失败与 acceptance 升至 schema v2，`FetchEnvelope.trace` 成为唯一完整 trace owner；保留 `article_type`、`preview_accepted` 与稳定资产 issue code。schema-v1 消费者必须升级，旧 v1 fetch-envelope cache 只读迁移仍保留。

- 删除曾公开但未实现的 IOP XML/TDM route，只公开可执行的 HTML、PDF、metadata 和 supplementary 能力。

### macOS 与离线打包

- 用户集成写入前检查 macOS 15.0、标准 GIL CPython ABI/架构、精确 checksum regular-file 清单及递归 quarantine。拒绝 payload symlink、未列出文件、危险 staging/purge 目标和无 ownership 升级；保留用户配置与 Zsh symlink，原子发布 artifact。

- macOS arm64 CPython 3.11–3.14 固定在 `macos-15` 构建，验证原生安装、可迁移 texmath Mach-O 闭包、ad-hoc codesign、安全解包、canonical `LC_RPATH`、递归 `xattr` 与随包 Playwright Node 执行；Windows/WSL 结果不能替代原生 Mac 证据。

- 普通原生 CI 预置官方 Camoufox `152.0.4-beta.28`，验证文件系统 alias 和 managed cache 后串行启动临时/持久 context；release discovery 使用 workflow 只读 GitHub token，避免匿名 API 限流。

- 保留 `camoufox>=0.5.4,<0.6`，具体版本由 `uv.lock` 提供并验证 wheel/已安装元数据；不可变标签重建先通过源码 Mac contract。tooling overlay 必须使用完整 commit SHA，仅复制精确打包路径且不复制 wheel source，分别记录 source/tooling revision。

- 声明核心依赖 `packaging`，在锁定环境运行 contract validator。官方 macOS app bundle 不再误走 custom-executable 处理，修复已预置 runtime 启动；显式 executable override 仍支持。

- `/var`、`/tmp` 与 `/private/...` alias 共享 cache scope，仍拒绝 scope 内 symlink 和 scope 外文件。CLI batch 结果缺标题/DOI 时使用规范 query 的 16 位 SHA-256 文件名回退，避免 `unknown_unknown_article.*` 冲突且不暴露 query URL。

### 运行时与 provider

- 删除 live publisher/MCP、provider drift 与完整 golden 的定时/手动 workflow，保留本地 opt-in 入口。publisher live 验收要求正文资产与声明的 source/trail outcome；IEEE 受保护 GIF 独立为授权套件，共享外部状态时串行运行。

- 后续导航失败、deadline 耗尽及 provider PDF waterfall 保留已确认的 challenge/paywall/access-boundary 原因。Springer/Nature `Client Challenge` shell（含 `_fs-ch-`）不再作为 provisional article，MDPI 等待稳定正文 DOM 后才接受 HTTP 200 页面。

- IEEE 等待文章号匹配的 `#article` 最多 15 秒，持续 AWS WAF HTTP 202 报告 `aws_waf_challenge`，已恢复页面不因初始状态误拒。忽略隐藏 script/template 中的 `captcha` 和访问 token，保留可见 challenge 判断及页面 REST 请求。

- AIP fast HTML 的 provider-scoped 临时 cookies 传给正常重试，未验收状态不提前持久化；`empty_article_shell` 后优先下一个 URL，保留 attempt/readiness 诊断及 PDF 剩余预算，修复 deadline 初始化与 AIP/Science/preflight readiness 分类。

- live gate 读取嵌套 `browser_runtime.available`，隔离 provider 状态并跨测试隔离复用已准备的 Camoufox 依赖。启动进度不污染 MCP stdout，页面创建前及终态失败仍保留隐私安全诊断，隐式 MathML 转换使用请求级公式配置。

- MCP 单篇成功响应补齐 `status=ok` 与七分面紧凑 acceptance。修正 body-only 资产计数，IEEE small/large 按逻辑 identity 对账，不跨线程使用 page 恢复 Silverchair 原图，区分下载、保真、占位和 remote-only 资产结果。

- 安全展开的 HTML/JATS/CALS span 视为正常表格规范化，不再误发版式 warning，非法 grid 仍降级并淘汰旧提取 cache。Springer/Nature 复用 cookie-aware HTTP，`cookies_not_supported` 仅新 session 重试一次，保留 Research Briefing 类型和合法无署名文章。

- 移除 trace 三层重复与按 warning 数量降级的启发式，保留真实 retry code 顺序；诊断源码 `.venv` 未激活和 MCP 版本不兼容。新增 browser/DOM/HTTP/retry/asset/render 分项计时与 nearest-rank 摘要：单样本 observed，多样本 p50/p95。

### 离线浏览器边界

- 该版本离线包包含 Camoufox/Playwright Python 依赖，不含浏览器 binary，普通 fetch 不自动下载；进入受限网络前联网运行 `python -m camoufox fetch` 和 `paper-fetch browser-preflight`。该版本不宣称完全断网的原生 macOS 浏览器支持。

## 4.1.0 - 2026-07-29

### 新增

- 新增逐 route 的 provider 契约与治理：runtime catalog 统一记录 route 顺序、可用状态、browser 要求、超时、并发、限流策略、验收规则和资产范围；通过自动生成的 route/catalog 快照、按 route family 统计的 golden replay、带到期日的证据 waiver，以及定时 corpus/provider drift 检查，持续校验代码、manifest、fixture 与文档一致性。
- 新增共享的类型化失败诊断、route attempt 耗时摘要、远端 JSON 根/schema 校验、fail-closed 公网 URL 校验和可配置 PDF 传输上限，使 provider、HTTP、workflow、CLI、manifest 与 MCP 各层保留同一组机器可读失败事实。

### 变更

- MCP Python SDK 硬依赖由 1.x 升级到 `mcp>=2,<3`，server 与协议模型访问迁移到 v2 `MCPServer` API，自定义 stdio pump 替换为官方 transport；继续兼容 2025 握手协议客户端，并新增 2026-07-28 现代协议与 resource subscription 支持。
- FetchEnvelope cache 改为按 DOI + request fingerprint 保存多版本，并加入单向 credential capability scope；public、token 与 browser-state 请求可以并存且不会互相覆盖或泄漏，compact cache 投影仍保留确定性的请求与验收证据。
- 将 publisher identity、route discovery、batch lane 并发、browser capability 与 source ownership 集中到 runtime provider catalog；PLOS 使用版本化 journal route，Springer 显式区分 site family，Frontiers canonical route 改为 direct-first，并用结构化 diagnostics 取代分散的隐式启发式判断。
- 加固共享 HTTP/cache runtime：cache identity 纳入 credential scope，敏感/private 响应禁止落盘，redirect diagnostics 全程脱敏，磁盘 cache 使用增量索引做 reconcile/prune；瞬态重试类别受控，host/provider cooldown 等待会先释放并发槽。
- 扩展 Frontiers、Oxford Academic、IEEE、IOP、PLOS、Springer 与 Wiley 的正文提取和资产处理，包括更严格的 JATS identity/body 校验、direct-first 资产下载、显式未归档 supplementary 记录、selected-browser 状态透传和逐 route PDF recovery。

### 修复

- 防止 browser/PDF fallback 接受 challenge 或非 PDF 响应、突破共享 deadline/传输上限、跨 origin 或 credential 边界复用状态，以及在取消或下载失败后遗留半成品。
- 修正 JATS 公式、表格、图片、参考文献与 supplementary 渲染；provider identity 不一致时 fail closed，语义损失保持可见，正文或资产证据不足时不再误升为 complete acceptance。
- 修复丢弃 HTTP 重定向或异常响应时仅关闭连接却未归还阻塞式连接池的问题，避免 Springer 并发图片发现耗尽连接槽并令 fetch 与离线发布 smoke 无限等待。

## 4.0.2 - 2026-07-28

### 修复

- 统一 HTML、JATS 与 Elsevier/CALS 表格的 provider-neutral cell/grid 规范化：扁平化多层表头，支持 CALS named spans，保留整表宽度分组，语义展开可安全处理的 rowspan/colspan，并将不规则网格保留为可读列表和准确的 fallback/布局诊断，避免误报语义丢失。
- 修正 Royal Society Publishing 的 Silverchair 图片提取：保留 `DownloadImage.aspx` 中的签名 CDN 原图，将 `/view-large/figure/` 如实建模为 HTML 原图发现页，拒绝分组 slide 跨图串接，并在降级 preview 前使用选择器驱动的 viewer 兜底。
- 受控跟随 PLOS manuscript endpoint 到临时签名 Google Cloud Storage XML 的重定向，同时脱敏全部 `X-Goog-*` 查询值，并禁止含凭证 Location 的重定向响应进入 HTTP cache。
- 恢复 AMS 共享 Camoufox HTML 与 browser-seeded PDF 工作流，将 AWS WAF HTTP 202 验证页识别为 challenge；无保存状态仍可直接尝试抓取，同时恢复可选的 `paper-fetch auth ams` 与 `PAPER_FETCH_AMS_STORAGE_STATE_JSON` 状态复用。
- 将 ACS 提取迁移到当前 Silverchair 页面结构：保留完整 `.article-body`、表格、图片、MathML 公式、结构化 references 和稳定 article-supplement 链接，同时隔离嵌入 Figshare viewer 与 figure UI chrome；全面刷新 3 份 ACS golden fixture，让 fixture PDF 抓取复用所选浏览器 runtime，并停止在 full-size 图页上等待文章正文 readiness。
- IEEE 受保护的 full-size 图片、表格、multimedia 与 supplementary 资产改为复用同一篇已就绪论文页的 browser context/page，持续携带最新 cookie 与论文页 Referer，且不再把共享 page 导航到资产 URL；同时让 HTTP 403/HTML challenge 的重试选择与既有 browser recovery policy 保持一致。

## 4.0.1 - 2026-07-27

### 修复

- Linux、macOS、Windows 离线包恢复原生 texmath 0.13.2 作为首选公式后端；复用 POSIX 可执行文件时改为复制而非保留构建机符号链接，并继续将锁定的 `mathml-to-latex` 作为二级回退。
- 调用 Inno Setup 前规范化 Windows 相对输出目录，并允许稳定发布重跑在不移动不可变源码 tag 的前提下覆盖受信任打包工具。
- 修复 4.0 CI 拆分时中断的每日 `dependency-latest` 滚动 prerelease：为九个冻结平台/ABI 快照解析 `full` extra，复用共享离线 workflow 构建并校验 wheelhouse，恢复精确资产覆盖和发布后完整性验证。
- 稳定版从 `CHANGELOG_CN.md` 提取对应版本章节，滚动 prerelease 使用中文状态模板；两条发布路径今后都只附带中文 Release Notes，不再生成英文说明。

## 4.0.0 - 2026-07-26

### 破坏性变更

- 移除已弃用的 CloakBrowser 后端和全部 `CLOAKBROWSER_*` 兼容配置；Camoufox 成为唯一受支持的浏览器后端。
- 默认安装改为轻量 core；浏览器正文提取和 PDF 转换分别需要 `browser`、`pdf` 或 `full` extra。

### 变更

- 新增全局与高风险模块的分支覆盖率报告、完整生产包类型检查、unit 运行状态隔离、有界 cookie-aware 下载和安全 XML 解析。
- 以 `pyproject.toml` 为项目版本事实源，采用 SPDX 许可证元数据，并补全发布与供应链元数据。

### 修复

- 在保留 `pymupdf4llm` 1.28.0 的前提下稳定共享 PDF Markdown 结构，用无 provider/DOI 特例的规则修复确定性标题漂移。
- 对 Royal Society Silverchair 的 `view-large` 与 CDN URL 变体做逻辑图片去重，同时保留首选大图 URL、预览 URL、图号和 caption。

## 3.2.1 - 2026-07-25

### 变更

- 将 GitHub Actions 中全部 Python 环境初始化步骤从 `actions/setup-python@v6` 升级到 `actions/setup-python@v7`。
- 将已弃用 CloakBrowser 的兼容范围从 `>=0.4,<0.5` 扩展到 `>=0.4,<0.6`，覆盖 0.5.x Python wrapper，同时保持 Camoufox 为唯一默认浏览器后端。
- 将 KaTeX 从 `0.17.0` 升级到 `0.18.1`，并同步根目录与内置公式工具的 manifest 和 lockfile。

## 3.2.0 - 2026-07-22

### 新增

- 新增浏览器中立的 runtime context/session 契约，统一承载原生 Firefox/Juggler Camoufox 与已弃用 CloakBrowser，并提供 provider 独立状态和正式后端文档。
- IEEE landing、REST HTML、PDF、figure/table/formula、multimedia discovery 与 supplementary file 新增 direct-first selected-browser recovery；仅认证失败、HTML challenge 和网络失败进入浏览器恢复。
- 新增每日 `dependency-latest` 滚动 prerelease：从最新稳定 `v*` Release 解析完整的 Python 直接/传递运行时依赖矩阵，仅在源码或 wheel 集合变化时重建全部 9 个离线安装包，并提供显式 `force_refresh` 恢复入口。
- 新增依赖快照工具与契约测试，覆盖逐目标 wheel 清单、确定性的跨平台 manifest、依赖集合比较，以及构建前的 wheel 文件名/SHA256 校验。

### 变更

- Camoufox 改为唯一默认浏览器后端；CloakBrowser 在整个 3.x 中仅可显式选择，首次选择发出一次 `FutureWarning`，最早于 4.0.0 移除；旧 `CLOAKBROWSER_*` 变量不再隐式选择后端。
- 后端选择保持严格，不做自动跨后端 fallback；所有 runtime config 必须携带 backend，Camoufox/CloakBrowser 状态目录继续隔离。
- 为 `camoufox>=0.5.4,<0.6` 的已支持组合把 Playwright 约束为 `<1.61`；同一运行时/owning thread 复用 Camoufox 进程，完整 HTML 使用 `commit` 加 provider DOM readiness，且不全局屏蔽图片、字体或样式。
- 滚动更新复用现有 Linux、macOS 和 Windows 离线构建 job 并消费冻结 wheelhouse；发布阶段移动固定 prerelease tag、精确覆盖并核验安装包/manifest/checksum assets，上一次资产缺失或校验失败时触发重建，同时不改变稳定版 latest Release。

### 修复

- 修复 IEEE large/preview 内联资源重复渲染，并区分“部分资源失败”和“全部资源未能下载”的警告语义。
- 修复干净 `setup-python` 环境缺少仅解析阶段使用的 `packaging` 时，滚动离线构建在实际打包前失败的问题；`merge`、`compare` 与构建前 `verify` 现在保持标准库自包含。
- 修复滚动 prerelease 指向较旧稳定版源码 commit 时的发布权限问题：tag 与 Release 变更改用仓库级 `ROLLING_RELEASE_TOKEN`，同时保持 job 内置 token 只读。
- 修复 Windows 离线安装脚本环境变量数组末尾逗号导致打包前 PowerShell 解析失败的问题，并为三个发布脚本增加静态回归契约。
- 修复稳定版发布 job 因依赖链中按设计跳过的依赖刷新任务而被 GitHub 隐式 `success()` 条件跳过的问题；发布条件现在始终求值，并显式要求全部直接质量门和离线构建成功。

## 3.1.3 - 2026-07-15

### 新增

- managed Chrome profile、启动、CDP、context 和 page 阶段新增稳定的浏览器生命周期失败 code；有界且脱敏的 stderr 诊断会贯通 browser preflight、provider trace、fallback payload、CLI manifest 与 agent 指引。

### 变更

- CLI 与 MCP 批量执行现在会跨条目空档保留同一个共享 browser manager，并采用带宽限期的协作式取消、仅一次的浏览器关闭升级，以及 CLI 第一次/第二次 Ctrl-C 分级处理。
- 扩展 macOS 离线浏览器 smoke 与单元契约，覆盖保守的陈旧 profile 恢复、4 worker/50 context 复用、取消收敛、诊断脱敏和 fallback provenance。

### 修复

- 修复异常退出后 managed Chrome profile 无法复用的问题：同时核验 singleton 的 owner、host、PID/profile 与 socket，仅归档已确认陈旧的链接并保留恢复记录；首次启动留下新的陈旧 singleton 时最多恢复并重试一次。
- 修复 browser/PDF 与 metadata fallback 丢失精确 HTML/browser 失败 trace 的问题；fallback 成功后 acceptance 仍保留 degraded，浏览器 runtime 失败也不再错误建议执行出版社认证，而是引导先修复本地 runtime 状态。

## 3.1.2 - 2026-07-14

### 变更

- HTML 全文验收改为同时要求可信的 article/body container scope 与实质正文证据；合成 `<article>` 规范化会保留原始 scope，并把 `EXTRACTION_REVISION` 提升到 3，使旧的误判 sidecar 重新抓取。
- 新增聚焦的离线 CI 门和真实 Annual Reviews 空壳 replay，覆盖共享 availability、provider PDF fallback 与 block corpus 回归。

### 修复

- 修复空 full-text marker 与大量 Most Read、Most Cited、Recommended、Related 模块仅凭页面文字量被升级为全文的问题。
- 修复 Annual Reviews 空落地页未触发 HTML 质量失败和既有 PDF fallback 的问题；同时锁住 Wiley `10.1002/joc.3370130706` 的摘要 datalayer 阻断行为。

## 3.1.1 - 2026-07-14

### 新增

- `asset_profile=all` 新增有界的 IOP 补充材料展开流程：先识别同 DOI 的 `/data` 索引，再复用 browser cookie/Referer 提取并下载 `SM` 编号附件。

### 修复

- 修复 IOP 补充材料发现误把 `/data` 索引 HTML、figure 下载控件、二维码、父 DOI 不匹配、被阻断索引或空 scope 当作附件的问题；无法解析的已声明索引现在会产生结构化资产失败。
- 修复 browser-backed 补充附件请求未透传显式 Referer，以及 cache key 和保留的资产诊断未脱敏 AWS `X-Amz-*`、`Signature`、`AWSAccessKeyId` 查询值的问题。

## 3.1.0 - 2026-07-13

### 新增

- CLI、MCP、cache 和持久批量任务新增统一资产验收与 manifest v2 记录，覆盖确定性输出 hash、audit/reconcile/resume、有界并发、取消和限流停止语义。
- 新增无网络 provider/runtime 诊断、browser preflight 与 provider catalog MCP resource/tool、紧凑 cache 检查，以及带明确落盘和 resume 模式的结构化 `batch_fetch` MCP tool。
- `paper-fetch doctor --json` 新增机器可读安装 provenance，汇总源码与 distribution 版本、默认 User-Agent、PATH entrypoint、离线 target/revision/build 信息、安装 runtime metadata 和三个宿主的 skill 副本。

### 变更

- 静态 skill 改为薄而自包含的 workflow 入口，拆分 workflow、presets、acceptance、CLI、environment、tool-contract 和 failure-handling reference；source、staging 与安装副本均使用成熟 Markdown parser 验证链接。
- 离线 manifest schema 升级到 3；Linux、macOS、Windows bundle 都记录完整 skill 文件清单及逐文件 SHA256，安装器会在宿主安装前后拒绝缺失、多余、符号链接或 hash 漂移的 skill 内容。

- CI 新增跨 CLI/MCP/cache/manifest 的轻量契约门；package smoke 改在 checkout 外构建并验证版本、全部 console scripts、MCP EOF 与静态安装 provenance，同时保持 live/offline 重任务仅显式触发。

### 修复

- 修复源码、当前 distribution metadata 和 PATH CLI 处于不同版本时缺少具体路径证据的问题；源码开发态没有 offline manifest 时现在报告不适用，不再误判为安装失败。

## 3.0.1 - 2026-07-04

### 变更

- `paper-fetch browser-preflight` / `paper-fetch auth` 的 Wiley 和 Science 内置样例改为结构更轻、已有 fixture 覆盖的 full-text 页面，减少默认 browser preflight 的慢解析耗时。
- `paper-fetch browser-preflight` / `paper-fetch auth royalsocietypublishing` 新增 Royal Society Publishing 内置样例，默认预检现在会覆盖该 browser-backed provider。
- 默认 GitHub Actions CI 移除完整 unit/devtools/coverage job；本地 `scripts/dev-preflight.sh` 仍保留完整 unit、devtools 和可选 coverage 检查。

## 3.0.0 - 2026-07-03

### 变更

- browser-backed provider 现在通过公共 `browser_runtime` backend facade 访问 CloakBrowser；auth、preflight、HTML fetch 和 seeded PDF fallback 共享 storage/profile 路径解析、storage-state 写锁和原子写入。
- external CDP 现在会报告是否借用已有 context、忽略了哪些 context option，以及 storage-state cookie 注入数量；新增 `PAPER_FETCH_CDP_EXTERNAL_NEW_CONTEXT=1` 可在外部浏览器中创建新 context。
- browser-backed 资产下载在安全的 caller-thread attempt 内会复用线程本地 page/context；遇到 Playwright 线程所有权异常会自动降级回 per-call close。
- browser 图片抓取现在对单图 seed warm、page fetch、request-context fetch、直接导航和图片等待共用一个 wall-clock 总预算；PDF fallback 的 browser seed 改为轻量 warm，已拿到 cookie seed 时不再重复导航 seed URL。
- 本地转换链路现在会缓存 Ghostscript/libvips 候选路径与 `--version` 探测；公式转换继续复用既有结果缓存/worker，并新增 subprocess 调用次数测试；无图片导出的 PDF Markdown 渲染会按 PDF hash 复用，并带字节/页数 guard 与渲染诊断。
- browser HTML、seeded PDF fallback、browser asset retry 和 browser preflight 循环新增协作式取消检查。
- `paper-fetch browser-preflight` 现在会对内置样例复用各 browser-backed provider 的正常 HTML candidates 和 HTML bootstrap 重试语义，但仍不触发 PDF fallback。
- 移除 PNAS fast browser HTML preflight 特例；PNAS 现在先走标准 browser workflow HTML bootstrap，再按需进入 seeded PDF fallback。
- AMS 改为无需浏览器的 direct HTTP HTML provider，并新增 direct HTTP PDF fallback；成功时发布 `ams_html` 或 `ams_pdf`，仍不参与 browser auth / preflight / status，也不尝试 seeded-browser PDF fallback。
- CI 离线包 job 现在只在 `v*` tag push 或手动 dispatch 时运行，普通 push/PR 只保留常规质量门。
- 质量门禁现在把 mypy 覆盖扩展到 runtime/config/quality/PDF fallback/browser-runtime/formula core 路径，并在 mypy 配置层启用 `no_site_packages`；CI 与本地 coverage preflight 都强制 unit coverage baseline 40，同时移除 `tests/**` 全局 `B023` ruff ignore。
- 离线安装器现在从 `installer/manifest.json` 派生 MCP、`offline.env`、shell 和 activate runtime env key，一致传播包内 Node / Python encoding 配置；验证脚本覆盖 Antigravity MCP，并且 `activate-offline.sh` 只按 dotenv 解析 env 文件，不再执行其中的 shell 代码。
- `RuntimeContext.parse_cache` 访问器现在使用锁和同 key in-flight 协调，并发 parser memoization 对每个 key 只执行一次 supplier。
- MCP tool 输出现在统一带顶层 `schema_version=1`，provider/HTTP 错误细节会进入机器可读字段；批量任务遇到 rate-limit category、HTTP 429 或 retry-after hint 会停止继续提交，并保留 `abort_reason.retry_after_seconds`。
- MCP cache-index 读取现在校验 `INDEX_VERSION`，旧版/坏 manifest 只有显式 rescan 才会重建；`list_cached` 新增 `cache_mode="index"|"refresh"|"rescan"`，structured resolve 会把 `title`/`authors`/`year` 作为独立 resolver 信号，并把 provider/Crossref primary-secondary metadata merge 语义收敛到一个 rule-backed helper。
- provider waterfall 现在会对访问失败、限流、无结果和通用 provider 失败一致继续后续 fallback route；最终失败会去重聚合 warnings/source trail，并保留 retry-after 细节。
- provider registry 冷启动路径现在不会在根 `paper_fetch` import 时加载 provider entry module、`trafilatura` 或 `idutils`；provider discovery 改为显式内置入口清单加缓存 AST 检测动态入口，browser workflow 的字符串路线标签改放在 `route_order`，不再塞进 `waterfall_steps`。
- 共享 Markdown 表格渲染现在统一复用 canonical pipe-table formatter；IR 与 HTML 路径都会消费显式 headers、转义 pipe/单元格换行、补齐 ragged rows，并渲染 fallback message。
- HTML 派生的公式与 citation 渲染现在会为 inline TeX 保留数学分隔符，formula image URL 启发式会先让位于显式 figure 上下文，并让 section renderer 与 Atypon renderer 共用同一个数字 citation payload helper。

## 2.8.0 - 2026-07-02

### 新增

- 新增基于 provider path template 的 URL DOI 提取：支持 query parameter 中的 DOI、已知 route/扩展名后缀剥离，以及 AMS 旧式 SICI `view` / `downloadpdf` slug；许多带 DOI 的出版社 URL 现在可直接解析，不必先抓 landing page。

### 变更

- publisher-facing landing/PDF 请求和 browser workflow 改为通过 `build_publisher_user_agent` 使用浏览器形态 UA；`PAPER_FETCH_USER_AGENT` 继续只作为工具/API UA，不再默认传给 browser context。
- Royal Society Publishing 从 direct HTTP DOI/PDF 抓取改为共享 CDP browser HTML 加 seeded-browser PDF workflow，同时保持 `royalsocietypublishing_html` / `royalsocietypublishing_pdf` source 和不走 XML route 的契约。
- 标题查询解析现在会在 Crossref metadata 明确存在正式期刊版本时，优先选择与 preprint 分数接近的正式出版候选。

- 本地和 CI 质量门禁现在会执行 `ruff format --check`、保留 ruff lint、优先使用 repo-local `.venv/bin/python` 或显式 `PYTHON_BIN`、提前提示缺失的开发依赖，并在本地 preflight 中用 `mypy --no-site-packages` 检查项目文件。

### 修复

- 修复扩展后的 mypy 契约检查：BeautifulSoup 属性值在传入 helper 前会先规整为文本，可选 HTML 依赖 fallback 在类型检查下保持可用，并让 MCP request/resource/result 类型与当前 SDK 签名对齐。
- 修复 browser-backed 批量并发：managed CDP browser manager 现在会按 provider/browser 配置在同一进程内共享，避免同一 provider profile 的 CLI/MCP 并发抓取互相争抢 `.paper-fetch-profile.lock`；隔离 context 会使用调用线程自己的 CDP 连接，避免跨线程复用 Playwright sync 对象。
- 修复 SICI DOI normalize 与 URL DOI 后缀处理：`<...>` / `;` 等 DOI 后缀会被保留；Frontiers `/full`、IOP `/pdf`、Wiley `/fullpdf`、Springer `.pdf` 等 provider route token 只有在 provider catalog template 能证明其为路由/扩展名时才会被剥离。
- 修复 official PDF fallback 的降级行为：真实 PDF 已下载但 Markdown extraction 不可用时，会保留 provider source trail 和本地 PDF artifact，并通过 warning 说明 PDF-only 状态，不再替换为 Crossref/general metadata-only 结果。
- 修复 publisher landing/probe 请求误把稳定的 `paper-fetch-skill/<version>` 工具 UA 发给浏览器形态出版社路线的问题。
- 修复 `PdfFallbackStrategy`、browser runtime ownership、provider URL/route 行为和 asset-download contract marker 扫描相关的文档/契约漂移，并同步仓库级 ruff format 后的测试窗口。
- 新增 `scripts/dev-preflight.sh --coverage` 和 CI `term-missing` / `coverage.xml` 报告，不设覆盖率阈值。

## 2.7.1 - 2026-07-01

### 新增

- 新增 `paper-fetch browser-preflight`：串行打开 browser-backed provider 的内置样例页，成功时保存 provider 归属的 storage-state JSON，失败时报告需要运行 `paper-fetch auth` 的出版社。

### 变更

- PDF/ePDF fallback 图片导出现在会在有 DOI 时使用与 HTML/XML 资产下载一致的 DOI 归属 `<doi>_assets/` 目录；无 DOI 的内部调用仍保留旧的 `body_assets/` 回退。

### 修复

- AMS 公式图片提取现在会优先读取 lazy `data-image-src` 中的真实 GIF URL，再避开 `Blank.svg` 占位图；纯图片公式会使用出版社真实公式资产渲染和下载。
- AMS direct HTTP HTML preflight 现在会在解析前跟随 DOI 3xx 跳转到出版社全文页，同时仍拒绝 challenge 页面；公开 AMS 文章可保留在无需浏览器的 `ams_html` 路径，不再误落到 browser/PDF fallback。
- PDF fallback 源文件落盘命名现在优先使用 provider payload 中合并后的 metadata；arXiv 这类抓取后才补齐标题、作者和年份的路径不再退回 `unknown_unknown_<doi>.pdf`。

## 2.7.0 - 2026-07-01

### 新增

- 新增 AMS direct HTTP HTML preflight：在 CDP browser fallback 之前先用等价浏览器请求头请求公开 AMS 正文页，公开页面可减少浏览器启动，同时保留原有 browser/PDF 恢复路线。
- 新增 AMS `Download Figure` EPS/TIFF 源图处理：正文 figure 资产会优先使用 publisher 源文件；Ghostscript/libvips 可用时转为 PNG，同时保留原始源文件和转换元数据；转换工具不可用或转换失败时继续回退网页 JPG/PNG 候选。
- 新增可选图片转换工具链：`paper-fetch-install-image-tools`、`install-image-tools.sh`、`PAPER_FETCH_IMAGE_TOOLS_DIR`、`PAPER_FETCH_GHOSTSCRIPT_BIN`、`PAPER_FETCH_VIPS_BIN`、`PAPER_FETCH_EPS_DPI` 和 `PAPER_FETCH_IMAGE_TOOL_TIMEOUT_SECONDS`，并同步离线安装器环境变量。

### 变更

- Linux、macOS、Windows 离线包构建现在只配置 image-tools 路径，不再把构建机 `PATH` 上的 `gs`/`vips` 符号链接打进包内；Ghostscript/libvips 仍是可选运行时工具。
- arXiv Atom API metadata enrichment 改为使用 60 秒专用超时，并对 timeout/5xx 做 2 次 transient retry；provider status 也会暴露这些诊断设置。

### 修复

- 修复 direct HTTP browser-workflow 资产下载：AMS 未启动 browser runtime 时，资产失败不会再尝试刷新 browser seed；supplementary 下载也会继承和正文 figure 一致的 seeded Referer 行为。

## 2.6.2 - 2026-06-27

### 变更

- 刷新人读与 agent 文档，使 provider routing、browser runtime、artifact、cache、probe、onboarding 和 extraction-rule 契约都描述当前行为，不再保留过时迁移表述，并将 browser runtime 参考文档重命名为 `docs/browser-runtime.md`。
- 更新 CLI 与 MCP 中 provider authentication、browser storage/profile override 的帮助文案，改为说明当前按 provider 归属的 storage-state 行为。

### 修复

- 更新 extraction-rule 校验逻辑，使刷新后的 extraction rules 从旧“兼容说明”表述切换到当前“兼容锚点”表述后，兼容锚点重定向仍会被接受。

### 移除

- 移除过时的 `problems.md` 实现任务草稿和已废弃的 `docs/legacy-browser-runtime.md` 参考文档。

## 2.6.1 - 2026-06-27

### 修复

- 修复 MathJax `\unicode{...}` 命令的 LaTeX normalize，例如把 `\unicode{x2A7D}` 改写为 `\leqslant`，避免 `10.1088/1748-9326/ad560b` 等 IOP Markdown 输出在 KaTeX 中报 undefined control sequence。
- 修复 `MarkdownFormula` 渲染路径：现在会复用公共 LaTeX normalize，而不是只做通用文本 normalize。
- 修复 browser workflow 图片下载：优先使用显式 `download_url` 候选，并拒绝 `Blank.svg`、`Blank.png`、`Blank.gif` 等 lazy placeholder，避免 Atypon/AMS 页面把占位图保存成正文 figure 资产。
- 修复 seeded browser PDF fallback 在 async 线程切换后的浏览器上下文处理：现在使用线程本地 browser context manager，同时保留已配置的 profile 和 user-data 目录，避免跨线程复用 runtime browser manager。

## 2.6.0 - 2026-06-26

### 新增

- 新增 `paper-fetch --version`，并补充 CLI help 中 reference、asset 和 token 渲染选项说明。

### 变更

- PDF fallback 现在会在启用 artifact 保存且 `asset_profile=body|all` 时导出 PDF 正文图片到 `body_assets/`，并在 direct HTTP 与 seeded-browser PDF 路由中把这些图片同步暴露到 article assets/artifacts。
- PDF fallback 来源文件现在使用根据 source 派生的稳定文件名，不再统一写成 `downloaded.pdf`，减少同一 artifact 目录内多个 PDF fallback 文件互相覆盖的风险。

### 修复

- 修复 IOP figure 资产抽取：标准 `_lr` / `_online` CDN 图片链接现在会先升级为 `_hr` 高分辨率候选，再进入预览图回退；因此 `10.1088/1748-9326/ad560b` 等 IOP HTML 抓取在高分辨率图可用时会保存 full-size 正文图片。
- 新增 Frontiers (`frontiers`) XML-first provider，支持 `10.3389/`、`frontiersin.org`、canonical article discovery、共享 JATS 渲染、figure URL 改写及 direct HTTP PDF fallback，来源为 `frontiers_xml` / `frontiers_pdf`。

## 2.5.2 - 2026-06-24

### 修复

- 修复共享 HTML cleanup 误用 `data-title`、`alt`、`title`、`aria-*` 等语义属性触发页面 chrome 噪声过滤的问题。正文图表标题中包含 “related” 等词时不再被误删，例如 Springer/Nature HTML 抽取中 Nature 文章 Fig. 2 缺失的问题。

## 2.5.1 - 2026-06-23

### 修复

- 修复 browser PDF fallback 在 async 线程切换后没有保留调用方 runtime browser 配置的问题；现在会继续复用 provider profile 和 user-data 目录等配置，而不是强制创建新的非 runtime browser context。

## 2.5.0 - 2026-06-23

本版本重构 CloakBrowser 浏览器链路，统一切换到 CDP-managed Chrome 复用模型，并通过 provider-scoped 浏览器状态、共享 runtime context 管理和更安全的外部浏览器接入增强反爬/站点验证场景下的稳定性。

### 新增

- 新增可选 `CLOAKBROWSER_CDP_ENDPOINT`，browser workflow 可通过 CDP 连接已经运行的 Chrome/CloakBrowser。
- 未配置 endpoint 时，新增通过 CloakBrowser 启动 managed Chrome，并默认在 `publisher-browser-profiles/<provider>` 下按出版社复用 profile/storage-state。
- 新增按 provider 归属的 browser authentication：`paper-fetch auth <provider>` 支持 browser-backed provider、内置样例 URL、`--url` 覆盖、headed 手动验证，以及无需写 `.env` 的本地 storage-state 保存。
- 新增 `CLOAKBROWSER_PROFILE_DIR`，并识别旧 Wiley storage/profile 环境变量；已有配置可被说明和兼容，managed CDP 路径默认使用 provider-scoped state。

### 变更

- 浏览器后端从直接持有 `cloakbrowser.launch()` 改为 CDP-backed `BrowserContextManager`；HTML 抓取、browser-backed 资产下载、fast HTML preflight 和 seeded PDF/ePDF fallback 会尽量复用 runtime keyed browser manager。
- managed browser 启动改为通过 `cloakbrowser.ensure_binary()` 和本地 Chrome CDP endpoint；`CLOAKBROWSER_HEADLESS`、`CLOAKBROWSER_BINARY_PATH`、`CLOAKBROWSER_PROFILE_DIR`、`CLOAKBROWSER_USER_DATA_DIR` 作用于该 managed 路径。
- 外部 CDP 模式改为借用浏览器中已有 context，并尽量注入 storage-state cookies；文档明确说明 user agent、viewport 等 new-context 参数可能不会作用到 borrowed context。
- runtime-shared browser-backed 资产下载在 managed 和外部 CDP 模式下都改为串行执行，打开隔离 context/page，但不再把 Playwright sync 对象跨 worker thread 传递；普通 HTTP 资产下载仍按配置并发。
- AMS authentication 和抓取改为与其它 browser-backed provider 使用同一套 provider-scoped storage-state 模型；`PAPER_FETCH_AMS_STORAGE_STATE_JSON` 现在是 legacy override，不再是必需配置。
- `paper-fetch auth` 的旧 AMS 专用参数（`--state-json`、`--env-file`、`--no-env-write`、`--wait-seconds`）改为不再支持的兼容占位；profile/storage-state 位置现在由 browser runtime 目录配置控制。
- Browser provider status 检查和 MCP/skill 文档从 CloakBrowser launch 术语调整为 CDP browser runtime / Playwright dependency 术语，并明确外部 endpoint 与 managed browser 行为边界。
- 离线安装器、离线包构建脚本和 CI smoke 检查改为验证 Playwright、CloakBrowser `ensure_binary` 和 `BrowserContextManager`，不再探测已移除的直接 `cloakbrowser.launch()` 路径。
- 生成的离线环境文件和安装器提示改为说明 `CLOAKBROWSER_CDP_ENDPOINT`、managed Chrome 启动、默认 `CLOAKBROWSER_HEADLESS`，以及 browser-backed publisher 的 browser user-agent 默认值。
- CloakBrowser 依赖约束调整为 `cloakbrowser>=0.4,<0.5`。

### 修复

- 修复 managed headless Chrome 启动：当 CloakBrowser 没有产出 headless 参数时，paper-fetch 会补上 Chrome 原生 `--headless=new`，避免 Wiley 等普通 browser-backed CLI 抓取弹出可见浏览器窗口。
- 修复 browser-backed image/file fetcher 在 managed CDP 模式下各自启动独立 Chrome 的问题；现在复用 runtime keyed browser manager，避免同 profile 文件锁死锁，同时保持隔离 context/page。
- 修复批量和单篇 CLI 中 browser-backed figure 资产下载跨线程复用 runtime-shared Playwright/CDP 对象的问题，消除 `greenlet` / `TargetClosed` 异常，并确保 CloakBrowser-backed provider 的本地图表资产能正常落盘。
- managed browser profile 文件锁新增超时，避免另一个 managed browser 已持有同一 profile 目录时永久阻塞。
- 修复 CDP startup polling：当 `/json/version` 已响应但 `webSocketDebuggerUrl` 暂时为空时，不再无 sleep 忙等。
- 修复 fast HTML preflight、browser-backed asset fetcher 和 browser PDF fallback 的配置传递，确保 binary path、CDP endpoint、profile 目录、user-data 目录和 storage-state 能一致传给 browser context manager。
- 修复 seeded PDF fallback 的 HTTP retry cookie 处理：重放 PDF 请求前会按目标 URL 请求并过滤 cookies。
- 修复 provider status 行为：managed browser 模式下不再要求预配置外部 endpoint 或 AMS storage-state JSON 即可把 browser-backed provider 判为 ready，同时仍会拒绝无效 managed binary path 和格式错误的 CDP endpoint。
- 修复离线安装器 activation 与 MCP 环境注册，使 managed CDP browser 变量稳定导出，并避免把过时的 profile/binary 变量继续作为 MCP env key 传播。

## 2.4.1 - 2026-06-20

### 变更

- 更新 CloakBrowser 依赖下限到 `0.3.32`，增强浏览器路线对站点反爬和自动化检测变化的适配能力；推荐所有用户更新。

## 2.4.0 - 2026-06-18

### 变更

- 调整随包 skill 指令：paper-fetch 现在明确适用于 DOI、URL、arXiv ID、标题、引用条目，以及搜索工具已产生候选且需要阅读、总结、比较、翻译、批判、获取全文或核验可读性的流程；普通阅读/总结任务默认不本地保存，只有用户要求归档输出时才确认保存策略；browser runtime 指引也改为跟随 `ProviderSpec.requires_browser_runtime`，不再维护硬编码 provider 名单。
- 加固 provider 与资产抓取路径中的 HTML bytes 解码：`decode_html()` 现在会依次处理 UTF-8 BOM/UTF-8、HTTP `Content-Type` charset、HTML meta charset、`charset-normalizer` 和 UTF-8 replacement 兜底；Springer、IEEE、browser workflow、通用 provider 与 figure-page 路径也会在可用时传入响应 content type。
- 减少 Annual Reviews、Royal Society Publishing、IOP、共享作者/参考文献 helper 与 arXiv helper 中的重复 HTML 解析和 DOM clone 开销。纯 BeautifulSoup 字符串重解析 clone 已改为使用 bs4 node copy，AMS 的 raw MathML fragment 解析仍保持显式处理。
- 将 arXiv official HTML parser 选择集中到 `ARXIV_HTML_PARSER = choose_parser()`，并通过 fixture 测试确认 `lxml` parser 路径仍兼容。

### 修复

- 优化无 `article`、`main` 或 `role=main` 页面上的通用 HTML cleanup：no-root cleanup 现在跳过逐节点噪声分类，同时保留 tag、selector 与 ORCID 移除；content-root 选择也避免重复的整棵子树文本提取。
- 为 raw trafilatura fallback 增加 `1_000_000` 字符上限；cleaned HTML 失败后，超大的原始 HTML 不再传给 trafilatura，但 cleaned fallback parser 仍会继续运行。

## 2.3.0 - 2026-06-14

### 新增

- 新增 Antigravity CLI（`agy`）作为继 Codex、Claude Code 之后的第三个安装目标。新增的 `scripts/install-antigravity-skill.sh` 会拷贝静态 skill（用户级 `~/.gemini/antigravity-cli/skills/`，项目级 `./.agents/skills/`，可用 `ANTIGRAVITY_HOME` 覆盖），并在 `--register-mcp` 时把本地 stdio server（`command`/`args`/`env`）合并进对应的 `mcp_config.json`，同时保留已有的其它 server 条目。离线安装器（`install-offline.sh`、`scripts/windows-installer-helper.ps1`）也会一并安装 Antigravity 的 skill 与 `mcp_config.json`，并提供对称的卸载处理与 CI 校验。

### 变更

- 将 mypy `files` 覆盖范围从 model/workflow/mcp/http 契约面扩展至更多基础模块（`metadata`、`markdown`、`extraction/markdown_render`、`tracing`、`reason_codes`、`arxiv_id`、`normalize_journal_name`、`section_vocab`、`logging_utils`、`publisher_identity`、`provider_catalog`、`extraction/citation_anchors`），分析文件数从 45 增至 68，并附带使检查通过所需的类型修复。

- 将打包的 `mathml-to-latex` 公式后端从 1.5.0 升级到 1.8.0，并在根目录与 `src/paper_fetch/resources/formula/` 的 package 清单与 lockfile 之间同步该版本。

## 2.2.1 - 2026-06-12

### 变更

- 减少重复 disk-cache 读取、锁竞争、HTML 解析、文件系统探测与线程池创建，保留既有请求和提取行为。
- MCP 兼容范围从 `>=1.27,<1.28` 放宽到 `>=1.27,<2`。

### 修复

- 小数 `Retry-After` 先按 `float()` 解析再截为秒数，不再被当作非法日期静默丢弃。
- 高于 `CRITICAL` 的日志级别映射到 `critical`，不再回退为 `debug`。

## 2.2.0 - 2026-06-10

### 新增

- browser-workflow 图片恢复链路现在会先复用预热正文页中目标 `<img>` 的 canvas 导出；目标图存在但尚未加载时，会先在同一正文页执行带凭据的 `fetch()` 拉取原图字节，再退回图片 URL 直连请求、页面 fetch 与 navigation 候选（影响 `wiley`、`science`、`pnas`、`ams`、`annualreviews`、`acs`、`iop`、`aip`、`mdpi`）。

### 变更

- Atypon/Wiley figure caption label 现在只从显式 label、figure DOM id、图片 URL basename，或以 `Figure N` 起始的 caption 推断，并新增读取 `.figure__title` 选择器；caption 正文中间的 `Figure N` 交叉引用不再能覆盖当前图号。

### 修复

- 公式图片不再被当作 figure：节点中唯一图片是公式图时不产出 figure 资产，公式图片锚点只按 formula 资产改写，同一图片 URL 同时命中 figure 与 formula 时保留 formula 语义，公式图片也不再占用 inline figure 槽位。
- inline figure 注入现在同时按图片 alt 与图片 URL basename 提取去重键；当某 figure 已以 Markdown 图片形式出现时，正文里的 `Figure N` 交叉引用会被跳过，重复或缺少 label 的 figure 不再触发第二次插图。

## 2.1.0 - 2026-06-08

### 新增

- 新增 `paper-fetch auth ams`：打开 headed CloakBrowser 完成 AMS 合法站点验证，保存 storage-state JSON，并可把 `PAPER_FETCH_AMS_STORAGE_STATE_JSON` 写入 paper-fetch 用户环境文件。
- 新增 Elsevier PII URL 解析：直接输入 ScienceDirect 或 LinkingHub `/pii/...` URL 时会提取 PII，先用 Elsevier 官方 Abstract PII API 补 metadata，再进入常规 DOI 全文路径。

### 变更

- AMS browser workflow 和 provider status 现在要求显式配置 `PAPER_FETCH_AMS_STORAGE_STATE_JSON`；AMS 不再依赖无状态 browser 启动，也不把 `CLOAKBROWSER_USER_DATA_DIR` 当作认证来源。

### 修复

- Springer HTML 虽被 availability 判为可用但最终只渲染出 abstract-only Markdown 时，现在会继续尝试 PDF fallback，而不是提前返回摘要级结果。
- Crossref 标题查询同时命中近重复预印本与正式发表版本时，现在优先选择正式发表候选。
- Springer article-in-press 提示页在缺少摘要后正文时会被识别为 availability blocker，避免误判为全文可用。
- IOP Appendix figure caption 已在正文 Markdown 出现时不再重复追加；已渲染但非内联图片对应的 figure asset caption 也会去重保留。

## 2.0.0 - 2026-05-28

### 变更

- MCP provider 指引改为从运行时 provider catalog 派生，使可用 provider hint、browser-runtime provider 和公开 source 名称与已注册 provider 保持一致。

- browser-workflow provider 改为通过 provider spec 标记，不再维护单独硬编码的 browser-runtime provider 列表。

### 移除

- 从随包脚本中移除 Gemini skill 安装器和旧版 Codex MCP runner 脚本。

## 1.9.0 - 2026-05-27

### 新增

- 新增 AIP Publishing (`aip`)、IOP Publishing (`iop`) 和 ACS (`acs`) provider，支持 DOI/域名路由、CloakBrowser HTML、seeded-browser PDF fallback、正文资产与 provider-managed metadata/abstract 降级。AIP、IOP 来源分别为 `aip_html` / `aip_pdf`、`iop_html` / `iop_pdf`；IOP 拒绝 Radware/hCaptcha challenge。
- 新增 `prepare-human-preflight` 和 `finalize-review-artifact` 两段式人工 gate，分别审核 waterfall/access 和批量 Markdown。

### 变更与修复

- fixture discovery 按 DOI prefix 过滤，排除 off-provider、challenge、access-blocked 和 empty-shell 高置信度全文候选。
- 保留 ACS 正文 figure 图片链接，下载后将 Markdown 链接改写为本地路径。

## 1.8.0 - 2026-05-26

### 新增

- 新增 PLOS (`plos`) provider：支持 `10.1371/` 与 `journals.plos.org`，优先公开 JATS XML，提供 direct HTTP PDF 和 metadata fallback，来源为 `plos_xml` / `plos_pdf`。
- 新增 Oxford Academic (`oxfordacademic`) provider：支持公开 HTTP HTML 与验证后的 article-PDF fallback，来源为 `oxfordacademic_html` / `oxfordacademic_pdf`。

### 修复

- PLOS 图片下载跟随签名重定向，并将下载后的图片链接改写为本地路径；graphic-only JATS 公式保留为公式图片。
- 保留 Oxford Academic Silverchair 公式段落，从可见 reference-list 文本渲染引用。
- 更新 Royal Society Publishing PDF fallback 渲染结果。

## 1.7.0 - 2026-05-24

### 新增

- 新增 Annual Reviews (`annualreviews`) provider：支持 `10.1146/`、CloakBrowser HTML、seeded-browser PDF fallback、abstract-only 降级及正文图片。
- 新增 Royal Society Publishing direct HTTP HTML provider 与严格 PDF fallback。

### 修复

- 等待 Annual Reviews 动态全文容器，不再把机构 “access provided by” 提示判为付费墙。
- browser PDF 下载返回非 PDF 时报告 `NON_PDF_FALLBACK_CONTENT`；Chromium 返回 PDF viewer shell 时，通过同一 browser request context 重新取得真实 PDF。
- fixture 捕获可复用同一 DOI 的多个 purpose；已有填充正文容器时不再误判同页访问 UI 为 access gate。
- 保留 Royal Society Publishing Silverchair 图注，并清理其 PDF fallback 水印及页面占位噪声。
- 已知 MDPI 数字段 article URL 可直接推导 DOI，已知 DOI suffix 可反推 landing URL。
- 将公式 Node workspace 同步到 `katex` 0.17.0。
- 外部公式转换器和 PyMuPDF Windows Tesseract 探测输出中的非法 UTF-8 使用 replacement 解码，避免 reader thread 抛出 `UnicodeDecodeError`。

## 1.6 - 2026-05-22

### 新增

- 新增实验性 macOS 离线 release tarball，覆盖 CPython 3.11、3.12、3.13、3.14，并在 CI 中验证安装、headful 布局和 CloakBrowser smoke。

- 新增 AI provider onboarding 的 operator access review 和 Markdown review artifact，并用 schema gate 在 discovery 前和 acceptance 阶段校验。
- 新增本地 `scripts/dev-preflight.sh` 门禁、低强度 contract 层 `mypy` 检查、公式 Node 包版本同步测试，以及 golden corpus provider adapter，方便后续 provider 接入。

### 变更

- manifest 驱动的 fixture 捕获新增 `--all` 批量模式；provider scaffold replay 在目标文件已存在时返回 merge plan JSON。
- live review 现在会对照 manifest `route_sources` 校验 provider source，并复用 manifest Markdown contract 做自动 issue 分类。
- 离线安装器生成和刷新 `offline.env` managed block 时默认启用普通 Chrome browser User-Agent，降低 CloakBrowser 抓取 AGU/Wiley 时停在 Cloudflare challenge 页的概率。
- MCP status、live review 支持和 golden corpus 代表样本覆盖尽量从 provider 事实源派生，减少新增 provider 时的硬编码同步点。
- 新增 MDPI CloakBrowser HTML 与 browser PDF fallback，来源为 `mdpi_html` / `mdpi_pdf`。

## 1.5.6 - 2026-05-18

### 修复

- 修复 Windows 离线安装器 smoke check：改为把 bundled Python 探针写入临时 `.py` 文件后执行，不再通过 `python.exe -c` 传递多行脚本，避免 PowerShell/native command 边界剥离 CloakBrowser 检查中的引号。

## 1.5.5 - 2026-05-17

### 修复

- 恢复 Wiley 在 Cloudflare/challenge HTML 失败后的全文 waterfall：仍会继续尝试 browser PDF/ePDF fallback，再尝试可选 Wiley TDM API PDF lane，全部失败后交给 provider-managed metadata-only 降级。
- 保留 AGU/Wiley Cloudflare workaround 的推荐路径：优先设置 `PAPER_FETCH_BROWSER_USER_AGENT`，通常继续使用 headless CloakBrowser。

## 1.5.4 - 2026-05-17

### 变更

- Linux 离线 release asset 从 `.tar.gz` 包改为单文件自解压 `.sh` 安装器，支持 `--install-dir <path>`，默认安装到 `~/.local/share/paper-fetch-skill`。
- Linux 和 Windows 离线升级会在安装新版 runtime-only payload 前清理旧 runtime payload，同时保留用户写入的 `offline.env` 内容，并刷新受管理的环境变量、PATH、skill 和 MCP 注册块。
- Linux 离线卸载语义调整为 `--uninstall` 只移除用户级 shell / skill / MCP 集成，`--purge` 才显式删除固定安装目录。

### 修复

- 修复 Windows 离线安装器在 runtime 文件已安装后，仍会因用户级集成或 smoke check 在本机失败而中断的问题；相关警告现在写入 `install-helper.log`。
- 修复 Linux 离线安装器的 CloakBrowser 检查以及 Claude MCP 注册参数，使其匹配当前 host CLI。
- 修复 browser PDF fallback 在调用方已处于 asyncio loop 中时直接启动 Playwright Sync API 的问题，相关 CloakBrowser 同步工作现在转交到 worker 线程执行。

## 1.5.3 - 2026-05-17

### 变更

- Windows 离线安装器改为只打包 embedded runtime、已安装 Python 包、命令启动器、静态 skill、formula tools 和安装器元数据，不再把仓库源码快照或构建 wheelhouse 放进安装后的 payload。

## 1.5.2 - 2026-05-17

### 变更

- Linux 离线 tarball 改为预安装 runtime 包，包含 `bin/` 启动器和 `runtime/site-packages/`，不再分发仓库源码快照或目标机安装用 wheelhouse；安装阶段不再运行 pip。

### 修复

- 修复 Wiley、Science、PNAS、AMS 的 Atypon browser HTML 路线：当稳定全文 DOM 已出现时，不再因为页面残留 Cloudflare/challenge 文案而过早判定 HTML route 失败。

## 1.5.1 - 2026-05-17

### 修复

- 调整 browser workflow 的 User-Agent 策略，CloakBrowser/Playwright context 不再默认继承 `paper-fetch-skill/<version>` HTTP UA。
- 新增 `PAPER_FETCH_BROWSER_USER_AGENT` 作为仅用于浏览器上下文的 UA 覆盖；显式设置的 `PAPER_FETCH_SKILL_USER_AGENT` 仍作为兼容 fallback 可用于浏览器上下文。
- 补充 AGU/Wiley 遇到 Cloudflare challenge 时的配置说明：可在保持 headless CloakBrowser 的同时设置普通 Chrome UA。

## 1.5 - 2026-05-16

### 新增

- 新增基于 CloakBrowser 的浏览器运行时抽象和 provider 状态诊断，替代 FlareSolverr 运行时路径。

### 变更

- 将 Science、PNAS、Wiley、AMS、IEEE 浏览器/PDF 流程、MCP 诊断、live runner、安装器、离线包和 CI 从 FlareSolverr 专用路径迁移到共享 CloakBrowser/browser runtime 路径。
- 移除内置 FlareSolverr 源码、安装脚本、vendor patch、文档和 release 包运行时资产；离线包现在分发 `cloakbrowser` Python 包，并说明浏览器 binary 不再重新分发。
- arXiv HTML 资产处理现在会在官方 HTML 只暴露缺失图片占位符时，从 arXiv e-print source package 恢复 figure 资产；source PDF figure 会渲染为 PNG 资产并插回 figure caption 附近，全文抽取仍优先使用官方 HTML。
- Browser workflow 并发资产下载现在使用线程私有的 browser/context/page 实例，而不是在 worker 线程之间共享 `RuntimeContext` browser。
- 围绕新的运行时契约优化了 browser workflow 抓取、CLI 输出目录处理、provider request options、MCP cache payload 处理，以及 fixture/scaffold 文档。

### 修复

- 修复 Windows 离线包构建器，使 MCP command wrapper 的 PowerShell here-string 在写入 `README.offline.md` 前正确闭合。
- 在浏览器抓取期间抑制 CloakBrowser 首次启动时输出到 stderr 的推广 banner。

## 1.4.1 - 2026-05-15

### 新增

- 新增原生 CLI 批量抓取，支持 `--query-file`、逐条输出文件、JSONL 批量摘要、有界 `--batch-concurrency`，以及不终止整批任务的逐条失败报告。
- 新增专用 CLI 文档，说明输出路由、artifact 模式、asset profile、`--save-markdown` 和批量模式行为。

### 变更

- 调整 CLI 输出/artifact 语义，使批量和单条 query 运行都能一致地区分主输出文件、保存的 Markdown 和 provider artifact。
- 更新 MCP fetch/cache payload 行为，覆盖 inline image budget、cache resource 可见性和 schema 覆盖。
- 加固 Elsevier Markdown 和 Springer HTML 抽取中关于表格、figure、资产链接重写和 provider 专属清理的处理。
- 修复离线安装器 smoke check，使 Linux 和 PowerShell 安装都使用当前 MCP provider-status 入口点。

## 1.4 - 2026-05-12

### 新增

- 新增面向 `arxiv.org` 和 DOI prefix `10.48550/` 的 `arxiv` provider；官方 HTML 成功时发布 `arxiv_html`，文本 PDF fallback 发布为 `arxiv_pdf`。

### 变更

- 集中 provider source ownership，包括 Springer HTML/PDF source ownership、API-like hosts、Wiley TDM URL template、Springer/Nature domain matching、workflow HTML-managed fallback marker，以及 `ProviderSpec` / `SOURCE_PROVIDER_MAP` 中的正文文本阈值。

- Golden criteria live review 现在把 `copernicus` 纳入受支持 provider rotation 和 provider-status diagnostics。

- 澄清 CLI 输出语义：显式 `--format` 与 `--output-dir` 和 stdout 输出同时使用时，现在也会在 `--output-dir` 下写入同格式文档副本；`--output` 仍然是显式格式化输出文件路径。
- Golden criteria live review 现在把 `arxiv` 视为受支持 provider，记录 arXiv provider status，在 arXiv API metadata 出现短暂失败时保留 derived-URL fallback，并将 arXiv 资产部分下载诊断分类为 `asset_download_failure`。
- arXiv metadata enrichment 现在使用小型内部 Atom API client 做 ID lookup，不再依赖 PyPI `arxiv` / `feedparser` dependency chain。
- arXiv HTML 资产下载现在使用 provider 专属的较低并发上限，并对网络异常失败顺序重试一次，同时将不可重试失败保留在 `quality.asset_failures`。
- arXiv fulltext routing 现在固定为官方 HTML 优先，并直接使用文本 PDF fallback；废弃的本地 source-conversion fallback code 及相关资产处理不再属于受支持 route。
- arXiv 官方 HTML Markdown cleanup 现在会合并普通正文硬换行，清理 LaTeXML TeX annotation 内嵌套的 `$...$` delimiter，并把全宽表格标题行从 GFM pipe table header 中提升出来。

- Elsevier XML body asset download 现在只对短暂网络失败项顺序重试一次，并在重试成功时移除原资产失败记录。
- Wiley formula image discovery 现在包含 `data-altimg` fallback span 和 display formula container，因此 image-only formula 可以进入 `kind="formula"` 资产下载路径，而不再要求必须有 `<img>` tag。
- IEEE 文章号只从 `/document/{article_number}/` landing path 解析；Springer/Nature Creative Commons 清理不再删除 article root。

## 1.3 - 2026-05-09

### 新增

- 新增面向 Copernicus Publications DOI prefix `10.5194/` 的 `copernicus` XML-first provider；NLM/JATS XML 成功时发布 `copernicus_xml`，文本 PDF fallback 发布为 `copernicus_pdf`。

- 加固旧文章 Copernicus fallback 处理：当 XML 只暴露 abstract-level 内容时，这些 XML 失败现在会直接继续进入文本 PDF fallback；landing page 省略 PDF metadata 时，PDF discovery 会包含 DOI-derived `.pdf` candidate。

### 重构

- 将仅开发使用的 `geography_live`、`geography_issue_artifacts` 和 `golden_criteria_live*` module 从 `paper_fetch.*` 移到仅 source-tree 可见的 `paper_fetch_devtools.*`；wheel 不再分发这些 module，现有 repo-local script CLI 保持相同行为。

### 变更

- Copernicus XML extraction 现在在 validation 和 article assembly 中复用已解析 XML root，使用具名阈值验证可用正文段落，并在 landing HTML 无法抓取时继续使用 DOI-derived XML/PDF URL。
- Copernicus XML asset 现在以 `original_url` 作为 canonical remote URL，共享资产下载在下载后镜像兼容 URL 字段；table asset 直接以 `kind="table"` 和 `table_render_kind` 输出。
- 安装器结束摘要现在会明确提示 Elsevier 全文抓取需要从 <https://dev.elsevier.com/> 申请并配置 `ELSEVIER_API_KEY`，并指向对应 `.env` 文件。
- Windows 离线发布产物改为 `paper-fetch-skill-windows-x86_64-setup.exe`，内置 CPython 3.13 x64、Python 依赖、Playwright Chromium、formula tools、FlareSolverr runtime、Codex / Claude Code skill 和 MCP 注册 helper。
- GitHub Actions 在 `v*` tag push 或显式手动发布时，会等常规验证、完整 Linux 离线包矩阵和 Windows x86_64 setup exe 成功后创建 GitHub Release，并上传 4 个 Linux tarball 加 1 个 Windows 安装器 release asset。
- 扩展正文图片 payload 识别与落盘格式：除现有 PNG/JPEG/GIF/WebP/AVIF/TIFF 外，支持 SVG 文本、BMP、ICO、APNG、HEIC/HEIF 的 MIME/扩展名映射；正文图片保存前会确认 payload 具备图片 magic 或顶层 SVG 文档特征，避免把 challenge HTML 当图片保存。

- 为 Wiley / Science / PNAS 正文抓取增加 FlareSolverr HTML 快速首轮：主 HTML 请求使用 `waitInSeconds=0` 和 `disableMedia=true`，遇到 challenge、访问拦截、摘要重定向或正文抽取不足时自动回退到原保守等待策略。
- 图片恢复、正文/附件资产下载、figure-page HTML 发现继续走允许媒体资源的路径，避免 `disableMedia` 阻断 full-size 图片发现与下载。

## 1.0.0 - 2026-04-26

### 变更

- 将包发布为 `1.0.0`，并更新默认 `paper-fetch-skill/1.0` User-Agent。
- 加固 Wiley / Science / PNAS seeded Playwright 图片抓取，使 Cloudflare challenge page 和非图片响应快速失败，而不是阻塞 live review。
- 调整 Wiley 全文 waterfall 顺序：当本地浏览器运行时就绪时，browser PDF/ePDF fallback 现在先于可选 TDM API PDF lane 执行，使 `wiley_browser` 保持为默认成功 route。
- 将 `code_availability` 新增为一等 section kind。Elsevier、Springer / Nature、Wiley、Science 和 PNAS 现在共享 data/code/software availability 分类，在最终 Markdown/ArticleModel 输出中保留这些 section，并将其排除在 body sufficiency metric 之外。

## 2026-04-25

### 变更

- 将 Wiley / Science / PNAS HTML asset downloader 提升为共享 Playwright primary path。Figure、table 和 formula image candidate 现在每次下载尝试复用一个 seeded browser context，而不是先尝试 direct HTTP。
- 保持 full-size/original candidate 优先于 preview candidate，但现在两个层级都通过同一个共享 browser context 抓取。目标 provider 下载报告 `download_tier="full_size"` 或 `download_tier="preview"`，而不是 `playwright_canvas_fallback`。
- 收紧 browser-workflow image recovery path：重复的 figure-page / image-candidate URL 会按 attempt 缓存，body-image payload download 现在使用固定受限并发并保持稳定输出顺序，当 `solution.imagePayload` 缺失或无效时 FlareSolverr recovery 不再回退到 screenshot cropping。
- 保留 FlareSolverr seed refresh retry 来处理部分资产失败，同时保持非目标 provider（如 Springer）的 generic HTTP-first asset downloader 不变。
- 扩展 HTML formula handling，使 Wiley、Science / PNAS shared HTML 和 Springer / Nature 路径在可能时保留 MathML，并在 MathML 缺失或不可用时保留 formula image fallback 为 `![Formula](...)` asset。
- 在 asset-link rewrite 后 normalize 最终 Markdown，使下载的 figure / table / formula link 在 section parsing 前替换 remote URL，block image 与相邻 heading/text/math fence 分隔，空 body parent heading 仍保持可见。
- 加固结构化 metadata 和 references：front matter 会 unescape HTML entity，Elsevier XML reference 不再跳过稀疏 bibliography entry，Wiley / Springer-style HTML reference 会移除 link chrome，并优先使用可见 citation text 而不是 DOI-only snippet。
- 收紧 Springer / Nature HTML cleanup，移除更多 article chrome 和 license section，保留 main body 之外的 scientific back matter，抽取 formula image asset，并在 table-page parsing 失败时输出显式 table-body-unavailable placeholder。
- 调整 golden-criteria live issue 分类，使 formula-only preview fallback 不被视为 asset-download failure；非 formula preview fallback 除非明确接受，否则仍视为 asset issue。

## 2026-04-19

### 变更

- 新增仓库本地 geography report/export/group 脚本，不增加安装后的 CLI 命令或 MCP tool。

## 2026-04-16

### 新增

- 新增公开 `provider_status()` MCP tool，可在不探测远端 publisher API 的情况下报告 `crossref`、`elsevier`、`springer`、`wiley`、`science` 和 `pnas` 的稳定本地诊断。
- 新增 provider-level status probing，提供稳定的 `ready` / `partial` / `not_configured` / `rate_limited` / `error` 语义，以及每个 provider 的 `checks=[...]` details。
- 新增 MCP `resources/list_changed` 支持：当 `fetch_paper()`、`list_cached()` 或 `get_cached()` 改变当前 session 可见 cache-resource URI set 时，对 cache resource 发出通知。

### 变更

- 变更全部 8 个公开 MCP tool，使其暴露 `ToolAnnotations`；read-only tool 现在声明 `readOnlyHint=true`，而 `fetch_paper` 因可能刷新本地 cache 文件仍保持 writable。
- 修改 Science / PNAS local diagnostics，使 MCP 可在不修改 rate-limit tracking file 的情况下检查 FlareSolverr runtime readiness 和本地 rate-limit window。
- 修改 `batch_resolve()` 和 `batch_check()`，当请求超过 `50` 个 query 时直接拒绝，而不是尝试执行超大 batch run。
- 修改 MCP initialization，使 server 在支持的 transport 上声明 `capabilities.resources.listChanged=true`。

## 2026-04-15

### 新增

- 新增专用 `has_fulltext(query)` MCP probe tool，使用低成本 Crossref、provider-metadata 和 landing-page HTML-meta signal。
- 为全部 7 个公开 MCP tool 新增 JSON output schema，使 schema-aware client 可以校验 tool result 并提供更强 autocomplete。
- 新增 `fetch_paper(..., prefer_cache=true)` cache-first short-circuit，由 MCP-local cached FetchEnvelope sidecar 支持。
- 当可识别缺失 credential 或必需 environment variable 时，在 MCP error payload 上新增 `missing_env=[...]`。
- 新增两个 MCP prompt template：`summarize_paper(query, focus)` 和 `verify_citation_list(citations, mode)`，分别用于 cache-first paper summary 和 batch-first citation-list triage。
- 在 `fetch_paper` result、`article.quality` 和 `batch_check(mode="article")` item payload 中新增 `token_estimate_breakdown={abstract,body,refs}`。

### 变更

- 修改 `batch_check(mode="metadata")`，复用低成本 probe path，而不是运行完整 fetch waterfall。
- 修改内置 skill layout，变为薄 `SKILL.md` entrypoint 加 `references/` 文档，用于环境变量、CLI fallback 和 failure handling。
- 修改 `batch_resolve` 和 `batch_check`，接受可选 `concurrency`，允许跨 host overlap，同时共享 HTTP transport 仍序列化同 host request。
- 修改长时间运行的 MCP `fetch_paper` 和 `batch_*` tool call，使其协作式观察 cancellation，已取消请求会停止后续网络工作。
- 修改 MCP cache resource，使显式非默认 `download_dir` 也会为当前 server session 注册 scoped cache-index 和 cached-entry resource。
- 修改 MCP `fetch_paper.strategy`，接受可选 `inline_image_budget` 控制 inline `ImageContent` 上限，同时不改变 service-layer fetch 行为或 cache eligibility。
- 修改 `token_estimate` 语义，使其作为 `abstract + body` 保持向后兼容；新的 `refs` budget 只存在于 `token_estimate_breakdown`。
- 修改 MCP cached FetchEnvelope sidecar 加载逻辑，使读取早于新 contract 的旧 cache entry 时回填缺失 token-breakdown 字段。

## 2026-04-14

### 新增

- 新增公开 `science` 和 `pnas` provider route，包括 direct `provider_hint`、`preferred_providers` 和最终 `source` 支持。
- 新增 repo-local Science / PNAS provider 实现，位于 [`src/paper_fetch/providers/science.py`](src/paper_fetch/providers/science.py) 和 [`src/paper_fetch/providers/pnas.py`](src/paper_fetch/providers/pnas.py)，由共享 FlareSolverr、HTML cleanup 和 Playwright PDF-fallback helper 支持。
- 新增 repo-local `vendor/flaresolverr/` workflow asset、[`scripts/`](scripts) 下的薄 wrapper script，以及 `docs/flaresolverr.md` 中的专用 operator guide。

### 变更

- 扩展 `SourceKind` 和 service provider registry，使 `science` 与 `pnas` 成为一等 public provenance value，而不是仅 envelope-only alias。
- 使 Science / PNAS 使用 provider-managed `HTML first -> PDF fallback -> metadata-only fallback` 链，并在选择这些 provider 后显式跳过 generic `html_generic` fallback。

- 在 Science / PNAS 全文检索继续前，新增对 `vendor/flaresolverr`、`FLARESOLVERR_ENV_FILE`、本地 FlareSolverr health 和必需 local rate-limit setting 的显式 repo-local runtime check。
- 在 user data directory 中新增本地 Science / PNAS rate-limit accounting，并让这些 route 上的 `asset_profile=body|all` 以带 warning 的 text-only downgrade 处理，而不是 hard failure。
- 扩展 `install-formula-tools.sh`，使 repo-local development 可以通过一个入口 bootstrap FlareSolverr source setup、Playwright Chromium 和 headless `Xvfb` prerequisite。

## 2026-04-13

### 新增

- 新增 MCP cache indexing，提供 `list_cached()` / `get_cached()`，以及默认共享下载目录的 `resource://paper-fetch/cache-index` 和 `resource://paper-fetch/cached/{entry_id}` resource。
- 新增 `batch_resolve(queries)` 和 `batch_check(queries, mode)` MCP tool，使 citation-list workflow 可以保持串行、复用 transport 且节省 context。

- 当 `strategy.asset_profile` 为 `body` 或 `all` 时，为少量本地 body figure 新增 inline `ImageContent` 支持。
- 为 `fetch_paper`、`batch_check` 和 `batch_resolve` 新增结构化 MCP progress update 和 structured log notification。

- 在 [`docs/architecture/probe-semantics.md`](docs/architecture/probe-semantics.md) 中新增 probe-semantics design note，用于定义未来 `has_fulltext(query)` 方向。

### 变更

- 在 MCP `fetch_paper` surface 暴露 `download_dir`，使 task-local directory 可覆盖 `PAPER_FETCH_DOWNLOAD_DIR` 和 XDG 默认值。
- 扩展 MCP `resolve_paper`，使其接受 raw `query` 或结构化 `title` 加可选 `authors` / `year`。
- 更新 static skill，记录真实默认值、影响行为的 environment variable、error contract、cache-first call discipline 和 batch-first bibliography workflow。
- 澄清 `include_refs=null` 在 `max_tokens="full_text"` 时表现为 `all`，在 numeric token budget 时表现为 `top10`。

- 将 provider routing 转向 Crossref/domain-first hint，只有必要时才使用 DOI-prefix fallback，并向 `source_trail` 添加 route diagnostic。

- 优化 CLI exit code、Markdown asset-link handling、render budgeting 和 token-estimation 内部实现，不改变 public fetch contract。

### 修复

- 使用 `threading.RLock` 保护 in-process HTTP GET cache。
- 将 HTTP transport 切换到 `urllib3.PoolManager`，以复用连接，同时不改变 public request contract。
- 新增 response-size guard、gzip pre-decompression size check、cache-budget eviction，以及 timeout/transient error 的更安全 retry 行为。
- 将 payload 和 asset 写入改为 atomic `.part -> replace` 流程，避免失败写入破坏最终文件。
- 收紧异常处理，使 programming error 不再被静默降级成 partial-download 或 fallback path。
- 通过强制 `download_dir=None` 防止 `batch_check()` 将 payload 写入磁盘。
- 即使未请求 `article`、`markdown` 或 `metadata`，导致其返回为 `null`，仍保留 top-level fetch provenance field。
