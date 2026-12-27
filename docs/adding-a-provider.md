# 添加 Provider

新增 provider 以静态 `ProviderDefinition`、运行时 `ProviderBundle`、provider-local 行为测试和 golden fixture manifest 为事实源。用户可见能力与限制统一维护在 [`providers.md`](providers.md)。

## 访问与路由

确认 DOI/域名身份、公开或当前用户有权限的全文入口，以及需要的 fallback。需要人工登录或验证时使用现有认证入口；route 使用已核实的入口。

## Provider 实现

在 `providers._definitions.BUILTIN_PROVIDER_DEFINITIONS` 添加不可变的 `ProviderDefinition`，声明 `catalog`、HTML 规则名与别名和 noise profile。`catalog.name` 必须是小写 Python 标识符，加载器按名称导入 `providers/<name>.py`。将来源元组 `sources` 和有序路由 `routes` 写入 `ProviderSpec`。catalog 按元组下标生成从零开始的 `order`。优先复用适用的路由元组，特殊来源、主机和执行策略在对应路由显式声明。静态定义只依赖配置和契约类型。

provider 模块导出不可变的 `PROVIDER_BUNDLE`，直接传入 `definition.catalog`。加载时会检查实例身份和 HTML 规则是否与定义一致。`client_factory` 直接引用原 client 类或 typed callable，具体 HTML hooks、render policy 与浏览器行为留在实现中。

### Provider contract

`RawFulltextPayload.content` 必须是 `ProviderContent`，构造器负责检查。组装后返回的 `ProviderFetchResult.content` 允许为空。最终结果由统一 acceptance 判定。

HTML 容器按 provider 已确认的来源范围渲染，保留独立图注、列表和章节边界。只需 Markdown 时调用 `source_section_markdown`。已有正文 Section 列表时可直接传给 `source_section_diagnostics`，需要完整字典时用 `source_section_payload`。XML 结构组装直接传 `body_sections`，保留各节的语言和来源选择器。

站点专用行为在适配器模块的私有策略子类中覆写，实例仍由 `ProviderBundle` 注册。各执行阶段见[迁移表](migration-v9.md)。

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

有 `body_sections` 的非 PDF 正文由 `rewrite_markdown_asset_blocks` 统一处理章节中的图片链接。没有来源章节时，builder 默认使用通用匹配，也可调用 `ProviderRenderPolicy.rewrite_asset_links(markdown_text, assets, doi)`。在这条路径上，PLOS 以论文 DOI 和对象 ID 绑定本地路径或官方远程 URL，MDPI 在通用链接改写后标记正文内已有的图片。该回调不进入公开序列化结果。

使用 Atypon 浏览器流程的 provider 在自己的 `PROVIDER_BUNDLE.browser_page_policy` 中声明 `extract_source_markdown`，也可在客户端实现 `extract_markdown`。客户端的 `extract_asset_html_scopes` 绑定共享选区函数，显式传入本站的 `select_scopes` 和可选的 `refine`。区域内资产提取仍由 `BrowserPagePolicy.scoped_asset_extractor` 负责。容器修正回调接收候选节点和实时评分函数 `score_key(node)`，后者按当前策略返回 `(completeness, score)`。页面准备使用 `prepare_browser_page`。只注册本站需要的回调。来源对象链接统一由 `extraction.html.object_links` 在原 DOM 清理前核验 ID 和别名，不伪造 Markdown 本地锚点。调用阶段及 owner 见 [提取架构](architecture/overview.md)。

在已有的 provider 声明中配置浏览器和 PDF 行为，保持按需加载。

