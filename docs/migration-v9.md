# 迁移到 9.0.0

这些接口变更面向 9.0.0，当前项目发行版本仍为 8.5.8。旧参数已移除，没有隐藏别名。

## 命令行与调用方

将 `--preset cacheable_read` 和 Python `PresetName` 中的同名值改为 `archive`。两个抓取预设对应下表五种任务用法，默认预设为 `temporary_read`。显式选项优先，默认持久目录由 `PAPER_FETCH_DOWNLOAD_DIR` 或用户数据目录决定。

| 任务 | 命令 |
| --- | --- |
| 临时阅读 | `paper-fetch fetch --query DOI` |
| 持久目录阅读 | `paper-fetch fetch --preset archive --query DOI` |
| 单篇归档 | `paper-fetch fetch --preset archive --query DOI --output-dir DIR` |
| 批量可用性探测 | `paper-fetch check --query-file PATH` |
| 批量归档 | `paper-fetch fetch --preset archive --query-file PATH --output-dir DIR` |

| 旧接口 | 迁移方式 |
| --- | --- |
| `TraceEvent.span_id`、`trace_event(span_id=…)` | 用 `attempt_id` 关联同一次尝试，`attempt` 表示序号 |
| `parent_span_id` | 移除该参数及依赖它的父子关系推断 |
| `ProviderContent.suggested_filename` 和构造函数同名参数 | 由 `ArtifactStore` 决定最终文件名，读取交付路径。PDF 临时文件和浏览器下载仍可使用来源文件名 |
| `SupportsControlStdin`、`FetchAssetsCommand.control_stdin` | 认证函数接收布尔值，控制输入由 fetch 选项提供 |
| HTML 行内渲染的 `text_style` | 使用来源标签表达粗体、斜体、上下标，`render_text_styles` 仍控制强调样式 |
| `matrix --version VERSION`、`release_matrix(version)` | 用 `matrix`、`release_matrix()`。POSIX 子集用 `--posix` 或 `posix=True`。保留 tag 校验和 `prepare-stable --version VERSION` |
| 直接运行测试模块 | 用 `PYTHONPATH=src .venv/bin/python -m pytest tests/unit/test_manifest.py -q`，也可追加 `::类名::方法名` 或 `::函数名` |

## 归档与外部消费者

先按顶层 `schema_version` 选择 `paper_fetch.resources.manifest` 中的 `manifest-record-v3.schema.json` 或 `manifest-record-v4.schema.json`。逐篇 manifest、批量 JSONL、历史回退的 `attempt.json` 和续跑产生的新记录均写 v4。内嵌验收报告仍为 v3，标准输出回执仍为 v2。提取修订号从 45 升至 46。

Python 读取方统一调用 `paper_fetch.manifest.parse_manifest_record(payload)`。合法 v3 在内存中转换为 v4，保留请求、指纹、run/record ID、来源和产物快照。每条 trace 优先使用已有的 `attempt_id`，缺失或为空值 null 时取 `span_id`，丢弃 `parent_span_id`。路由、状态、耗时和错误诊断仍可读取。历史 ArticleModel 和 FetchEnvelope 的 trace 同样处理。缺版本、未知版本、请求指纹错误和派生字段矛盾仍会被拒绝。

`lookup`、`--resume-run`、`--reuse-existing`、附件续传 `--reuse-manifest` 和 `fetch-assets --manifest` 可直接使用符合原有复用条件的 v3 记录。读取不会改写旧文件。身份、版本、请求匹配、文件归属和字节校验仍按各自入口执行。

普通和 Springer 附件清单统一从 `envelope.supplementary` 读取。空清单与未发现清单有不同含义。嵌套 `article` 仅保存内容，质量、获取来源、追踪和诊断从外层读取。独立 ArticleModel 仍完整序列化。作者比较键保留 Unicode 字母和数字，非拉丁姓名现在可出现在元数据和身份匹配中。

## 浏览器适配器

在站点模块内继承 `BrowserPagePolicy` 或 `BrowserAssetPolicy`，覆写下表中的方法，将子类实例交给原有 `ProviderBundle`。共享层继续管理导航、超时、取消、访问控制、主文档归属和快照。

