# 添加 Provider

新增 provider 以静态 `ProviderDefinition`、运行时 `ProviderBundle`、provider-local 行为测试和 golden fixture manifest 为事实源。用户可见能力与限制统一维护在 [`providers.md`](providers.md)。

## 访问与路由

确认 DOI/域名身份、公开或当前用户有权限的全文入口，以及需要的 fallback。需要人工登录或验证时使用现有认证入口；route 使用已核实的入口。

## Provider 实现

在 `providers._definitions.BUILTIN_PROVIDER_DEFINITIONS` 添加不可变的 `ProviderDefinition`，声明 `catalog`、HTML 规则名与别名和 noise profile。`catalog.name` 必须是小写 Python 标识符，加载器按名称导入 `providers/<name>.py`。将来源元组 `sources` 和有序路由 `routes` 写入 `ProviderSpec`。catalog 按元组下标生成从零开始的 `order`。优先复用适用的路由元组，特殊来源、主机和执行策略在对应路由显式声明。静态定义只依赖配置和契约类型。

provider 模块导出不可变的 `PROVIDER_BUNDLE`，直接传入 `definition.catalog`。加载时会检查实例身份和 HTML 规则是否与定义一致。`client_factory` 直接引用原 client 类或 typed callable，具体 HTML hooks、render policy 与浏览器行为留在实现中。

### Provider contract

`RawFulltextPayload.content` 必须是 `ProviderContent`，构造器负责检查。组装后返回的 `ProviderFetchResult.content` 允许为空。最终结果由统一 acceptance 判定。

HTML 容器按 provider 已确认的来源范围渲染，保留独立图注、列表和章节边界。按原始顺序将 `Section` 列表交给 `source_section_payload`，同时取得预览和分开的 `abstract_sections`、`body_sections`。若预览需要另带参考文献，可用 `source_section_diagnostics` 取得相同字段，再将完整章节及文献交给 `render_provider_preview`。XML 结构组装直接传 `body_sections`，保留各节的语言和来源选择器。

站点专用行为在适配器模块的私有策略子类中覆写，实例仍由 `ProviderBundle` 注册。各执行阶段见[浏览器运行时](browser-runtime.md)。

浏览器主文档由 `BrowserPagePolicy.document_hosts` 限定。共享跟踪器先核对最终 URL，`accepts_document(final_url, html, doi)` 再验证站点身份。PNAS 先发请求，再尝试正文页和页面 fetch。Wiley 等默认依次尝试正文页、页面 fetch 和请求。

route/source trace 必须来自真实 acquisition；失败应使用现有 `ProviderFailure` 和 reason code。不要在 provider 内复制全局 retry、cache、browser、asset、acceptance 或 Markdown 渲染状态机。

静态目录统一校验名称、来源、顺序、身份和规则键冲突。按需调用 `provider_bundle(name)` 加载并缓存实现，注册测试检查各工厂唯一性。直接引用 client 时从具体 provider 模块导入。`ProviderSpec` 只保存可描述的 catalog 事实，运行 callable 不进入 CLI provider catalog 或其它公开序列化 payload。

专属行为由提供方声明，共享流程负责应用策略。

- `ProviderDefinition` 的 `dedicated_landing_probe` 配合 `LandingProbeProvider.probe_landing()` 提供落地页标题和 PDF 地址。调度与会话缓存由 workflow 管理。
- `article_api` 限定官方全文 API 的主机和路径前缀。支持随文附件的来源在 `ProviderDefinition.targets` 声明 `("paper", "supplementary")`。全资产请求通过 `accepts_attached_supplementary(source)` 映射到提供方并检查该声明。
- `AvailabilityPolicy` 可提供落地页身份信号、已确认正文的适用条件和正文根节点空缺证据。共享层继续核对请求身份、访问证据和正文结构。
- `ProviderBundle.propagate_failure` 声明需立即上报的失败条件，`terminal_error_category` 声明需带上当前 trace 和 warnings 终止的错误类别。Provider 负责返回事实，`workflow.fulltext` 保持失败映射、内容优先级和 fallback 顺序。