- `ProviderBrowserProfile` 中的 `blocked_resource_types` 和 `supplementary_index_wait_seconds` 分别指定资源阻断类型和附件索引等待时间。
- 用 `provider_html_rules(name)` 的 `.formula`、`.assets`、`.front_matter` 读取站点规则。固定页脚前缀使用 `COMMON_FRONT_MATTER_FOOTER_PREFIXES`。
- 浏览器工作流将 `extracted_authors` 列表视为已提取，空列表也生效。缺字段或值为 `None` 时才调用作者回退提取器。ACS 用 `reuse_asset_inventory` 复用资产清单，两者互相独立。Springer 独立流程仍允许从占位空列表回退。
- `BrowserPagePolicy.body_selectors` 声明正文容器。可选的 `body_probe` 在同一轮 DOM 求值中运行。页面准备回调接收 `page`、`timeout_ms` 与可选的 `cancel_check`。HTTP 状态复核与正文验收后的处理分别使用 `review_status` 和 `finish_http_review`。
- `BrowserAssetPolicy` 声明图片加载、预览标记和附件调度。附件回调按阶段匹配。IEEE 的 `accepts_control_alias` 只校验现有控件，AIP 的 `accepts_request_alias` 只校验点击后的请求。Science 和 PNAS 用 `download_filename` 同时验证 DOI 与文件名。浏览器操作留在页面所属线程。
- 只需 HTML 和来源 URL 的附件提取器使用 `AssetExtractor` 签名，作为静态方法挂在 client 的 `supplementary_extractor` 上。需要额外页面、XML 身份或特定 DOM 输入的来源保留独立发现步骤。Elsevier 附件索引优先读取 `coredata`，也接受根直属 DOI。参考文献 DOI 不参与验证。缺少身份时沿用落地页回退，明确冲突时立即停止。
- 需要整页提取资产时，客户端提供 `page_asset_extractor`。生成图片索引和下载资产都优先使用它，未配置时按区域提取。显式传入的下载清单优先，包括空清单。通用组装调用 `extraction.html.assets.extract_scoped_html_assets`，带 `source_order` 的图片和公式按来源顺序合并。附件选区传入空字符串表示无附件，省略时使用正文范围。文章组装的 `asset_rescan` 默认是 `never`。`sections` 仅在有来源章节结构时允许重扫，`html` 也覆盖缺少章节的 HTML。
- 直接 HTTP 获取 PDF 时用 `PdfRequestContext.for_http` 传递身份和运行时预算。浏览器路线的 `browser_pdf_mode` 默认是 `auto`。`browser` 跳过预热和引导页，`seeded_browser` 在没有 Cookie 时保留引导页。两种模式均禁用 HTTP 回退。站点特有的候选解析、导航、下载和失败字段由客户端或 bundle 回调实现。

`ProviderClient.fetch_result()` 委托唯一组装函数，扩展现有 hooks 即可。在 `fetch_raw_fulltext()` 中组织具体路线。多路线通过 `run_provider_waterfall()` 按顺序执行 `WaterfallStep.run(state)`。需要逐路线校验身份时传入 client、DOI 与 metadata。HTML 正文可用性直接调用 `assess_html_fulltext_availability()`。下载中间状态使用 `AssetFetchResponse` / `AssetBinaryPayload`，只有公开资产和诊断扩展保持字典。

## 行为测试

最小片段与边界 mock 放在 `tests/unit/test_<provider>_provider.py`，真实进程和浏览器契约放在 `tests/integration/`，整篇内容回放放在 `tests/golden/`。至少覆盖：

- bundle 导出、身份和 route；
- 主全文路径与必要 fallback；
- HTML/XML 正文结构及适用的 figure/table/formula/supplementary/reference；
- challenge、非全文 wrapper、身份不匹配等 fail-closed 边界。

PDF 测试仅覆盖获取、身份/完整性、来源、落盘与转换输出透传，不新增排版或内容修复
验收目标；见 [PDF 转换边界](extraction-rules.md#rule-pdf-conversion-boundary)。

## 来源回放

将脱敏后的真实响应放入 `tests/fixtures/golden_criteria/<fixture-id>/`，并只在 `tests/fixtures/golden_criteria/manifest.json` 登记 fixture 身份、用途、输入和预期结果。默认不覆盖现有 fixture；检查响应中没有 token、cookie、签名 URL 或本地路径。

## 验证与文档

运行受影响 provider、bundle/catalog 及对应 golden 回放测试。测试分层与命令统一见
[测试说明](../tests/README.md)；发布时的完整验证见[发布前检查](deployment.md#release-checklist)。

能力、配置或限制发生用户可见变化时更新 [`providers.md`](providers.md)。

真实 publisher live smoke 只在具备合法访问条件时显式运行，不能替代 committed fixture regression。完成条件是 runtime bundle、provider-local 行为、代表性 golden replay 和必要用户文档一致。