| 站点 | 已删除的构造字段 | 适配器执行阶段 |
| --- | --- | --- |
| Wiley | `abstract_fingerprint`、`readiness_doi` | `readiness_probe` 直接接收请求 DOI 和响应 URL， 为每次等待创建连续稳定判定 |
| Wiley | `complete_article` | `finish_body` 补全正文，超时可使用此前快照 |
| Wiley | `review_http_status` | `review_status` 预审，保留 `finish_http_review` 终审和 `record_failure` 诊断 |
| Wiley | `supplement_failure_prefix`、`retry_supplementary`、`annotate_downloads`、`mark_downloads` | 类常量 `click_failure_prefix`、`retry_for`、`annotate_preview`，附件范围返回 None 禁止重试 |
| IEEE | `summarize_page`、`control_matches`、`retry_policy` | `summarize` 与 `missing_title` 控制页面摘要，`accepts_control_alias` 校验控件，`retry_for` 使用精确资产键 |
| PNAS | `empty_request`、`readiness_per_candidate`、`image_request_first` | `route_blocker` 阻断并统计侧栏请求，`readiness_deadline` 按候选分配等待时间，`image_payload` 先发请求 |
| AIP | `request_matches` | `accepts_request_alias` 判断点击后的请求归属 |
| Elsevier | `document_matches` | `accepts_document` 核验 DOI，共享层检查主机、最终 URL 和已完成请求 |

IEEE 的 `direct_landing` 由 HttpTransport 使用 90 秒超时，最多跟随 8 次重定向，瞬时失败最多重试 2 次，429 不重试。Oxford 保留手动跳转和 240 秒超时。

## 内部接口迁移

| 已移除或收窄的接口 | 9.0 调用方式 |
| --- | --- |
| `_preview_asset_accepted`、`_optional_int`、`_coerce_cached_int` | 使用 `quality.assets.preview_asset_is_accepted` 和 `models.quality.coerce_asset_integer`，零值读回为零 |
| `complete_extraction` | 资产清单用 `reuse_asset_inventory`。浏览器工作流以 `extracted_authors` 列表表示作者已提取，缺字段或 `None` 时回退 |
| `_route_acceptance_satisfied` 的包级转发 | 使用 `evaluate_fetch_acceptance()`，分别读取 `provenance` 和 `asset`。资产路由的 `validated_asset` 仍为目录标签 |
| `formula_rules_for_provider`、`asset_rules_for_provider`、`front_matter_rules_for_profile` 及单字段函数 | 从 `provider_html_rules(name)` 读取 `.formula`、`.assets`、`.front_matter`。固定页脚使用 `COMMON_FRONT_MATTER_FOOTER_PREFIXES`，移除未使用的 `FIGURE_POWERPOINT_SLIDE_LABEL` |
| `xml_article_from_payload` | XML 和 PDF 回退均调用 `providers._payloads.article_from_provider_payload` |
| `ArchiveIndex.committed()`、回执构建的 `archive_index` 参数 | 写入后直接调用 `candidates()`，由查询发现文件变化 |
| `stable_input_names`、`stable_input_mapping`、`stable_asset_names`、`target_evidence_names` | 用 `stable_input_paths(version)` 获取相对输入路径，公开名称使用 `installer_asset_names()` |

ACS 正文提取的 `extracted_assets` 供组装、下载和图片索引复用。显式空列表表示提取已完成，缺字段的旧数据仍可按原路径发现资产。已提取的空作者列表也会跳过同页重复提取。

## 已归档证据和分段阅读

要复核已有引用，使用 `paper-fetch lookup --doi DOI --manifest PATH [--verify-assets]`。传标准逐篇 manifest，不能混用目录或批量查询。按 `lookup.fulltext_verified` 判断该快照能否阅读，按 `target_satisfied` 判断原请求是否满足。可选的 `lookup.assets` 单独报告文件核验结果。指定记录失败时不自动替换。

以下字段均为增量字段，读取旧归档时允许缺省。无需重写历史文件。

- `sections.json` v1 新增 `total_lines`、`total_bytes`，各节新增 `start_byte`、`end_byte`、`subtree_end_byte`。UTF-8 字节从 0 起算，结束位置不含在内。旧索引沿用从 1 开始、两端包含的行号。
- 核对 manifest 中诊断文件的大小和 SHA-256，再读 `diagnostics.supplementary_inventory`。按发现状态和各项文件证据验收。旧版仍可读 `supplementary_files` 和 Markdown 清单，缺少证据时保留未知状态。
- `fetch-assets` 详细结果和 v1 紧凑回执在成功项增加 `size`、`sha256`。从 manifest 选图时，顶层增加 `source_manifest_path` 和 `image_index_sha256`。历史结果缺少哈希时不能据此确认文件未变。