访问受限、challenge、正文不足、非 PDF wrapper 和身份不匹配必须 fail closed。敏感 header、cookie、token、带签名 URL 和本地凭据路径不得写入 fixture、artifact 或诊断文本。

路由在 `ProviderRouteSpec` 声明独立的超时、并发、QPS 和 `transient_retries`。瞬时错误类别和限流预算由共享 HTTP 策略提供，详见[执行策略](architecture/overview.md)。

正文请求的 `HttpRequestPolicy.body_access_provider` 默认为 `None`，由既有请求策略编译器为 HTML/XML/PDF route 赋值；手写正文策略需显式设置。它在 HTTP 失败重试前启用访问检查，不从 cooldown 字符串推断 provider，资产及 metadata 请求保持默认。付费墙选择器与信号放在 provider 的 `AvailabilityPolicy`，检测只产生证据；受限结果由现有 provider 结果层组装。正文检测输入不变时复用检查，组装后新增 diagnostics 仍必须验证。

HTML 和 XML 正文沿 `body_sections` 向组装器提供有来源的章节。使用 `ObjectRegistry` 关联对象、引用、媒体表示与下载结果。渲染时按对象身份选择已交付路径或原始目标，并保留索引中的实际字节区间。仅为确有源锚的文内导航生成 `anchor` 和 `document_link`。预算裁剪后没有目标的生成链接仅显示原文字，原页链接保留其地址。

使用 Atypon 浏览器流程时，在本家 `PROVIDER_BUNDLE.browser_page_policy` 声明 `extract_source_markdown`，也可由客户端实现 `extract_markdown`。前者在原件登记后处理工作副本，来源链接及别名由 `extraction.html.object_links` 在清理前按实际目标核验。页面准备使用 `prepare_browser_page`。入口职责见[提取架构](architecture/overview.md)。

在已有的 provider 声明中配置浏览器和 PDF 行为，保持按需加载。

