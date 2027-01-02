# Paper Fetch Skill 架构与业务流程

本文说明可复用核心库、CLI adapter 和 thin skill 的职责、数据契约及扩展边界。
稳定入口为 `paper-fetch` 和静态 Skill；运行时代码位于 `src/paper_fetch/`，
静态 skill 位于 `skills/paper-fetch-skill/`。provider 配置与获取顺序见
[provider 指南](../providers.md)，提取语义见[规则文档](../extraction-rules.md)。

## 来源保真与独立验证

每家 Provider 根据原始 HTML 或 XML 的结构判断内容归属，负责模板差异、候选来源配对与对象绑定。只有在不同来源具有相同语义时才共享算法。保存原件定位后再清理工作副本，未知容器中的可读内容应保留。共享组装和渲染沿用已确认的归属。

统一模型以 `Section.segments` 表达阅读顺序，以 `ObjectRegistry` 关联对象、表示和文件，以 `RenderMap` 记录最终位置。同一对象可以出现多次，文件去重不能合并对象身份。章节和对象范围均从最终文件的 UTF-8 字节计算，区分直属内容和子树范围。

生产验收在一份报告中分别记录来源损失和交付错误。通过验收只能说明适用检查没有发现阻断问题。独立测试从原件确定预期，覆盖同一规则的保留与排除样本，核对正常入口、适用回退、模型往返、Markdown、索引切片及实际文件。原样回放验证真实遗漏，最小变体验证触发条件。详见[来源保真规则](../extraction-rules.md#rule-source-fidelity)。

## 当前系统分层

### 1. CLI 层

入口：`src/paper_fetch/cli/`（`__init__.py`、`commands.py`、`parser.py`、`fetch_runner.py`、`manifest_io.py`、`progress.py`、`subcommands.py`）

- 将命令行参数解析为强类型 `CliCommand`（单篇/批量 `fetch`、`lookup`、`resolve`/`check`、`fetch-assets`、`auth`、`browser-preflight`、`doctor`、`update`）与 `FetchOutputPlan`，组装 `FetchStrategy` 与 `RenderOptions`
- 通过 `service.fetch_paper()` 抓取，处理交互认证和进度回调，管理根 `RuntimeContext` 的生命周期
- 控制 stdout、stderr、信号与退出码

不负责 provider 选择与正文抓取策略。

### 2. 文件交付与本地查找

`src/paper_fetch/delivery/` 提供紧凑验收、逐篇回执和索引、目录内文件校验、`lookup`、批次续跑与附件续传。每篇原子保存 schema-v7 manifest 后输出回执，批量最终汇总按输入顺序保存。

`delivery.contracts` 定义单篇和批量共用的执行选项与输出计划。`delivery.output` 选择主文件、保护已有全文并按目标路径重写资产链接。`delivery.manifest_io` 构建请求参数、阅读快照、尝试记录和回执，`delivery.batch` 负责续跑记录及最终 JSONL。CLI 为文件交付同时获取 `article` 和 `markdown`。验收和请求指纹仍使用 `compute_output_modes()` 从用户输出计划推导的模式。

逐篇 `manifest.json` 是归档依据。完成单篇或批量写入后，每个 run 原子发布独立的 `run-index.json`。可调用 `paper_fetch.delivery.archive_index.rebuild_archive_index(root)` 显式合并为 `.paper-fetch-results/archive-index.json`。未覆盖的 run 单独查询，缺失、过期或损坏的索引回到逐篇记录。`lookup` 全程只读。批量正文交付的 `ArchiveIndex` 按文件状态缓存记录。DOI 和文件名只用于初筛，复用前仍核验请求及文件字节，覆盖主文件前在目标锁内重读权威 manifest。

直接引用旧文件的续跑、复用和回退记录不参与重复排名。`lookup` 优先原始获取时间，在同一来源中优先不低于原等级的最高提取修订号，再看目录参数顺序和记录 ID。`--reuse-existing` 和历史回退依次比较本次请求下的等级、原始获取时间、有效提取修订号、记录 ID。历史回退还须严格优于本次结果。

### 3. Skill 层

入口：`skills/paper-fetch-skill/`

- 告诉 agent 何时使用 CLI 获取并阅读本地文件，提供薄说明和渐进式引用文档
- `scripts/skill_integrity.py` 由构建器和安装器调用，对路径排序后的完整 regular-file inventory 计算稳定 aggregate SHA-256/version；offline staging/manifest 与 host 安装副本共用该语义，missing/extra/symlink/special 均 fail closed
- `agents/openai.yaml` 是仓库内 canonical 静态模板，随 bundle 一起哈希和发布，不在安装时动态生成

不负责安装依赖、抓取逻辑、provider 配置。

### 4. Service Facade 层

入口：`src/paper_fetch/service.py`

服务层提供 `resolve_paper()`、`probe_has_fulltext()` 和 `fetch_paper()`。CLI 单篇入口与批量调度器分别管理请求上下文，抓取和交付复用同一个 `RuntimeContext`。provider route 判断、HTML 提取、payload 写盘策略都由 workflow / provider / artifact 层负责。

#### Python 导入迁移

包根的常用入口仍按需加载。直接使用内部模块的调用方采用以下路径，表中省略 `paper_fetch.` 前缀。

| 用途 | 定义模块 |
| --- | --- |
| `FetchStrategy`、`PaperFetchFailure`、`HasFulltextProbeResult` | `workflow.types` |
| `RuntimeContext` | `runtime` |
| `ResolvedQuery`、`StructuredResolveRequest`、`resolve_query` | `resolve.query` |
| `CrossrefLookupClient` | `metadata.crossref` |
| `build_asset_quality_summary`、`logical_asset_kind` | `quality.assets` |
| `FormulaConversionResult`、MathML 转换函数、`formula_runtime_env` | `formula.convert` |
| `render_markdown_image`、`short_image_alt` | `markdown.images` |
| 模型、获取来源、出版日期 | `models.schema`、`acquisition`、`publication_dates` |
| 客户端工厂、元数据合并、结果组装 | `providers.registry`、`metadata.types`、`workflow.rendering` |
| 路由声明与执行策略类型 | `provider_contracts` |
| 按状态顺序列出全部来源 | `provider_catalog.provider_names()` |
| 浏览器客户端与配置 | `providers.browser_workflow.client`、`providers.browser_workflow.profile` |
| 浏览器运行时函数、类型、会话种子 | `providers.browser_runtime.api`、`providers.browser_runtime.types`、`providers.browser_runtime.seed` |

命令行解析使用 `paper-fetch resolve`。期刊名规范化直接调用 `normalize_journal_name.normalize_journal_name()`。解析和公式转换优先使用显式传入的环境，其次使用当前请求环境，最后才读取默认配置。`env={}` 表示使用空配置。

通过 `extraction.html.provider_rules.provider_html_rules()` 查询 HTML 规则。`providers._definitions` 将规则名称、别名和非通用噪声配置名规范化到同一索引，查询时只加载命中的 provider。`AvailabilityContainerRules` 在初始化时按默认顺序合并站点选择器并去重。可用性检查由 `quality._container_cleanup.select_container` 按选择器优先级和文档顺序收集候选，取可用性得分最高的首个节点。没有候选时尝试使用 `body`。清理使用同一组站点规则并保留公式脚本。正文选区由各家提取入口确定。Python 内部转发入口已删除。CLI 选项、JSON 字段和归档格式保持原有契约。

直接调用下列 Python 接口时，请使用关键字传参。删除字段后，后续位置参数的含义可能改变。

| 原调用或配置 | 迁移方式 |
| --- | --- |
| `paper_fetch.errors.ProviderFailure` | 从 `paper_fetch.providers.base` 导入 `ProviderFailure`。 |
| `provider_display_names()`、`publisher_identity.PUBLISHER_PROVIDER_MAP` | 单个展示名用 `utils.provider_display_name()`。出版社别名由 `ProviderSpec.normalized_publisher_aliases` 统一规范化，冲突校验与 `provider_catalog` 的只读映射共用结果。 |
| `providers.base.ProviderStatusCheck`、Atypon 资产提取函数的转发导出 | 分别从 `providers._errors` 和 `providers.atypon_browser_workflow.asset_scopes` 导入。 |
| `map_request_failure` 的 `no_result_status_codes`、`no_result_messages` | 通用映射处理 404。Elsevier XML 与 PDF 在权益检查后自行处理 406 和 415。 |
| `CleanupDecision`、`CleanupAction` | 可用性检查使用 `cleanup_policy.should_drop_availability_node`，直接读取 `AvailabilityContainerRules` 的对应字段。 |
| `BrowserSessions.close_browser()` | 调用 `RuntimeContext.close_browser()`，由当前线程关闭其拥有的会话。就绪结果从 `browser_workflow.fetchers.readiness` 导入。 |
| `BatchItemResult.lane_key`、`finished_at` | CLI 从 `result.item.lane_key` 读取分组，排队耗时使用 `submitted_at`。交付时间由 `CliFetchOutcome` 记录。 |
| Atypon 标题与站点附件点击 | 标题函数位于 `providers.atypon_browser_workflow.markdown`。附件控件的展开和激活函数位于 `providers.mdpi`、`providers.annualreviews`。 |
| 资产重试类别与 IEEE 多媒体缓存 | 重试类别常量位于 `providers._asset_retry`。请求内缓存函数位于 `providers._ieee_supplementary`。 |
| `delivery.acceptance_payloads.compact_acceptance_payload` | 从 `delivery.receipts` 导入。 |
| `delivery.acceptance_payloads.expected_doi_from_query` | 从 `workflow.batch_routing` 导入，解析结果同时传给 `initial_provider_lane(query, doi)` 和 `CliBatchItem`。 |
| `RuntimeContext.fetch_trace` | 从返回结果或异常的 `trace` 读取事件。 |
| `RuntimeContext.refresh_browser_profiles()` | 浏览器会话测试直接使用 `BrowserSessions.refresh_browser_profiles()`，在所属线程刷新。 |
| `markdown_render.sections` 转发的图像属性常量 | 从 `markdown_render.figures` 导入 `INLINE_FIGURE_SRC_ATTR` 和 `INLINE_FIGURE_ALT_ATTR`。 |
| `ProviderContent.fetcher`、`html_failure_reason`、`html_failure_message` | 从路线 diagnostics、trace 与 warnings 读取获取方式及失败信息。浏览器引导结果继续携带回退原因和消息。 |
| HTML 渲染的 `retained`、`section_content_selectors` 和 `skip_first_heading` | 在 provider 内选好 DOM 后调用 `render_source_sections` 或 `render_container_markdown`。 |
| `article_from_structure` | HTML/XML 统一由 `article_from_markdown(body_sections=..., abstract_sections=...)` 接收来源顺序的章节片段、对象注册表及元数据。组装时直接使用片段，保留原始归属。 |
| `BrowserAssetPolicy.load_image`、`AssetRetryPolicy.name` | 站点在 `image_payload` 中指定取图顺序。重试策略只配置匹配与重试规则。 |
| `ProviderRouteSpec.order` | 直接按优先级排列 `ProviderSpec.routes`，catalog 仍输出从零开始的序号。 |
| `request_headers_provider` | 请求头通过 `headers` 传入。HTTP 请求与流式下载共享参数合并逻辑，显式值优先于 policy 和默认值，限流与瞬时错误各有独立重试预算。 |
| `_provider_fetch_result`、Science 的 `scoped_asset_extractor` 包装 | 客户端用 `fetch_result`。Science 在专属正文入口声明图表及附件，按来源顺序导出获取清单。 |
| `BrowserPagePolicy.refine_selected_container`、`BrowserPagePolicy.extract_asset_html_scopes` | 由本家的正文提取函数确认区域，必要时用 `prepare_article_links` 绑定来源页内别名。 |
| `providers._html_asset_engine`、`HtmlAssetExtractionPolicy` | 在论文范围内通过 `ObjectRegistry` 声明对象与表示。不同对象可关联同一文件。 |
| `BrowserWorkflowPolicy`、`ProviderBrowserProfile.policy` | 附件索引等待时间配置在 `ProviderBrowserProfile`；资源阻断仅保留在 Byparr 路线。图页发现、预览回退和原图预解析使用 `BrowserAssetPolicy`。候选续试由站点的 `BrowserPagePolicy.finish_http_review` 决定。 |
| `BrowserWorkflowBootstrapResult.warnings`、HTML 获取函数参数 | 引导结果不再传递空警告列表。回退警告由实际执行的路线生成。HTML 获取统一使用 `client.deps.fetch_html_with_browser`。 |
| 浏览器文件和图片获取器工厂 | 在 `BrowserWorkflowDeps` 中通过 `file_fetcher_factory` 和 `image_fetcher_factory` 注入。默认值直接使用 `fetchers` 中对应的 `_SharedBrowserFileDocumentFetcher` 和 `_SharedBrowserImageDocumentFetcher` 类。 |
| landing HTML 的 `decoder`、`metadata_parser` 参数 | 直接传入响应或 transport，统一调用 `decode_html` 和 `parse_html_metadata`。 |
| 渲染层的公式识别函数 | 直接从 `extraction.html.formula_rules` 导入 `formula_image_url_from_node`、`is_formula_container`、`is_display_formula_node` 和 `looks_like_formula_image`。 |
| `PublisherProfile`、`ProviderBrowserProfile.scoped_asset_extractor` | 从 `providers._registry.browser_page_policy(name)` 读取页面准备、正文和资产提取回调。各站在自己的 `ProviderBundle` 中显式注册。 |
| `SessionCacheKey`、`get_cached` | 向 `cached_call` 传入完整元组键。只读查询用 `context.get_session_cache(key)`。需要区分未命中和已缓存的 `None` 时传入独立的 `default` 哨兵。 |
| `ordered_provider_candidates` | 使用 `ordered_provider_candidate_evidence`，读取每个候选的 `provider`、`signal` 和 `strength`。 |
| `PdfFallbackStrategy.fetch` | 调用 `fetch_pdf_over_http(transport, urls, request=PdfRequestContext.for_http(...), allow_pdf_only=True, ...)`。仅浏览器导航使用 `seed_urls`。 |
| `ProviderDefinition.implementation` | 删除实现路径配置，在与 `catalog.name` 同名的 provider 模块导出 `PROVIDER_BUNDLE`。 |
| `BrowserAssetRecoveryContext.browser_cookies`、`_run_browser_asset_download_attempt` | 将 Cookie 放入 `browser_context_seed["browser_cookies"]`。`BrowserAssetRecoveryContext` 持有 transport、并发上限与会话信息。调用 `run_browser_asset_download_attempt(plan, recovery, deps=deps)` 执行当前计划。 |
| `atypon_body_ready_selectors`、`evaluate_main_world`、`context_get(page=...)` | 用 `browser_page_policy(provider).body_selectors`、`page.evaluate()` 和 `context_get(context, url, ...)`。 |
| `build_rate_limit_retry_policy`、`build_transient_retry_policy` | 通过 HTTP 请求策略配置重试。内部 `RetryState` 直接保存剩余次数和退避基数，`decide_network_error()` 删除 `emit_logs`。 |
| `article_from_provider_payload` | 传入原始 metadata、`RawFulltextPayload`、来源和警告文案。Elsevier 单独组装，公式、图片、附件函数接收已建好的索引。 |
| `_render_xml_tail(child, next_child)`、`classify_html_paragraph(title=...)` | 只向尾文本渲染器传入 `child`。段落分类的标题判断由 `looks_like_front_matter_paragraph` 回调负责。 |
| `BrowserAssetDownloadPlan.fetch_policy`、`BrowserAssetDownloadResult` | 下载步骤按资源种类决定传输顺序。首次下载与重试都返回含 `assets` 和 `asset_failures` 的字典。 |
| `should_download_related_assets_for_result`、`finalize_fetch_result_article` | 下载判定只接收已组装的临时文章。最终处理接收文章、`raw_payload` 和 `finalize_warnings`。 |
| workflow 同时接收 `clients` 和 `context` | 用 `RuntimeContext(clients=clients)` 注入客户端，向工作流传 `context`。调用方负责关闭传入的上下文。 |
| `workflow.metadata.merge_primary_secondary_metadata` | 从 `metadata.types` 导入同名函数。`MetadataMergeRule` 删除 `fill_empty` 和 `take_first_non_empty`，默认取首个非空值。覆盖、列表去重和显式空白仍按规则处理。 |
| HTML 整页转 Markdown 的旧入口 | 在发布方适配器中选取原件区域。用 `extraction.markdown_render.sections.render_source_sections` 读取已选 HTML 节点，将章节、来源和对象交给文章模型。纯 Markdown 的 token、转义与间距函数从 `markdown.inline_tokens` 导入。 |
| `filter_inline_body_figure_assets`、`filter_inline_body_table_assets` | 使用 `models.render.filter_inline_body_assets(assets, sections=sections)`，可将图和表一起传入。文章构造器的 `events` 合并到 `trace`，原事件在前。 |
| `ImageDocumentFetcher`、`FileDocumentFetcher` | 使用 `extraction.html.assets.DocumentFetcher`。下载图片和附件时，分别将对应实例传给 `AssetDownloadOptions(document_fetcher=...)`，替代 `image_document_fetcher` 和 `file_document_fetcher`。 |
| `AssetDownloadAttempt.reservation`、`AssetDownloadResolution.reservation` | 有响应时使用 `response.payload.reservation`。转换前的原图有独立的 `response.original_payload.reservation`。 |
| 基类默认状态探测、`ProviderSpec.env_requirements` | 自定义客户端实现 `probe_status()`，在其中检查本站依赖。浏览器客户端沿用 HTML、PDF、局部正文回退顺序，移除 `allow_pdf_fallback_after_html_failure()`。 |
| `probe_runtime_status(deep=True)` | 静态诊断直接调用 `probe_runtime_status()`。验证实际启动时，配置临时 profile，用 `create_runtime_manager(config)` 创建管理器，在同一线程调用 `new_context()` 并在 `finally` 中调用 `close()`。 |
| `run_browser_provider_preflight(on_result=..., cancel_as_result=...)` | 逐站调用 `preflight_browser_provider(provider, env=env, cancel_check=...)`，由调用方报告进度、处理 `RequestCancelledError`，并在结果为 `cancelled` 时停止。 |

静态诊断通过 `resolve_runtime_env()` 解析一次配置。客户端和本地探测共用解析结果，配置报告只公开各项的来源、存在状态和默认值使用情况。相同路径只加载一次，按最高优先级归属。

资产重试分类沿用内置网络错误规则。对象身份由所属论文和来源锚定，获取结果只更新对应表示。HTTP 测试从 `http.cache`、`http.transport` 访问实现，缓存限制仍通过 `HttpTransport` 构造参数设置。PDF 依赖统一以 `pymupdf` 导入。

### 5. Workflow 编排层

入口：`src/paper_fetch/workflow/`

业务编排主脑，拆成子职责：

- `resolution`：resolve、歧义处理、DOI 归一化
- `metadata`：Crossref / publisher metadata merge（底层 Crossref lookup owner 是 `paper_fetch.metadata.crossref.CrossrefLookupClient`）
- `routing`：provider 候选、probe、fallback eligibility
- `fulltext`：provider 主链与 abstract-only / metadata-only fallback，并通过 `ArtifactStore` 应用 artifact 写盘策略
- `rendering`：`FetchEnvelope`、结构化 trace 传递、最终结果组装

`BatchExecutionSession` 持有批次内的身份解析、去重分组、派发、取消和耗时统计。根运行时共享 HTTP transport 与浏览器准备结果。批次通过 `new_request_context()` 显式传入进度回调和 Provider 状态，Wiley 维护导航超时键和失效条件，AMS 认证失败按 profile 隔离。每次请求独立管理 clients、缓存、预算、deadline、诊断、浏览器租约和提交屏障。

完成回调按观察顺序向本批次的单线程执行器提交交付任务。恢复记录、身份解析取消和抓取完成共用 `FetchProgress.complete()`。进入交付时在锁内确定取消状态，锁外构建并写入记录，最后在锁内发布唯一终态。交付期间针对该项的取消响应推迟到终态之后，其他输入仍可取消，暂停仅阻止新派发。批次等待全部交付并检查异常后，才按输入顺序原子写入 JSONL。

#### 增量 batch runner 与 provider lane

批量任务统一调用 `paper_fetch.workflow.batch_runner.run_batch()`。调度器使用同步线程池和 `concurrent.futures.wait`。仅对路由未定的输入派发身份解析任务，全已知时跳过该轮。按输入序号合并结果后，以未取消的首项为代表按 DOI 分组，代表项执行元数据与路由、全文获取和渲染。等待 profile 时，工作线程保留所属 lane 的名额并让出全局执行名额，恢复后仍在原线程使用浏览器。

- CLI 与 runner 共用批次并发范围 `1..16`。批量抓取按 provider 分配名额，实际并发篇数取批次设置与 provider 限额的较小值。没有必需浏览器路线的 provider 默认限 8 篇，含必需浏览器路线的 provider 默认限 1 篇，Wiley 显式限 1 篇。HTTP 同主机请求和单篇资产下载各自使用独立限额。每批只读取一次各 provider 的固定限额。调度器按 lane 排队，从可执行队首中选择输入序号最小的一项。启用逐项取消时仍检查排队中的输入。
- `run_batch()` 默认保留结果载荷。仅 CLI 批量抓取阶段设置 `retain_payload=False`，完成回调取得完整结果并分发给重复输入，调度器保存的终态清空 `value` 和 `error`。身份解析及 `resolve/check` 保留载荷。
- lane 并发上限由调用方的函数给出，省略时只受全局执行名额限制。调度器从异常或结果分类函数取得结构化失败码和可选的 `retry_after_seconds`。观察到限流后，仅在本轮阻止该 lane 的新任务，未调度项保留对应失败码和重试时间。
- 同步完成回调按观察顺序接收 `BatchItemResult`，每项只交付一次。`BatchRunResult.results` 按输入顺序排列。回调异常写入 `callback_failures` 并保留原终态。
- 暂停阻止新派发。逐项取消由队列和在途请求分别处理。整批取消后在途任务通过 `RuntimeContext.cancel_check` 协作退出，超过宽限期时调度器调用一次取消升级回调。完成回调设置的取消事件在下一次派发前生效。

`RuntimeContext` 显式提供 env、transport、clients、下载目录、取消与 artifact store，以及当前抓取的 parse/session cache。公共 service 入口未收到 context 时自行创建并关闭；内部 workflow 要求显式传入。所有权见 [Runtime / Artifact / Cache 边界](#8-runtime--artifact--cache-边界)。

#### 统一抓取验收模型

`paper_fetch.workflow.acceptance.evaluate_fetch_acceptance()` 在入口收集本地文件事实。调用方提供的 `AssetAcceptanceSummary` 优先。否则复用与请求档位匹配的质量审计。已有结果缺少匹配审计时，本次调用只补建一次，报告仍保留 `audited=false`。正文文件计数来自质量诊断，同一资产的失败记录合并到对应诊断。随文附件逐件核对普通文件、非零大小及已记录的下载字节数。

`models` 定义数据模型和旧记录读法。各分面使用结构化事实判定，`evaluate` 汇总结果。验收期间不联网、不写文件，也不按警告文案分类。provider 记录实际执行的附件操作。CLI 归档预判和 manifest 终验均按 `ManifestRequest.supplementary_operation` 验收请求的索引或下载目标。持久化正文交付通过 `SingleFetchResult` 传递预验收报告。仅当验收完整、查询与身份、输出要求和 trace 未变，且没有本地资产、随文附件、严格资产要求或输出冲突时复用。其余路径重新验收。

`FetchAcceptanceReport` 固定包含七个分面：

| 分面 | 事实与边界 |
| --- | --- |
| `overall` | 稳定枚举 `complete`、`degraded`、`limited`、`failed`、`action_required`。 |
| `identity` | 归一化 DOI、期望 DOI、标题、候选数和 `resolved/ambiguous/mismatch/unavailable`；DOI 归一化复用 `publisher_identity.normalize_doi()`。 |
| `fetch` | `status` 为 `ok`、`failed` 或 `action_required`；`ok` 只表示调用已完成，歧义、无访问权限或配置缺失是 `action_required`，其他未产出 envelope 的错误是 `failed`。 |
| `content` | 只使用 `fulltext`、`abstract_only`、`metadata_only`、`unavailable`，保留 `requested`、`has_fulltext`、`has_abstract`、`token_estimate`，并直接持有 `semantic_losses`（表格 fallback/布局降级/语义损失、公式 fallback/missing 计数）。 |
| `asset` | 显式记录 `profile`、`requested`、`audited`、`expected`、`discovered`、`attempted`、`local`、`full_size`、`accepted_preview`、`fallback_preview`（计算属性 `preview == accepted_preview + fallback_preview`）、`failed`、`placeholder_suspected`、`not_archived`、`remote_link_count`、`remote_only_count`，以及 `require_local_body_assets` / `require_full_size_body_assets` 严格约束、satisfaction、`failure_codes`/`issue_codes` 和 `status`。`asset_profile=none` 必须得到 `requested=false/status=not_requested`，未完成 fetch 时已请求资产是 `unavailable`。 |
| `output` | 仅保留 `status`（`complete/partial/missing/not_requested`），验收调用方声明请求的 article/Markdown/metadata。 |
| `provenance` | 保留 `source`，并校验结构化 `acquisition={provider,route,representation,transport,fallback_used}` 是否与 provider catalog、source owner 和 trace fallback 事实一致；同时从 trace、质量与 asset failure 派生 `fallback_codes`/`warning_codes`/`failure_codes`。原 warning 只计数，不按消息子串分类。 |

常见状态组合是：

| 调用结果 | `fetch.status` | `content.status` | `overall` |
| --- | --- | --- | --- |
| 全文、请求输出和溯源均完整 | `ok` | `fulltext` | `complete` |
| 全文存在，但资产、表格、公式或 fallback 降级 | `ok` | `fulltext` | `degraded` |
| 只得到摘要或元数据 | `ok` | `abstract_only/metadata_only` | `limited` |
| 调用完成但请求输出缺失，或普通抓取失败 | `ok/failed` | 任意或 `unavailable` | `failed` |
| 身份歧义、DOI 不匹配、no-access 或缺配置 | `action_required` 或 `ok` | 任意 | `action_required` |

因此 transport/adapter 的 `status`、正文事实 `has_fulltext` 和任务级 `overall` 是三个不同维度，任何调用方都不得互相替代解释。metadata-only 可以同时是 `record_status=completed`、`fetch.status=ok`、`has_fulltext=false`、`overall=limited`。

验收 schema 当前为 v5（每份报告序列化 `schema_version=5`）。`evaluate_fetch_acceptance()` 汇总来源、对象、实际交付和请求满足情况。`fidelity` 的来源与交付问题分别来自提取过程和冻结文件的核对。测试端的 `tests/support/verification` 独立比对原始 HTML/XML、模型字段和最终 Markdown，记录各模板的实际检查次数及缺失原因。G1–G6 仅标识历史问题类别。复用资格、证据绑定、资产重评和文件契约直接验证 `workflow.acceptance.delivery_fidelity` 的实现。严格约束 `require_local_body_assets` / `require_full_size_body_assets`（后者隐含前者）的分母只包含需要独立归档文件的正文逻辑资产；已经以内联语义完成且没有 binary payload/remote/failure 的 table、formula 或 figure 不会被误算为缺少本地文件。两项约束默认关闭且只适用于 `body|all`；未满足时 asset/overall 降为 `degraded`，已经取得的全文仍保持 `fetch.status=ok`。严格验收使用 `asset.body_assets` 的 `all_local` 和 `all_full_size`。显式零计数表示没有正文文件义务。旧摘要缺少该字段时，读取时沿用聚合计数，序列化后保留这一结果。`delivery.receipts.compact_acceptance_payload()` 将报告投影为 CLI 回执 v3。`asset_summary` 保留请求范围、核心计数与资产问题码。未请求资产时仅输出 `requested=false` 与 `profile`。缺少版本或不支持的版本必须拒绝，不能猜测迁移。`FetchAcceptanceReport.model_json_schema()` / `fetch_acceptance_json_schema()` 是 JSON Schema 唯一生成入口。

`FetchEnvelope.trace` 是一次 fetch 的唯一完整 trace owner。provider/waterfall 先在局部列表累积事件，正文 workflow 将最终文章的 trace 直接交给 envelope，补充材料独立汇总其请求 trace；`Quality` 仅保存质量事实，独立 ArticleModel 保留完整结构化 trace。acceptance、manifest 与 CLI 都只投影 envelope 顶层 trace，两个不同 attempt 的同 code 会保留为两条真实事件。

#### 版本化 manifest record

`paper_fetch.manifest` 是单篇 CLI、CLI batch 共用的 manifest record owner。adapter 向 `build_manifest_record()` 提交原 query、JSON-safe 请求参数、`FetchEnvelope` 或结构化 error、输出文件声明和 run/index/attempt，并可传入符合复用条件的预验收报告。builder 始终处理冲突状态、trace 和文件快照。builder 读取文件事实，不写输出文件。

manifest record schema 当前为 v7（`schema_version=7`）。每条记录以 `record_status` 表示 `completed/failed/aborted`，以 `error.status` 表示失败分类，以 `output_artifacts` 记录最终文件；请求语义从 `record.request` 读取，身份、DOI、来源、acquisition、原因码、语义损失与资产计数统一从 `record.acceptance` 读取，顶层不再重复镜像（CLI stdout 的 `paper-fetch/receipt` 紧凑回执顶层仍保留 `doi`、`identity`、`query`、`acceptance`、`body_path`、`section_index_path` 等便捷投影）。

关键不变量如下：

- `index` 与 `attempt` 都从 1 开始；`run_id`、`record_id`、带时区的开始/结束时间、clock 与 UUID factory 均可注入；默认 clock 与 artifact mtime 使用 UTC。
- `request_fingerprint` 是 `record.request`（原 query 和 JSON-safe `parameters`）的 canonical JSON SHA-256；对象键顺序不会改变 fingerprint，数组顺序会保留。格式、物理位置与另存选项放在 `delivery_binding`，附件操作和是否保存来源快照属于逻辑请求。
- 身份、DOI、来源、acquisition、原因码、语义损失与资产摘要仅由内嵌的 `FetchAcceptanceReport`（v5）唯一持有，不会重新按 warning/message 文本分类。原 warning 文本只为兼容和人工诊断原样保留在 `warnings`。
- `trace` 直接由各 producer 的 `TraceEvent` 组成。内部调用将 provider、路由、重试、计时和目标作为 `trace_event()` 的关键字参数传入，移除 `TraceContext` 后持久化字段不变；message 只是说明文字，不参与 fallback/warning/failure 分类。
- 每个 `output_artifacts[*]` 记录 path、scope、kind、size、SHA-256、mtime、record completion time 和 `verified/missing/unreadable` 快照状态。stat 与 hash reader 可注入，builder 只读文件，不落盘。
- artifact facts 只表示 record 完成时观察到的状态，不证明文件现在仍存在或内容未变。

附件的独立索引、随文发现和离线重发现由同一 Provider 解释原始控件。共享层负责文件登记、下载校验与状态汇总。无址控件保留失败事实，不进入传输队列。媒体候选拒绝原因、响应验收和预览复用由各家资产策略声明。

常规入口只接受 v7 清单。HTML/XML 正文及独立附件采用提取修订 63。修订 62 及更早版本的成品不再参与常规读取、回退或续跑，已验证的正文快照可继续重建。归档候选缓存也按提取修订失效。正文来源证据、acquisition、manifest 绑定和可回放快照按 Provider、具体路线及表示类型核对。相同的表示类型不能证明来源路线一致。已发布 v6 清单内嵌验收 v4，缺少新的来源和交付证明。v5 与 v6 可用经校验的来源快照[离线重提取](../cli.md#保存来源与离线重提取)。

在现场组装和来源快照中按相同次序投影 Crossref 的 `update_to`。仅保留 `kind`、`doi`、`source` 和 `updated`，结构化日期保留 `date-parts`、`date-time` 和 `timestamp`。旧快照中已经丢失的值不回填。ScienceDirect 的浏览器快照可含 `author-panel.json`，只投影与原文 DOI、PII 相符的公开署名及相关字段。重建时核对身份及原脚本字段路径，旧档缺该资源时沿用主件中已有的证据。

图注和行内样式由 `ProviderHtmlRules` 声明，查看页选区和匹配由 `BrowserAssetPolicy` 提供。arXiv 的 `ProviderBundle` 在转换后核对原始 MathML 和同次 MathJax 排版树。候选修正只有在重新排版并通过全树核对时才会生效。

`extract_source_payload` 交由 `ProviderClient.replay_source` 恢复工作副本。通用文档回放负责 HTML 解析范围和既有 PDF 交付，XML 入口、配对响应与专属参数由各家提供。快照层按 `ProviderBundle` 的声明执行安全投影、成员摘要与身份检查。IOP 的索引控件先关联已存子页，只有请求材料时才枚举子页文件。Wiley 和 Cambridge 在同篇主文档和渲染页面之间只配对唯一且相符的文件行。

图片按 `ProviderDefinition` 的来源类型和主机登记定位资产策略。arXiv 的原始图形绑定、MDPI 地址、Silverchair 图像关系及 Springer 查看页核对由各家处理。文件真实性、对象身份和最终字节区间仍由共享层检查。

打包资源 `paper_fetch.resources.manifest/manifest-record-v7.schema.json` 是对外稳定的 Draft 2020-12 schema；测试要求它与 `generated_manifest_record_json_schema()` 同步并能验证真实 round-trip payload。删除字段、改变必填性或含义、收窄既有值域时要提升 manifest schema 版本，并保留已发布的 v3–v6 资源。缺少版本、fingerprint 或违反派生字段一致性的 record 必须拒绝。

#### 归档读取与来源回放

`delivery.archive_reader` 按 run、index 和引用链校验归属。归档内路径是相对输出根目录的 POSIX 路径。外部导出只供审计。`_scoped_fs` 在支持的平台逐级使用目录描述符与 `O_NOFOLLOW`，在同一文件描述符上核对大小、SHA-256 和文件状态。旧记录先验证原指纹和文件字节，再在内存中映射已知前缀。`acquired_at` 和可空的 `extraction_revision` 分别记录获取时间和提取器版本。

`workflow.fulltext` 在 provider 执行前保存元数据白名单。provider 保留主响应及提取所需的命名输入，最终选中的全文才会提交 `SourceSnapshotBundle`。`delivery.source_snapshot` 逐个绑定文件哈希和本地资产证据。`reextract` 只读这些来源，禁用网络、浏览器和外部打开器，经 `providers._replay` 进入现用提取、组装、验收及渲染流程。新 run 以 `reextracted_from` 记录来源与原等级，所有新文件保存在自己的逐篇目录。

`Section` 保存来源容器、角色、真实标题等级及显式父子与续段关系。`RenderMap` 在预算裁剪后跟踪可见块，链接改写同步移动游标。`sections.json` v3 和 `objects.json` v2 使用最终交付文件的 UTF-8 字节范围。对象每次出现的位置由 `occurrences` 中的 `artifact` 区分正文与附件索引。

`evaluate_request_satisfaction` 区分正文交付与随文材料验收。严格图片要求未满足会降级全文，随文验收单独决定其交付是否完成。`evaluate_reuse_eligibility` 用当前要求重算资产条件和等级，随后校验所需的文件。`--resume-run` 仍要求原 run、序号和请求指纹匹配。

#### 批量最终结果

CLI 的 `--batch-results` 只写一次最终 JSONL：每个输入恰好一条 schema-v7 record，并按输入 `index` 排列。写入复用 `ArtifactStore` 的同目录临时文件、flush/fsync、commit fence 与原子替换；默认拒绝覆盖，显式 `overwrite` 才允许替换。每篇完成后另有独立 manifest，取消时已完成文件可独立读取。

### 6. Extraction 层

入口：`src/paper_fetch/extraction/html/`

- 暴露通用 HTML 解析与 metadata 提取接口、provider 可复用的 shared extraction helpers
- 为 resolve 层提供纯 extraction 依赖边界
- 通过 `paper_fetch.extraction.html.landing.fetch_landing_html()` 统一 DOI/URL landing HTML fetch、decode、metadata extraction、final URL、status/header
- 通过 `paper_fetch.extraction.image_payloads` 统一图片 MIME 与尺寸识别
- `paper_fetch.extraction.html.parsing.decode_html()` 先处理 UTF-8 BOM 和 UTF-8，再读取 HTTP `Content-Type` 和 HTML meta 声明的字符集，随后使用 `charset-normalizer` 检测，最后才按 UTF-8 替换无法解码的字符。采集和资产下载入口都要保留可用的响应字符集。
- 适配器依据原件确定论文区域和控件的归属。已确认的正文随结构化章节传递。浏览器与直接抓取的 HTML 入口使用同一组装契约，访问评估的文本过滤只参与可用性判定。
- arXiv official HTML 系列集中使用 `paper_fetch.providers._arxiv_parsing.ARXIV_HTML_PARSER`，当前取 `choose_parser()`。必须重解析字符串片段的 AMS MathML script 例外保留在 provider DOM helper 内，并在代码旁注明原因。

<a id="extraction-stage-module-map"></a>

#### Extraction 阶段映射

`docs/extraction-rules.md` 中的受控阶段 token 与 canonical owner 的映射如下。新增提取 / 渲染规则时，优先把行为挂到这里列出的 owner；provider 层只做 publisher adapter，不新增平行 helper 入口。

| 阶段 token | Canonical module / owner | 规则范围 |
| --- | --- | --- |
| `metadata` | `paper_fetch.extraction.html._metadata`、provider metadata adapters、`paper_fetch.metadata.crossref` | 标题、作者、摘要、provider-owned 信号和 redirect stub lookup metadata。 |
| `provider-html-or-xml-extraction` | 发布方 HTML/XML 适配器、`extraction.source_ledger`、`extraction.rich_text` | 记录原件及资源关系，按发布方结构读取章节和对象。 |
| `html-cleanup` | 发布方选区与控件处理、`extraction.source_ledger.editable_html` | 在标有原件位置的工作树上处理已识别的页面控件与镜像。 |
| `availability-quality` | `paper_fetch.extraction.html.availability_policy.AvailabilityPolicy`、`paper_fetch.quality.html_availability`、`html_signals` | fulltext / abstract-only 判定、availability container cleanup、正文充分性度量。 |
| `section-classification` | `extraction.markdown_render.sections`、发布方 HTML/XML 适配器 | 依据来源区域确定章节角色、从属关系和先后顺序。 |
| `article-assembly` | `models.builders`、`models.schema` | 中间结构合并成 `ArticleModel`。 |
| `asset-discovery` | 各家提取器、`extraction.source_objects`、`extraction.attachment_ledger`、`models.objects` | 按原始控件、对象和所属关系生成图表、公式及附件清单。 |
| `asset-download` | `paper_fetch.extraction.html.assets.{download,state,streaming,recovery,conversion,requester}`、`providers.browser_workflow.fetchers`、provider asset clients | 两阶段 HTTP/browser 资产调度、每主机恢复断路器、流式读取、格式转换、cookie-aware opener 和 provider-owned 下载链路。 |
| `asset-validation` | `paper_fetch.extraction.image_payloads`、`extraction.html.assets`、`models.schema.Quality` | 真实图片校验、尺寸阈值、preview acceptance 和失败诊断。 |
| `asset-link-rewrite` | `paper_fetch.models.objects`、`extraction.html.object_links`、`workflow.rendering.rewrite_markdown_asset_links`、model asset link rewrite helpers | 远程 / 绝对资产链接改写为本地 Markdown 链接；按原 DOM 核验来源页对象链接。 |
| `table-rendering` | `extraction.table_grid`、`extraction.xml_tables`、`extraction.table_parts`、`extraction.markdown_render.table_format` | 读取 HTML、JATS 与 CALS 物理单元格和跨度，交付管道表、语义 HTML 表或带位置的保真降级内容。 |
| `formula-rendering` | `paper_fetch.extraction.markdown_render.formulas`、`paper_fetch.extraction.html.formula_rules`、`provider_rules`、`extraction.xml_formulas`、`extraction.mathml`、`markdown.math`、`paper_fetch.formula.convert` | MathML / LaTeX / 公式图片 fallback 渲染。 |
| `markdown-normalization` | `models.segments`、`models.markdown`、`markdown.inline_tokens` | Markdown 块边界、空白、行内语义与转义。 |
| `references-rendering` | `providers._html_references`、`_article_markdown_elsevier_document`、`paper_fetch.markdown.citations` | 参考文献抽取与渲染。 |
| `final-rendering` | `paper_fetch.models.render`、`ArticleModel.to_ai_markdown`、`workflow.rendering.build_fetch_envelope`、`delivery.receipts` | 最终 Markdown / CLI payload 输出。 |
| `artifact-storage` | `paper_fetch.artifacts.ArtifactStore`、`paper_fetch.delivery` | 保存 provider payload、HTML、下载资产和逐篇交付文件。 |

核心约束：

- `resolve.query` 和 `metadata.crossref` 通过 `providers.base.map_request_failure` 转换请求异常。解析 RSC 文章页时，`resolve.query` 按需导入 `providers.rsc.resolve_article_page`。通用 HTML 解析与 Markdown 渲染由提取层负责。
- 共享章节遍历将子节点渲染回调传给 figure 渲染器。XML 遍历位于 `extraction.xml_nodes`，行内 token 和纯文本渲染位于 `markdown.inline_tokens`。共享渲染器不得反向导入 Provider 实现。
- 已识别的 Nature 研究页、Nature 新闻主栏与 SpringerLink 研究页由 `providers._springer_sections` 在原件中确定区域和角色。正文充分性只评估选定的主文。Nature 新闻页的正式勘误随文末交付，SpringerLink 预览的附录和声明可随摘要交付。
- HTML 的 `ProviderContent.body_sections` 为空序列表示已检查且无非摘要章节。值为 `None` 时，`ProviderClient.ensure_html_markdown` 须调用所属发布方入口从原件读取结构。旧预览、提取诊断均不能充当正文。缺少适配器时保留原件和失败说明。JATS 直接从 front、body、back 生成同一模型。摘要块用 `source_order` 表达在全篇中的位置，`language` 传递到序列化模型。嵌套子节前后的父节续段可共用 `source_selector`。分组书目的 `Reference.group_intro` 只随该组首条引用编解码，在书目中独立成段。验证方法见[测试说明](../../tests/README.md)。
- provider-neutral 的 access signals、section semantics、language filtering 固定在 `extraction.html.signals` / `semantics` / `language`；landing fetch helper 是 provider-neutral。
- table 展开、formula 默认 token/selector、inline TeX 渲染、citation cleanup / numeric payload 等通用能力位于各自 canonical owner；publisher-specific class/selector/pattern 必须通过 `ProviderHtmlRules` 与调用方 `noise_profile` 注入，不进入通用默认规则。
- availability verdict 位于 quality 层，reason code 的 canonical owner 是 `paper_fetch.reason_codes`；生产代码和调用方统一依赖该模块。`models.schema.ContentKind` 保持显式 Literal 作为 public wire contract。
- 出版社专属的 DOM 处理由各自的结构化提取入口调用，例如 IOP 的公式归一化和 Science 的表格渲染。正文清理、资产发现与 availability 保持各自作用域，HTML/XML 规则不处理 PDF 转换结果。


### 7. Provider 层

入口：`src/paper_fetch/providers/`

- 各 provider 的 metadata / fulltext / asset 下载适配，以及 provider 格式到 `ArticleModel` 的转换
- 返回 typed provider result（`ProviderContent`、`ProviderArtifacts`、`ProviderFetchResult`），而不是用无类型 metadata 口袋回传内部状态

能力边界由 `paper_fetch.providers.protocols` 表达：`MetadataProvider` 和 `FulltextProvider` 用于 workflow typing；`ProviderClient` 是 provider 可继承的 convenience base class。

provider fulltext 内部链路统一接收同一个 `RuntimeContext`：workflow 调用 `FulltextProvider.fetch_result()` 时传入 `artifact_store=` 与 `context=`，context 继续传给 raw fulltext、abstract-only recovery、related assets 和 `to_article_model`，使同一次 fetch 内可 memo 派生 payload 并复用 runtime browser。需要原始 payload 用 `fetch_raw_fulltext()`，需要完整结果用 `fetch_result()`。`RawFulltextPayload` 不提供 `metadata` 兼容视图；route、markdown_text、warnings、trace、diagnostics 等结构化字段必须由 typed fields 传入。`ProviderContent` 唯一持有正文 URL、类型、字节、合并 metadata 与本地复制状态，通过 `RawFulltextPayload.content` 访问。

`ProviderClient.fetch_result()` 统一委托 `providers._result.assemble_provider_result()`。组装过程核验身份和访问权限，下载前记录 warnings 和 trace，在同一资产预算内处理下载。资产异常写入警告和 trace。正文对象未变且没有新增资产或失败记录时复用临时文章。完成后恢复请求原有的资产配置和存储。多路线 provider 按声明顺序调用 `WaterfallStep.run(state)`，保留各路线的条件、身份核验和失败记录。

`BUILTIN_PROVIDER_DEFINITIONS` 中的 `ProviderDefinition` 与运行时 `ProviderBundle` 共享同一个不可变的 `ProviderSpec`。它在初始化时按 `sources` 补齐路由来源，并一次性确定路由顺序和默认策略。静态定义持有 HTML 规则身份。导入 catalog 时只构造静态映射，校验名称、状态顺序、来源、身份与规则键。首次使用时，`provider_bundle()` 在锁内按已注册名称相对导入同名模块，核对 `PROVIDER_BUNDLE` 的 catalog 实例和 HTML 规则后缓存。导入和构造失败均由 `FailedProviderClient` 局部隔离。普通 client 选择和 HTML 规则查询先经静态索引定位 provider。注册测试遍历 `PROVIDER_CATALOG` 并逐个调用 `provider_bundle(name)`，检查客户端工厂唯一性。Crossref adapter 与 resolve 共同依赖 `paper_fetch.metadata.crossref.CrossrefLookupClient`。

`compile_route_execution_policy()` 编译每条路由的主机、超时、并发、QPS、瞬时重试次数、资产范围和验收策略。`provider_request_policy()` 将请求设置交给 HTTP 层。catalog 的主机和敏感头用于路由与诊断。调用方显式指定的主机许可范围仍逐跳校验。HTML/XML/PDF 正文请求在重试前检查同篇访问限制，资产和元数据请求保持原有行为。

`http.errors.TRANSIENT_RETRY_CATEGORIES` 定义超时、连接重置、连接关闭和 DNS 错误。DNS 只重试临时故障，TLS 错误不重试。路由限流重试上限为 2 次，等待预算为 5 秒，由 `http.provider_policy` 统一声明。`http.retry.RetryState` 为每次请求单独计数。GET 和 HEAD 的 5xx 与可重试网络错误共用瞬态次数和指数退避，429 使用独立次数并遵循 `Retry-After`。`doctor --catalog --json` 从同一组常量生成路由及其 `execution_policy` 的固定字段。

### 8. Runtime / Artifact / Cache 边界

`RuntimeContext` 是单次抓取的运行时 owner。根 context 拥有并关闭 transport，batch child 借用线程安全 transport 与不可变 env，独立持有 clients、session、CookieJar、预算、timing、diagnostics、缓存和提交屏障。同名 client 并发只构造一次，工厂失败由占位 client 隔离。`BatchExecutionSession` 在复用和续跑过滤后按需创建子上下文。按规范 DOI 分组后释放重复项的解析上下文，代表项保留解析缓存。同组输入只读共享本批次的获取结果，各自生成终态记录和回执。

- `parse_cache` 按内容摘要、parser 与配置缓存派生结构；同键工厂原子执行一次。未命中时深拷贝一次存入缓存并返回新建对象，命中时返回独立副本。`session_cache` 复用 resolution、metadata 与 landing probe 结果；缓存只存在于当前 context。默认写入时 `set_session_cache()` 深拷贝一次并返回 `None`，`cached_call()` 未命中时返回新建的原对象，命中时返回独立副本。`copy_value=False` 允许共享对象。
- browser provider 经 `browser_runtime` facade（`api`、`html_fetcher`、`readiness`、`telemetry`）使用平台对应的后端。Linux x86_64 和 Windows x86_64 上的 AMS 使用 Byparr，其他组合使用 Solverr Chrome。同出版社各阶段复用 context，每阶段管理自己的 page。浏览器对象绑定所属线程，由每个请求独立的 `BrowserSessions` 管理 manager 创建、profile 冲突、复用、诊断和出版社切换。每篇抓取结束后先在所属线程释放关联页面、manager 和 profile 锁，再清理 parse/session cache，最后关闭自有 transport。存在其他线程会话或正在关闭的 manager 时保留句柄并 fence 提交，等待 worker 收敛。`RuntimeContext` 的浏览器会话方法统一委托给该 `BrowserSessions` owner。成功、失败与协作取消共用关闭路径，详见 [浏览器 runtime](../browser-runtime.md)。
- 异步取消先设置 cooperative event 与 commit fence，再等待有界 grace；重复取消不会跳过等待。未调度、重复输入及已运行 child 都会幂等关闭。
- 正文 PDF 流式写入私有暂存文件。`PdfFetchResult.pdf_source` 和 `ProviderContent.body_source` 共享文件所有权，校验、哈希、身份核对、转换和原子归档直接读文件。显式访问 `pdf_bytes` 或 `body` 才会读取完整字节。最后一个消费者释放后清理暂存目录。文件来源不进入文章模型和历史归档，Markdown 缓存仍按内容哈希与转换版本复用。
- `RuntimeContext.asset_budget` 是同篇所有二进制资产的共享边界；默认单文件与累计字节数均无上限，原始图片不设像素上限，渲染与转换每图最多 64,000,000 像素，worker 还受 route cap 限制。HTTP 和浏览器响应在获取边界转换为提供只读映射的 `AssetFetchResponse`，诊断字段通过 `diagnostics` 写入，其 `AssetBinaryPayload` 显式持有内存字节或暂存路径、字节数和 reservation；原始转换资源与 timing 通过类型字段传递。attempt/resolution 共用资源所有权，失败回滚原始与转换资源，发布成功才 commit；对外资产字典保持原格式。具体资产候选与调度见 [provider 指南](../providers.md#资产调度与资源边界)。
- `ArtifactStore` / `DownloadPolicy` 管理 provider payload、Markdown、资产和诊断。所有 writer 使用目标 path lock、同目录唯一 staging、flush/fsync 与原子 replace。取消 fence 与最终 replace 在同一临界区线性化。`overwrite=false` 时相同字节幂等，不同字节冲突。显式 overwrite 允许原子替换。
- `artifact_mode=all` 下失败页面保留隐私清洗后的 HTML 与诊断 JSON，manifest 对其记录 size/hash；不自动保存原始失败 HTML 或截图。逐资产 timing 属于资产结果，请求墙钟由调用方观察。

`models.codec` 在模型往返时保留章节归属与署名关系。归档读取校验属于同一来源记录的正文、章节、对象清单或独立附件索引，再按对象表示验证文件。

## 端到端业务流程

```text
service facade
-> workflow.resolution
-> workflow.metadata (uses workflow.routing for route signals and probes)
-> workflow.fulltext
-> workflow.rendering
-> CLI / delivery
```

### 1. resolve

`resolve_paper()` 把 DOI / URL / 标题输入标准化成 `ResolvedQuery`，产出 `query_kind`、`doi`、`landing_url`、`provider_hint`、`candidates`、`title`。Python API structured `title` / `authors` / `year` 以结构化 request 进入 resolver：Crossref bibliographic search 只使用 title，authors 局部按完整姓名/首字母/仅姓氏给出 1.0/0.8/0.5 证据并一对一匹配，明确姓名冲突为零，公共去重 key 不变；year 消费候选 publication_dates 中明确发表年份并排除 created 后参与加权消歧。DOI cleanup 保留宽松输入清理后用 `idutils` 校验/规范化；标题候选用 token Jaccard + `rapidfuzz.fuzz.ratio` 评分，confidence threshold 和 ambiguity margin 控制。候选不够确定时保留 `candidates`，由上层返回 `ambiguous`，不猜测性继续抓取。

未知前缀 DOI 解析成功后，同一请求的正文、附件和全文探测复用 `CROSSREF_METADATA_KEY` 下按规范 DOI 保存的 Crossref 元数据。失败不写缓存。独立解析、注入客户端、不同请求环境和 NCBI 专用请求独立处理。

### 2. routing signal

路由优先级固定是 `domain > publisher > DOI fallback`，信号来源为 URL 域名、Crossref `landing_page_url`、Crossref `publisher`、DOI 前缀。`provider_hint` 表示最优提示，不是最终来源承诺。

### 3. metadata merge

workflow 按 catalog 能力取得 Crossref 与 provider metadata，再执行 primary / secondary
merge。事实源是 `paper_fetch.metadata.types.PRIMARY_SECONDARY_METADATA_MERGE_RULE`
和 `merge_primary_secondary_metadata()`：显式 blank primary scalar 阻止回填并输出
`None`，authors 使用 semantic author key 去重，keywords 按大小写无关文本去重，
`fulltext_links` 按 URL 去重，references 优先 DOI、否则 raw 文本去重。provider 内部
多层 enrichment 使用 `MetadataMergeRule` / `merge_metadata_layers()`，局部 DOI/author
规范化留在 adapter；arXiv 的摘要页补充 和有序作者规则见 [provider 主路径](../providers.md#3-provider-全文主路径)。

### 4. provider fulltext

`workflow.fulltext` 调用获选 provider 的主路径。provider 自管 HTML/XML/PDF/browser
顺序，共享 `_waterfall` 负责步骤、warnings、失败聚合与 trace，`ProviderClient.fetch_result`
负责 raw payload、资产、文章和 artifact 组装。共享浏览器实现位于
`providers.browser_workflow`，publisher 差异由 profile callback 与 provider adapter 承载。

浏览器就绪轮询将 provider 的正文选择器和探测脚本合并到每轮一次的页面求值中。共享层检查稳定性、截止时间和取消信号。附件控件的 URL 校验、点击后请求匹配、最终下载身份校验分开执行。正文与附件共用下载预算，重试合并后按来源顺序返回。

Springer 的原始获取和结果组装共用请求身份、落地页、HTML 资产和 PDF 回退处理。结果组装复用通过质量检查的 HTML 文章，在路线身份校验成功后同步完整 trace。最终身份校验仍在资产下载前执行。资产下载有结果、记录失败或内容被替换时重新组装文章。

Elsevier 官方 XML 的身份识别、正文组装、书目和图表关联复用请求内的 XML 来源与定位。可用性检查与组装的标题一致时复用评估结果。成功路线通过 `PreparedFetchResultPayload.provisional_article` 传递文章，并同步最终警告和 trace。若补得资产地址或下载结果使输入发生变化，沿用现有组装路径更新同一批对象。`providers._payloads.article_from_provider_payload` 供 PLOS、Frontiers、Copernicus 等路线合并元数据、初始化 trace 和警告，并组装章节、引用和资产。HTML/XML 正文以来源章节的语义片段为准，空列表保留来源的空结构。未请求下载时仍能按对象 ID 建立索引。PDF 转换器的 Markdown 原样传递。

PDF 获取层负责遍历候选、检查访问与身份、限制大小并管理超时。Springer 的候选和 Range 传输位于 `_springer_pdf`，IEEE 的包装页与 iframe 导航位于 `_ieee_pdf`。两者均沿用统一的 PDF 字节验收和转换入口。

路由顺序、配置和公开来源统一见 [Provider 能力矩阵](../providers.md#provider-能力矩阵)
与 [全文主路径](../providers.md#3-provider-全文主路径)。只有强 provider 身份证据支持的同篇正文付费墙才停止后续候选、重试、PDF 和资产请求；只有已取得的摘要/元数据可用于降级。Elsevier API `NOT_ENTITLED` 仅终止该 API 路线，网页确认无权限才终止全文 waterfall。

### 5. abstract-only / metadata-only fallback

official provider 不可用时，只返回其自管的摘要结果或进入统一 metadata fallback，
不尝试通用 HTML 正文抓取；`preferred_providers` 控制允许进入的全文 provider。
未命中 official provider 时仍可解析 DOI / Crossref metadata。
`allow_metadata_only_fallback=true` 允许降级，否则抛 `PaperFetchFailure`；
PDF 已取得但无法转成 Markdown 时保留 PDF 来源和允许保存的 artifact。

metadata fallback 的 `quality.has_fulltext=false`，结构化 trace 包含
`fallback:metadata_only`，public `source` 为 `metadata_only`；若 metadata 含摘要，
`content_kind` 可为 `abstract_only`。Crossref 仅作路由 signal 时不表示结果来自 Crossref；
作为元数据来源时 `ArticleModel.source` 可为 `crossref_meta`，降级 envelope 仍使用 `metadata_only`。
逐 provider 例外见
[回退语义](../providers.md#4-abstract-only--metadata-only-fallback)。

### 6. render / envelope / CLI 暴露

拿到最终 `ArticleModel` 后，workflow.rendering 构造 `FetchEnvelope`，对外结果含 `trace: list[TraceEvent]`。质量状态由 `Quality` 实例持有。有 article 时 `FetchEnvelope.quality` 与 `ArticleModel.quality` 引用同一实例，质量字段统一通过 quality 访问。随后 `ArtifactStore` 已处理 provider payload / HTML copy / asset 诊断。CLI adapter 决定是否写 Markdown、overwrite 和相对资源链接改写。delivery 管理逐篇 manifest、回执、章节和对象索引，并提供已交付结果的查找和续传。

## 数据契约与角色边界

`paper_fetch.models.schema` 定义核心数据模型与类型。构造、质量判断、Markdown 处理、章节、token 估算与渲染分别从 `models.builders`、`models.quality`、`models.markdown`、`models.sections`、`models.tokens` 和 `models.render` 导入。最终公式诊断在抓取结束后采集，`models.quality` 仅更新新增 fallback 对应的标记、警告和置信度。

直接构造文章时计算质量指标。使用构造器时，正文指标和来源诊断一起评估。读回文章时依据章节和文章级 `retained_source_sections_insufficient_body` 标记重判全文状态，保留记录中的置信度、正文指标、语义损失和提取版本。旧记录缺少该标记时按章节判断。

### `ResolvedQuery`

表达「输入被解析成什么论文候选」，为 routing 与 metadata 拉取提供标准化入口。不决定输出格式或正文抓取成功与否。

### `FetchStrategy`

`allow_metadata_only_fallback` 控制元数据回退，`preferred_providers` 限定来源，`asset_profile` 控制资产范围。Python 全文请求省略档位时读取 provider 的 `asset_default`。渲染依次采用显式渲染档位、显式抓取档位和文章 `source` 对应的默认档位。底层下载路由保留各自的 `asset_scope`。返回内容由 `modes` 决定。

### `FetchEnvelope`

固定返回形状的公开抓取结果。始终承载 doi、source、acquisition、quality、trace。按 modes 决定 article、markdown、metadata；完整 envelope 只序列化一份 quality、acquisition 和 trace，article 仅保存内容字段。独立 ArticleModel 仍包含自身完整质量与来源。无法从 provider 原点确认 acquisition 时保持 null，不做启发式补全。

`FetchEnvelope.to_dict()` 输出 JSON-safe 业务载荷供 CLI JSON 导出。失败时 `status` 是粗粒度状态，细粒度失败原因放在 `code` / `error_category`，HTTP 与限流细节放在 `http_status` / `retry_after_seconds`。

### `ArticleModel`

表达 provider 已转换好的正文、资产、references 和质量诊断，并统一负责最终 Markdown 渲染的 token budget、资产附录、references 输出和质量 warnings。重要边界：

- `to_ai_markdown()` 返回字符串。交付层在同一次渲染中取得截断状态，按当前预算生成警告，原文章可继续用其他预算渲染。
- `assets[*].render_state` 决定资产是否追加到尾部附录（`inline`/`suppressed` 不追加，`appendix` 可追加）；已确认来源的独立对象通过 `anchor_key` 关联下载与渲染，分别保留复用同一 URL 的来源对象。旧数据仍可按既有的路径等价关系识别内联图片。
- HTML/XML 文章组装先改写已下载资产链接，再规范图片块边界和短 alt；caption 不进入 `![alt]`。PDF 正文只允许改写实际导出资产路径，保留转换器原始 alt、顺序与文本，见 [PDF 转换边界](../extraction-rules.md#rule-pdf-conversion-boundary)。
- structured metadata 进 front matter 前解开 HTML entity，避免 `&amp;` 泄漏。
- `assets[*].download_tier` / `download_url` / `content_type` / `downloaded_bytes` / `width` / `height` 是下载诊断，不应被下游丢弃。
- `quality.semantic_losses.table_layout_degraded_count` 表示源表 span/列定义异常导致布局无法可靠验证；合法合并单元格成功展开只记录规范化 reason，`table_semantic_loss_count` 才表示语义内容丢失。

### `paper-fetch doctor`

在抓取前报告本地环境是否就绪。本地检查边界与各 provider check 名称以 [`../providers.md`](../providers.md#provider-status-local-boundary) 为准；IEEE 的 direct 路线与可选 `browser_fallback` 分开报告。

CLI `doctor` 通过 `paper_fetch.diagnostics.provider_status_payload()` 生成 JSON 报告中的 `provider_status` 字段。该函数根据 catalog 校验 provider/group/detail 筛选条件，随后只构建目标 provider 的静态状态。full 报告复用 `config.resolve_runtime_env()` 的来源元数据、`browser_preflight.static_browser_capabilities()` 的非 live 浏览器能力和 `image_tools.probe_image_conversion_backends()` 的本地可执行文件探测。compact 只保留路由字段。该层可以构造 transport 供 provider client 保持原接口，但禁止调用 transport、启动/连接浏览器或检查远端页面。

CLI live 预检入口复用 `paper_fetch.browser_preflight.run_browser_provider_preflight()`。抓取、认证和补图共享实际 profile 租约。

`doctor` 只检查静态配置与本地依赖。`browser-preflight` 实际访问样例页面并可更新原生 profile。`auth` 用于人工认证。

### `has_fulltext`

区分完整 fetch 验收与仅探测：`paper-fetch check` 复用 metadata/landing 信号，`paper-fetch fetch` 执行正文 waterfall。两者不要求逐案一致（见 [probe-semantics.md](probe-semantics.md)）。

## 输出与可观测性

- **`warnings`** 常见内容：abstract-only / metadata-only 降级、HTML / provider fallback 提示、资产部分下载失败、preview 资产可接受降级或不可接受 fallback、表格版式降级 / 语义丢失、公式 fallback / missing、token 截断。
- **`trace`** 使用结构化 TraceEvent，stage 包括 resolve、route、metadata、fulltext、fallback、download。
- **`token_estimate_breakdown`** 拆成 `abstract` / `body` / `refs`，帮 host 决定是否截断、哪段最占预算、是否改 metadata-only / summary-first。
- 历史正文通过显式 `lookup` 查找已验收且文件校验通过的交付。HTTP、解析和 PDF 转换缓存各自负责对应阶段。

## 扩展点：新增能力时应改哪一层

- **新增 provider**：主要改 `src/paper_fetch/providers/`，必要时更新 provider-specific extraction / metadata adapter；在固定定义清单声明静态配置，entry module 从定义组装并导出 `PROVIDER_BUNDLE`，不手工编辑 `provider_catalog.py`、`provider_rules.py`、`quality/html_signals.py` 或 `quality/html_availability.py`，也不把 provider 逻辑塞进 CLI / delivery。
- **新增 CLI 命令**：参数及文件回执落在 cli/delivery，抓取策略落在 service/workflow，批量复用 batch_runner 与 manifest。
- **新增渲染能力**：正文渲染或资产展示能力优先改 `src/paper_fetch/models/` 与 provider 到 `ArticleModel` 的转换，而不是让 CLI / delivery 自己拼装业务结果。

## 相关文档

- [`../../README.md`](../../README.md)
- [`../providers.md`](../providers.md)
- [`../deployment.md`](../deployment.md)
- [`probe-semantics.md`](probe-semantics.md)

CLI 全文回执 schema v3 与 manifest schema v7 独立版本化。完整 trace 在本地诊断与 manifest 中，正文从回执给出的文件路径读取。

公开日期直接使用 publication_dates，不保留 published 别名。日期和文献关系跨 provider、元数据合并、模型编解码、候选、文件命名及渲染传递；未知日期不推测，不自动跟抓关联 DOI。

浏览器资源以解析后的实际 profile 路径协调，跨进程使用文件锁。ExecutionSlots 让排队者释放批内执行名额；profile 租约覆盖 context 生命周期，预算在取得使用权后建立。HTTP 与 provider lane 限流保持独立。