- `ProviderBrowserProfile` 中的 `blocked_resource_types` 和 `supplementary_index_wait_seconds` 分别指定资源阻断类型和附件索引等待时间。
- 用 `provider_html_rules(name)` 的 `.formula`、`.front_matter`、`.cleanup` 和 `.availability` 读取站点规则。固定页脚前缀使用 `COMMON_FRONT_MATTER_FOOTER_PREFIXES`。仅在本家原件有明确论文许可声明时，设置 `ProviderHtmlRules.license_scope` 指定许可链接的容器。正文声明与页面元数据冲突且前者优先时，用 `prefer_stated_license` 保留选择理由和双方来源。
- 按本家署名区域生成 `attribution`。Springer 的作者列表和 Atypon 的贡献者面板各自选定卡片与声明，再由 `linked_attribution` 按明确锚点和卡片归属绑定。浏览器文章组装优先使用其中的结构化作者，缺少作者时可将非空 `extracted_authors` 与原元数据去重合并。
- 页面另有原生详情区时，可由本家的 `BrowserPagePolicy.include_article_details` 在共用引文元数据读入后补录字段。回调接收文章元数据和原始 DOM。Wiley 在这里补入详情面板中的日期和关键词，未展开的占位不产生字段。Cambridge 按 `citation_keywords` 字段拆分成组的关键词，单数 `citation_keyword` 按原条目保留。
- 图例赋予颜色或下划线具体含义时，在工作副本上按所属图表或章节确认每一处标记。行内 `styled` 对象的 `u` 与 `double_underline` 分别表示单线和双线。仅有色的 `span` 与 `u` 存储六位十六进制 `color`，作用范围止于该对象的子项。共享组装和表格渲染使用同一套受限标签，不透传页面 CSS。旧对象无颜色字段时读回与显示不变。正文、题注、单元格和索引区间须在模型序列化往返后按原件核对。
- `BrowserPagePolicy.body_selectors` 声明正文容器。可选的 `body_probe` 在同一轮 DOM 求值中运行。页面准备回调接收 `page`、`timeout_ms` 与可选的 `cancel_check`。HTTP 状态复核与正文验收后的处理分别使用 `review_status` 和 `finish_http_review`。
- `BrowserAssetPolicy` 声明图片加载、预览标记和附件调度。附件回调按阶段匹配。IEEE 的 `accepts_control_alias` 只校验现有控件，AIP 的 `accepts_request_alias` 只校验点击后的请求。Science 和 PNAS 用 `download_filename` 同时验证 DOI 与文件名。浏览器操作留在页面所属线程。
- 同一索引内的文件控件可能重复。仅当本家能同时提供稳定文件 ID 和去除敏感值后的公开目标时，使用 `ProviderBundle.attachment_identity` 指明同一文件，保留各自的原始位置。IOP 的临时签名仅用于本次请求，普通查询参数仍参与比对。
- 在原始来源上登记材料入口。HTML 可由 `ProviderBundle.attachment_role` 识别入口，`attachment_alias` 关联有等价证据的引用与文件控件，`material_fields` 提供同一条目的说明。XML 使用 `xml_attachments`，JATS 站点显式复用通用标签。JSON 接口使用 `json_attachments`，由本家按响应结构登记原始位置。IEEE 的每条多媒体记录保留自己的 JSON 指针，缺地址时仍登记。需要额外页面、XML 身份或特定 DOM 输入的来源保留各自的发现步骤。Elsevier 附件索引优先从 `coredata` 读取身份，也接受根直属 DOI。参考文献 DOI 不参与验证。缺少身份时沿用落地页回退，明确冲突时立即停止。
- 浏览器正文可在 `BrowserPagePolicy.prepare_article_links` 处理本家显式别名，并通过 `extract_source_markdown` 交给本家提取器。在确认的区域声明对象，`DocumentSources.ordered_asset_rows()` 从注册表按来源顺序投影供获取使用。请求和预算只影响取件与可见内容。组装保留同一 `ObjectRegistry` 的对象 ID，分别核验不同对象共用文件与同一对象的多种表示。
- 排版表先由本家识别和归一化，数据表继续按物理行、单元与跨度读取。arXiv 的 LaTeXML 公式排版表在工作副本声明 `data-paper-fetch-layout="equation"`，由本家 `ProviderBundle.html_equation` 处理行组、空位与式号。共享读取器只组装已确认的片段，无需根据站点类名推断表格类型。
- 直接 HTTP 获取 PDF 时用 `PdfRequestContext.for_http` 传递身份和运行时预算。浏览器路线的 `browser_pdf_mode` 默认是 `auto`。`browser` 跳过预热和引导页，`seeded_browser` 在没有 Cookie 时保留引导页。两种模式均禁用 HTTP 回退。站点特有的候选解析、导航、下载和失败字段由客户端或 bundle 回调实现。

`ProviderClient.fetch_result()` 委托唯一组装函数，扩展现有 hooks 即可。在 `fetch_raw_fulltext()` 中组织具体路线。多路线通过 `run_provider_waterfall()` 按顺序执行 `WaterfallStep.run(state)`。需要逐路线校验身份时传入 client、DOI 与 metadata。HTML 正文可用性直接调用 `assess_html_fulltext_availability()`。下载中间状态使用 `AssetFetchResponse` / `AssetBinaryPayload`，只有公开资产和诊断扩展保持字典。

## 附件和媒体的来源一致性

- 在 `ProviderClient.supplementary_index` 中选择独立入口，随文使用 `attached_materials`。普通页面复用已有 HTML 登记与身份核对。专有子页由 `restore_material_controls` 恢复，接口返回的文件映射由 `resolve_retained_materials` 绑定。离线入口只使用已保存的原件。
- 正式材料区有文件但缺少有效地址时，用 `ProviderBundle.unavailable_material` 识别具体控件，配合 `material_fields` 保留文件名与同一行的说明。核对索引、下载、随文和离线结果，并用没有文件控件的页面验证零项判定。多份来源中的同一文件须有对象、地址及上下文证据，原位置均须保留。
- 共享图注和公式组件保留跨模板规则。特殊媒体地址和重定向由对应 Provider 的 `BrowserAssetPolicy` 核对。需要重放内嵌或源码图形时在 `retained_graphics` 指定本家校验函数，仍须核对文件证据。
- 对多条同类型路线，分别验证证据、获取记录及快照的正向匹配和双向错绑。用实际 CLI 检查诊断写入、回执和断网重建。单独组装模型不能补出 CLI 的解析和终态事件。

## 独立核验

先按 DOI 隔离未用于设计的真实原件。同篇的不同获取路线、版本和子文档在同一组。核查正式入口、组装、模型往返、最终文件与 UTF-8 区间，按原件取得预期。发现新问题后将该篇转作开发回归，独立核对另选新论文。原件不足时分别列明核实范围和缺口。

生产将来源、处置、已知损失和文件核验交给 `evaluate_fetch_acceptance()`。测试侧的 `tests/support/verification/` 独立读取原件与成品。保留有证据的诊断，不能将测试中的模板覆盖分数作为交付条件。详见[内容保真架构](architecture/overview.md#来源保真与独立验证)。

## 行为测试

最小片段与边界 mock 放在 `tests/unit/test_<provider>_provider.py`，真实进程和浏览器契约放在 `tests/integration/`，整篇内容回放放在 `tests/golden/`。至少覆盖：

- bundle 导出、身份和 route；
- 主全文路径与必要 fallback；
- HTML/XML 正文结构及适用的 figure/table/formula/supplementary/reference；
- challenge、非全文 wrapper、身份不匹配等 fail-closed 边界。

PDF 测试仅覆盖获取、身份/完整性、来源、落盘与转换输出透传，不新增排版或内容修复
验收目标；见 [PDF 转换边界](extraction-rules.md#rule-pdf-conversion-boundary)。

## 来源回放

普通 HTML 继承 `ProviderClient.replay_source`。特殊主件或 XML 路线在本家实现该方法，使用已验证的字节和原提取入口。通过 `ProviderBundle.snapshot_parameters`、`snapshot_response`、`plain_text_source`、`required_resources` 和 `optional_page_prefix` 声明实际所需的参数、配对响应和子件。注册 `capture_document` 的浏览器路线才能在通用回放时恢复导航响应。来源登记与附件发现分开，分别验证仅正文、材料索引和缺件结果。

自有图片来源和额外主机在 `ProviderDefinition.image_sources` 与 `image_hosts` 中登记。用本家的 `BrowserAssetPolicy` 核对来源绑定、文件摘要、地址及查看页冲突。不要在通用审计或离线入口按出版社名称分支。

浏览器页面如需保留动态内容，由本家的 `BrowserPagePolicy.public_article_fields(root, source_url)` 从原始 DOM 选出与本文控件对应的公开字段，返回按 JSON 文件名分组的数据。只保留重放所需的片段及关联标识。内嵌 HTML 先按 HTML 脱敏，再由快照统一检查 JSON。主件继续移除脚本，不保存页面状态。绑定前核对本次生成的字段，归档与读回沿用现有成员摘要。

在线和离线均在登记原始主件后调用 `register_article_inputs(inputs)` 核实子件与主件的关系。需要把已存片段还原到工作副本时，离线才调用 `replay_article_html(inputs, html)`，再交给同一提取器。旧快照缺少对应字段时只处理实际留存内容，明确缺失的部分保留诊断。

将脱敏后的真实响应放入 `tests/fixtures/golden_criteria/<fixture-id>/`，并只在 `tests/fixtures/golden_criteria/manifest.json` 登记 fixture 身份、用途、输入和预期结果。默认不覆盖现有 fixture；检查响应中没有 token、cookie、签名 URL 或本地路径。

## 验证与文档

运行受影响 provider、bundle/catalog 及对应 golden 回放测试。测试分层与命令统一见
[测试说明](../tests/README.md)；发布时的完整验证见[发布前检查](deployment.md#release-checklist)。

能力、配置或限制发生用户可见变化时更新 [`providers.md`](providers.md)。

真实 publisher live smoke 只在具备合法访问条件时显式运行，不能替代 committed fixture regression。完成条件是 runtime bundle、provider-local 行为、代表性 golden replay 和必要用户文档一致。
