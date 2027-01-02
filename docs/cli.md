# CLI 使用说明

## 命令面

| 命令 | 用途 |
| --- | --- |
| fetch | 单篇或 query-file 批量抓取正文、归档或附件 |
| lookup | 按单个 DOI 或 DOI 文件查找指定项目中已有的验收全文 |
| resolve | 独立身份解析与消歧，支持单篇和批量 |
| check | 仅探测全文可用性，支持单篇和批量 |
| fetch-assets | 按 manifest 或 query 定向补图 |
| reextract | 校验已保存的来源快照并离线重提取正文 |
| doctor | 静态诊断 |
| browser-preflight | 实际浏览器预检 |
| auth | 人工认证并保存原生 profile |
| update | 更新官方安装 |

## 基本用法

```bash
paper-fetch fetch --progress text --query "10.1186/1471-2105-11-421"
paper-fetch fetch --query 10.5194/gmd-15-1875-2022 --output-dir ./papers
paper-fetch fetch 10.5194/gmd-15-1875-2022 --output-dir ./papers
paper-fetch fetch --query DOI --output - --format markdown
paper-fetch lookup --doi DOI --output-dir ./papers
paper-fetch resolve --query "paper title"
paper-fetch check --query-file queries.txt --batch-concurrency 4
```

单篇通用写法为 `paper-fetch fetch --query QUERY`。单个 DOI（含 SICI DOI）可省略 `--query`，放在 `fetch` 的选项前或后。URL、标题和其他查询仍须使用 `--query`。位置 DOI、`--query` 和 `--query-file` 三选一。省略子命令、重复查询参数或传入多个位置 DOI 均在抓取前退出 2。多篇用 `--query-file`。

标题解析先用 Crossref `query.bibliographic` 查询 5 条。没有唯一匹配时再用 `query.title` 查询最多 20 条，按规范化 DOI 去重并重新评分，仍有歧义时返回得分最高的 5 条。对于 `Wind increases leaf water use efficiency Schymanski 2016` 这样的输入，候选元数据须同时印证题名、作者姓氏和年份才能按结构化信息评分。分差不足时仍返回候选。

批量 `resolve` 和 `check` 的 `--batch-concurrency` 可设为 1–16，默认 4。

## 主输出

`fetch` 默认使用 `temporary_read`。阅读用 Markdown、逐篇 manifest、回执、章节和对象索引及诊断保存至独立系统临时目录。使用 `lookup` 查看已交付全文。目录在命令退出后保留，由用户或系统清理。显式 `--output-dir`、资产范围和格式优先。

单篇 `--output -` 在验收后按 `--format` 输出正文。显式文件 `--output` 保存正文并返回 JSON 回执。格式可选 `markdown`、`json` 或 `both`，三种格式均留下阅读用 Markdown。`--include-refs` 默认为 `all`，`--max-tokens` 默认为 `full_text`，可指定数值。未显式传入 `--output` 时，在输出目录生成安全命名的主文件。

保存 JSON 回执时直接重定向 stdout。`--output` 按 `--format` 导出论文，扩展名不会改变格式。向 `.json` 文件导出 Markdown 时，stderr 提示格式不匹配，`--progress jsonl` 下为 `warning` 事件。显式导出文件仍需遵循覆盖授权。另存到持久目录的 `--save-markdown` 副本若与显式导出路径不同，单独按下述归属规则更新。

```bash
paper-fetch fetch --query "$doi" --output-dir ./papers > receipt.json
paper-fetch fetch --query "$doi" --format json --output article.json > receipt.json
```

### 持久目录归档

指定 `--output-dir` 或使用 `archive` 预设时，单篇和批量正文默认先抓取。新结果为完整全文时直接交付。新结果降级、仅有摘要或元数据，或抓取失败时，同一目录中更高等级的历史全文可回退交付。同级采用本次结果，同级历史候选按原始获取时间排序。

历史候选需匹配已确认的 DOI、渲染预算、资产范围和附件操作。先核验版本、来源身份、提取修订、请求与交付证据，再按当前请求重评正文图片要求。HTML/XML 全文需有对应的来源与交付记录，且 `acceptance.fidelity.status=passed`，才可参与自动复用和历史回退。重评不能清除已知的提取损失。归档内正文、索引、诊断、主文件和本地资产必须通过大小与 SHA-256 校验。主文件被替换或必要文件缺失时跳过该候选。新请求需要来源快照时，还要核验可回放性。

写入同名主文件前，在目标文件锁内重读磁盘上的最新权属和等级。只有同 DOI 的历史 manifest 能证明文件归属且当前字节与记录一致时，才可按等级自动原子更新。手工改动、身份不明或校验失败的文件沿用冲突处理，显式 `--overwrite` 可授权覆盖。摘要或元数据遇到已有主文件时单独落盘。新抓的随文资产保存在本次逐篇结果目录，历史正文继续引用其原有资产。单篇显式 `--output` 导出本次抓取结果。

历史回退视为交付成功，退出 0。回执的正文、索引、验收与产物路径对应历史全文。v3 回执和 v7 manifest 的可选 `archive_fallback` 保存来源 manifest、run/record ID、原始获取时间、本次 `attempt.json` 的路径、本次内容状态和验收等级，以及结构化错误。通过 `attempt.json` 可定位本次抓取结果及诊断。

### 回执

回执沿用 `paper-fetch/receipt` 和 `schema_version=3`。顶层记录输入、身份、`status`、`target_satisfied`、`error`、`acceptance`、`content_kind`、来源、交付路径、裁剪和原因码。文件路径均为绝对路径。请求资产时，`acceptance.asset_summary` 分列 `requested`、`profile`、`discovered`、`local`、`full_size`、`accepted_preview`（合格预览）、`fallback_preview`（降级预览）、`failed`、`not_archived` 和 `issue_codes`，另有对象数、媒体义务和已归档文件数。

单篇、批量 stdout、落盘回执和 `lookup` 均从同一份最终 manifest 投影 `acceptance.fidelity`。v3 也用于历史回执，需检查实际字段及对应的 manifest 版本。

| 字段 | 含义 |
|---|---|
| `status` | `passed`、`degraded` 或 `not_applicable` |
| `scope` | HTML/XML 全文为 `fulltext`，独立附件为 `supplementary`，其他情况为 `not_applicable` |
| `issue_codes` | 保真检查发现的差异及未完成的核查 |
| `snapshot_status` | `not_requested`、`replayable`、`partial` 或 `unavailable` |

来源证据、实际获取记录和快照必须对应同一 Provider、具体路线和表示类型。IEEE 的 `rest_html` 和 `browser_html` 均产生 HTML，交叉绑定仍报告 `fidelity_evidence_incompatible`。快照与记录冲突时拒绝离线重建。

例如，HTML 全文中表格列映射未决时，正文目标可以满足且退出 0，同时 `acceptance.overall=degraded`。请求下载的随文附件缺失会使 `target_satisfied=false`。独立附件只检查来源、对象、交付和请求范围，全部通过时为 `passed`。PDF、仅摘要、仅元数据及没有取得全文的正文任务不评定 HTML/XML 全文保真。

使用 HTML/XML 全文做科研分析前，核验当前 manifest 和阅读文件，按回执确认 `target_satisfied=true`、`acceptance.has_fulltext=true`、`acceptance.overall=complete` 和 `acceptance.fidelity.status=passed`。同时确认 `truncated=false`，请求未排除下游需要的内容。需要离线复核时另查相关快照能力。

当主输出和 `--save-markdown` 指向同一份 Markdown 时，回执的 `output_paths` 只列一次该路径。manifest 保留 `primary_markdown` 和 `saved_markdown` 两项，供续跑校验。

当 `--max-tokens` 令一个或多个可见单元超出预算时，按完整单元裁剪。回执标记 `truncated=true` 和 `truncation_reason=max_tokens`，manifest 记录截断警告。`lookup` 和全文自动复用跳过这类记录。明确排除的参考文献和附件按请求范围记录，不计为预算裁剪。

Science 论文页已加载的 eLetters 和作者回复按页面顺序单独保存到 `body.md` 同目录的 `eletters.md`。文件写入成功时，回执包含 `eletters_path`，manifest 记录 `eletters` 产物。没有可提取的来信时不生成空文件。来信不进入正文、章节索引或附件统计，不影响全文验收。写入失败时可查看 `diagnostics.json` 中的 `diagnostics.eletters_error`。

未获得全文时，回执可包含按执行顺序排列的 `failure_details`，涵盖失败、仅摘要和仅元数据。每项只列出有证据的 `stage`、`provider`、`route`、`code`、`http_status`、`error_category`、`retryable` 和 `retry_after_seconds`。缺少 `retryable` 时可重试性未知。`empty_html_attempts` 和 `empty_pdf_attempts` 表示对应路线没有实际尝试。

`status` 表示任务生命周期，`fetch` 的 `target_satisfied` 与退出码共用目标满足判断。`error` 无异常时为 null，有异常时投影 status、reason、provider、route、stage、http_status、retryable 及可用的 code，并脱敏。顶层原因码包含去重后的资产验收 issue/failure codes。

完整 trace 和验收细节保存在 manifest 与诊断文件。完整正文落盘后，常规 `diagnostics.json` 保留 `body_path`、正文计数和验收信号。`--artifact-mode all` 同时保留脱敏后的 `body_metrics.text` 和 `body_metrics.abstract_text`。默认正文目标取得全文（包括降级全文）时退出 0。支持独立附件的来源使用 `--asset-profile all` 时，退出 0 还需要随文材料通过验收。仅摘要、元数据或失败退出 1，并保留结果。参数错误退出 2。Springer 的受限交付可在同一 Markdown 中包含已核实的公开段落或附录，此时 `acceptance.has_fulltext` 为 `false`。正文截断标记不表示本地 reader 已读取的范围。

正文抓取尝试后仍无法取得书目证据时，元数据回退路径返回 `error.status=no_result` 和 `error.error_category=bibliographic_identity_unverified`。输入中的 DOI 保留在 `identity.expected_doi`，`identity.status` 为 `unavailable`，`acquisition` 为 `null`。来源尝试保留在逐篇 manifest 的 `trace` 中。

按 `section_index_path` 打开 `sections.json` v3。用 `section_id` 和 `parent_id` 读取来源树。`content_ranges` 按阅读顺序列出全部直属片段，含子节之后的续段。整章按 `subtree_ranges` 遍历。只有连续区间提供对应的快捷字段。

`total_lines` 和 `total_bytes` 对应最终 `body.md`。按 UTF-8 字节读取 `[start_byte, end_byte)`，行号从 1 起算。`objects.json` v2 中每次出现都在 `occurrences` 内指定所属的 `artifact`。正文区间指向 `body.md`，独立附件或随文附件的索引行指向 `supplementary.md`。按 `role` 区分定义、引用、标题、注释和表体，并核对所属章节和对应的 `representation_id`、`part_id`。外部导出按各自目录生成链接，阅读文件区间仅适用于指明的文件。

## 单篇 manifest

每个输入在 `.paper-fetch-results/<run_id>/<index>/` 单独交付。正式发布前先冻结阅读文件、索引和导出，再核对文件摘要、请求范围、索引引用、字节区间边界与媒体绑定。实际字节及验收结论写入 manifest，最后原子写入 `receipt.json`。成功、失败和协作取消均有回执。文件与 stdout 使用同一份 v3 JSON。显式 `--output -` 时，回执仍落盘，stdout 交付所选格式的正文。`--manifest PATH` 可额外写指定文件。

建库以逐篇回执或最终批次 JSONL 为入口，依次按 DOI、已验证且唯一的规范 URL、manifest 路径识别记录，并保留实际获取状态。普通目录扫描排除 `.paper-fetch-results`，避免重复计入正文快照。

HTML/XML 正文与独立附件的提取修订号为 63。修订 62 及更早版本的派生成品不再用于常规读取、自动复用、历史回退或续跑。已核验的正文来源快照仍可用 `reextract` 重建，保留原获取时间和来源关联。新记录使用 `manifest-record-v7.schema.json`，内嵌验收报告为 v5。`request` 包含原始 query 与逻辑参数 `target`、`strategy`、`render`、`supplementary_operation` 和 `save_source_snapshot`。`request_fingerprint` 只覆盖这些内容。格式、模式和显式输出目标记录在 `delivery_binding`。`acquired_at` 是原始获取时间，`completed_at` 是本次记录完成时间。

完整的 `acceptance.fidelity` 还列出来源问题 `source_issue_codes` 与交付问题 `delivery_issue_codes`。两者合并、去重后得到 `issue_codes`。查看 `diagnostics.json` 的 `fidelity.source` 和 `fidelity.delivery` 可追踪已记录的诊断与来源位置。

`complete` 表示当前请求已满足、适用的必要检查已完成且没有已知损失或未决冲突。遇到未知包装时保留可读内容。仅因模板尚未登记不会降级。原文各段、逐格内容和对象全集由离线测试独立核对，运行时可能无法发现新模板中的静默遗漏。

适用保真核查时，`fidelity_binding` 将来源摘要、路线、提供方、修订和本次请求、验收报告、文件清单摘要绑定。读取时核对原有报告与实际文件。只有重提取等重新取得原件的操作会重新执行来源核查。单独更新文件哈希不能恢复保真结论。

归档内的 `output_artifacts`、对象索引和诊断文件以 `scope=archive` 标记相对 `output_dir` 的 POSIX 路径。外部导出标为 `scope=external`，仅供审计，移走后不影响内部阅读。Markdown 链接相对各自的文件目录。整体迁移时保留 `.paper-fetch-results` 及引用文件。磁盘回执保留生成时的绝对路径，`lookup` 按新根目录投影当前路径。

### 旧版调用与归档升级

将旧的 `--preset cacheable_read` 改为 `--preset archive`，默认仍为 `temporary_read`。按 `attempt_id` 关联一次尝试的追踪事件。读取 v3 回执时以 `target_satisfied` 判断请求是否满足，沿 `object_index_path` 读取 v2 对象索引，按 `media_id` 查找文件。旧的 `images.json` 不能替代对象索引。

普通读取要求 v7 清单。升级时保留旧目录，将带可信正文快照的 v5、v6 或旧修订 v7 清单逐篇写入新目录，再核对实际交付文件。

```bash
paper-fetch reextract --manifest "$old_manifest" --output-dir "$new_archive"
# new_manifest 取自重提取回执中的 manifest_path
paper-fetch lookup --doi "$doi" --manifest "$new_manifest" --verify-assets
```

旧媒体须在新提取结果中重新确认归属，并核对路径、大小、摘要和清晰度。若缺少主来源或无法验证其身份与摘要，需要重新抓取并启用 `--save-source-snapshot`。

## 保存来源与离线重提取

```bash
paper-fetch fetch --query "$doi" --output-dir ./papers --save-source-snapshot > receipt.json
# manifest_path 取自这次抓取的回执
paper-fetch reextract --manifest "$manifest_path" --output-dir ./papers
```

正文抓取默认不保存完整来源快照。`--preset archive` 和 `--asset-profile body|all` 也不会自动开启。`--save-source-snapshot` 单独启用快照，图片和附件仍按原设置下载。`--artifact-mode all` 已包含来源快照。成功保存后可从回执的 `source_snapshot_path` 查看 `source_snapshot/snapshot.json`。

快照只保存最终交付来源，含提取前的 `metadata.json`、主响应 `primary/article.*` 和已获得的命名附属响应 `subresources/`。浏览器来源的一级回放从准备完成的脱敏 DOM 开始，二级可再使用独立公式、表格等证据。快照清单中的 `replay_capabilities.body=false` 表示无法安全保存可供重提取的正文。必要文件缺失、被改动或不支持回放时，命令报错并退出 1。IOP 的独立附件页缺失只影响附件验收。

`reextract` 沿用原记录的渲染和资产要求，使用当前提取器，不联网、不启动浏览器。支持当前 manifest，另可只读恢复两类历史记录中通过校验的来源快照，即 manifest v5 搭配验收 v3、manifest v6 搭配验收 v4。旧派生正文、旧索引和旧验收不能直接供 `lookup`、续跑、自动复用或定向补件使用。

新快照保留论文关系 `metadata.relations` 中已有的类型 `kind` 和来源 `source`。离线重提取会把这两个字段写回 `objects.json`。旧快照若只保存了关联 DOI，重提取不会从 DOI 推断关系类型或来源。

离线重提取从快照重新发现附件和媒体，逐项核验已归档文件，保留未归档或来源缺失的问题。新结果使用独立 `run_id`，沿用 `acquired_at`，通过 `reextracted_from` 关联保存快照的原记录。主导出保存在新逐篇目录的 `output/` 中。即使提取降级或失败也保留本次记录，不触发历史回退，原快照和顶层主文件保持不变。

## 按 DOI 复用项目正文

```bash
paper-fetch lookup --doi DOI --output-dir ./papers --output-dir ./archive
paper-fetch lookup --query-file dois.txt --output-dir ./papers
paper-fetch lookup --doi DOI --manifest PATH
paper-fetch lookup --doi DOI --manifest PATH --verify-assets
```

`lookup (--doi DOI | --query-file PATH) --output-dir DIR [--output-dir DIR ...]` 只读扫描各指定目录的 `.paper-fetch-results` 下逐篇 v7 manifest。按身份和请求指纹核对未截断的全文、章节、对象、适用的附件清单及保真诊断，验证文件大小和 SHA-256。损坏、缺失或版本不兼容时继续检查下一条。

查询优先采用保真证据满足复用条件的记录，再按原始获取时间从新到旧选择。同一来源优先选取没有降低原等级的较高提取修订号，再按目录参数顺序和记录 ID 决定。没有更合格记录时，可返回通过文件核验的降级全文及其原始问题。历史回退和续跑不改变获取时间。命中返回 v3 `paper-fetch/receipt`。无版本 arXiv DOI 可匹配同编号的已验收版本，回执保留实际版本。显式 `vN` 必须精确匹配。

固定引用用 `--doi DOI --manifest PATH`，路径须为 `DIR/.paper-fetch-results/RUN/INDEX/manifest.json`。不能同时传 `--query-file` 或 `--output-dir`。仅核查指定记录及其引用的原始交付，支持续跑与历史回退。正文命中返回 v3 回执及 `lookup.fulltext_verified=true`，独立附件命中另列 `lookup.supplementary_verified`。不支持的版本返回 `unsupported_manifest_version`，核查失败返回 `verification_failed`，均退出 1，不换用其他记录。参数错误退出 2。

仅指定快照可加 `--verify-assets`。命中后 `lookup.assets` 按本地文件报告 `path` 和 `status`，包括 `verified`、`missing`、`corrupt`、`unverified`（缺少历史证据，未知路径时可仅有数量）。该检查不改变正文退出码和原 `target_satisfied`。只有发现记录的远程图不代表本地已有文件。

目录模式下，`lookup` 命中表示正文已核验，`target_satisfied` 仍按原请求的交付目标判断。仅在命中且该值为 `false` 时，回执增加 `lookup.fulltext_verified=true`。来源支持随文附件、资产范围为 `all` 且缺少附件验收记录时，另有 `lookup.target_reason=supplementary_evidence_missing`。已有附件失败记录时查看 `acceptance.asset_summary.supplementary`。查询不改写归档，也不放宽 `--reuse-existing` 或 `--resume-run` 的校验。

`not_found` 仅表示没有通过校验的记录。若指定目录下缺少 `.paper-fetch-results`，出现未命中时 stderr 对每个这样的目录提示一次，请将 `--output-dir` 指向该隐藏目录的直接上级。查询不递归搜索子目录。多个目录以有效命中为先。若全部未命中，`lookup.miss_reason` 按以下顺序取值。

1. `invalid_output_dir` 有目录未直接包含 `.paper-fetch-results`，先修正目录。
2. `verification_failed` 已有匹配记录，但身份、验收、正文或章节索引校验失败。
3. `no_record` 所有目录有效且没有匹配记录，可以补缺抓取。

重新抓取前先按 DOI 核对项目索引和本地文件。长期归档请保留 `.paper-fetch-results` 及关联文件。

单篇输出一个 JSON 对象。批量读取 UTF-8 文件中的 DOI，每行一个，跳过空行和 `#` 注释，按输入顺序输出 JSONL。`lookup --query-file` 各项的 `index` 始终为该 DOI 在查询文件中的行号，从 1 开始。无可用结果时返回 `status=not_found` 和 `doi`，批量中的无效 DOI 返回 `status=invalid_doi`。全部命中退出 0，任一项未命中或批量 DOI 无效退出 1，参数错误退出 2。

### 按当前请求补缺

```bash
paper-fetch fetch --query "$doi" --output-dir ./papers --reuse-existing > receipt.json
paper-fetch fetch --query-file dois.txt --output-dir ./papers --reuse-existing > receipts.jsonl
```

`--reuse-existing` 仅用于指定 `--output-dir` 的正文任务，与 `--output`、`--manifest`、`--resume-run` 互斥。批量请求统一扫描一次归档。对可直接识别 DOI 的输入，按当前请求重评未截断的历史全文。依次优先选择等级较高、获取较新、有效提取修订号较高的结果。命中后跳过联网，在新 manifest 和回执中写入本次验收，`resumed_from` 指向原始记录。未命中时按普通抓取流程执行。

例如，历史请求要求原图，但只有经过校验的本地预览图。相同渲染和资产范围下，普通请求和仅要求本地图片的请求可复用它。要求原图时，预览图和缺少明确 `full_size` 证据的旧图都不能通过。当前请求的严格条件决定复用资格，公式回退等既有损失保留。

对期刊映射已知的 MDPI 数字链接和 AMS 旧式文章或 PDF 链接，可直接从 URL 识别 DOI。同一批次中，同一 DOI 的链接和 DOI 输入共享一次抓取，每条输入各自生成回执和 manifest。

整篇未命中时，只有启用 `--reuse-existing`、请求正文图片并允许资产落盘，且 provider 确认需要下载资产后，才按本次图片清单查询历史图片。同目录的历史图须匹配 DOI 和版本、提供方、来源页面、图片身份和来源地址，并满足本次质量要求。核对索引、路径范围、大小和 SHA-256 后复制到新归档，仅下载缺项。仅因 `output_conflict` 失败的交付也可提供核验通过的图片。`objects.json` 中表示的 `evidence.reused_from` 指向来源 manifest、资产 ID 和文件摘要，`failures` 保留本次失败原因及可用的响应状态。

## 批量抓取

```bash
paper-fetch fetch --query-file dois.txt --output-dir ./papers \
  --stop-after-denials 2 --batch-summary ./summary.json
```

`--stop-after-denials N` 默认关闭。正文任务中同一出版社连续 N 个不同 DOI 明确遭遇访问拒绝或付费墙且未交付全文时，停止该出版社的后续派发。N 必须为正整数。正常的非拒绝结果重置计数，重复 DOI 不累计。在途任务、其他出版社、429 限流及认证机制保持原行为。未派发项为 `aborted`，原因码为 `provider_access_paused`，可用 `--resume-run` 恢复。

`--batch-summary PATH` 依据最终有序记录原子写入 JSON，不改变 stdout 和批量结果文件。输入按 `executed`、`reused`、`not_scheduled` 分组，`distinct_dois` 单列去重数。分别统计完整全文 `complete_fulltext`、降级全文 `degraded_fulltext`、摘要、元数据和不可用。资产完整性与 `target_satisfied` 各自计数，另按 `fidelity_status`、`snapshot_status` 分列各状态数量。拒绝、可重试传输错误、暂停和取消是独立标记，不能与全文计数相加。按 `repairs` 中的 `manifest_path` 和 `reasons` 定位需补缺的正文。

```bash
mkdir -p ./papers
batch_dir=$(mktemp -d ./papers/batch.XXXXXX)
paper-fetch fetch --query-file queries.txt --output-dir ./papers --batch-concurrency 4 \
  --batch-results "$batch_dir/batch-results.jsonl" > "$batch_dir/receipts.jsonl"
```

多篇用 `--query-file`，UTF-8 文本每行一个查询。`fetch --batch-concurrency` 可设为 1–16，默认 1。同一 provider 的并发篇数取批次设置与 provider 限额的较小值。该限额通常为 8 篇，含必需浏览器路线的 provider 和 Wiley 各限 1 篇。

按规范 DOI 去重抓取，每个输入有独立的 index、query 和 manifest。逐篇回执按完成顺序输出，最终汇总按输入顺序原子保存 schema-v7 记录。默认路径是 `<output-dir>/batch-results.<run_id>.jsonl`。可用 `--batch-results` 指定路径，已存在时需传入新路径或显式使用 `--overwrite`。有未满足目标的项时退出 1。批量入口使用输出目录和汇总路径，单篇的 `--output` 与 `--manifest` 仅适用于单篇。

每篇论文在所属线程关闭浏览器并释放 profile 锁。正文、辅助导航和随文资产共用本篇的会话及预算。下一篇启动自己的 context，并读取其出版社 profile 中保存的登录态。

用原查询文件、原输出目录和原抓取参数续跑一批。可按需调整并发和进度选项。

```bash
paper-fetch fetch --query-file queries.txt --output-dir ./papers --resume-run "$previous_run_id" \
  --batch-concurrency 4 --progress jsonl
```

续跑精确匹配原 `run_id`、输入 `index`、逻辑请求指纹和适用的交付选项。已达到目标且满足原请求资产要求的项，包括历史回退交付，需同时通过版本、保真资格及实际文件核查。其余项按持久目录归档规则重新抓取。续跑使用新 `run_id`，为复用项生成新回执和 manifest，用 `resumed_from` 记录旧 `run_id` 和 `record_id`。路径直接引用已校验的文件。

跨多个输出目录查找历史正文可在 `lookup --query-file` 中重复指定 `--output-dir`。

单篇、批量 stdout 和 `lookup` 的 v3 紧凑回执均从最终 manifest 的 `acceptance.content.semantic_losses` 投影两个计数。`acceptance.formula_fallback_count` 表示使用替代表达的公式数，`acceptance.formula_missing_count` 表示缺失公式数。可选的 `acceptance.formula_summary` 按文章内实际使用的公式对象统计。`native_image` 是已确认的原生图片数，`native_image_local` 是其中通过本地验收的数量，`conversion_fallback` 是结构化表达转换回退数，`unknown_image` 是来源无法确认的图片数。v7 manifest 的对应字段为 `acceptance.content.formula_summary`。查看公式图时，在 `object_index_path` 中按正文的 `occurrences` 选择已有 `object_id`。

验收报告保留全部转换计数。arXiv 的单个转换若有同次排版的等价证据，仍计入回退数，但该处不再触发公式降级。缺少证据、样式不符或依赖外部图形时继续降级。定向补件从对象索引读回出版方声明的规范预览资格，文件仍须通过本地审计。`fetch-assets` 独立输出文件，原清单的验收结果保持不变。

PLOS 图片从期刊站点重定向至其 Google Storage 或 R2 存储桶时，按 DOI、版本目录和完整图件编号核对归属。通过身份检查不会提高文件的清晰度等级。

请求 Frontiers 附件时，若仍有文件待解析且 XML 含可核对的图，客户端可补读一次尚未取得的官方文章页。正文单独提取不触发这次补读，离线重提取只用已存来源。

紧凑回执分别按 `target_satisfied` 和 `acceptance.has_fulltext` 统计目标满足数与全文数。最终 manifest 的全文字段是 `acceptance.content.has_fulltext`。

```bash
python3 - "$batch_dir/receipts.jsonl" "$batch_dir/batch-results.jsonl" <<'PY'
import json
import sys
from pathlib import Path

receipts, manifests = [
    [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines()]
    for path in sys.argv[1:]
]
print("target_satisfied", sum(r["target_satisfied"] is True for r in receipts), "/", len(receipts))
print("receipt fulltext", sum(r["acceptance"]["has_fulltext"] is True for r in receipts), "/", len(receipts))
print("manifest fulltext", sum(r["acceptance"]["content"]["has_fulltext"] is True for r in manifests), "/", len(manifests))
PY
```

## 两个抓取预设与五种任务用法

五种任务用法见[基本用法](#基本用法)，旧参数见[兼容性说明](#旧版调用与归档升级)。

- `temporary_read` 默认写入独立临时目录，正文图片按需下载。
- `archive` 将新结果写入持久目录，可显式选择 `body` 或 `all` 归档图片或材料。

独立 check 对应可读性分诊；query-file 与 archive 组合对应批量归档。预设只填未指定选项。

## 定向补取图片

### 固定快照核验与增量补缺

```bash
paper-fetch lookup --doi DOI --manifest PATH --verify-assets --evidence-dir ./repairs
paper-fetch fetch-assets --manifest PATH --missing --output-dir ./repairs
paper-fetch fetch-assets --manifest-list manifests.txt --missing --asset-profile all \
  --output-dir ./repairs --batch-summary ./repairs-summary.json
```

`lookup.asset_audit` 按 `figure`、`table`、`formula` 和 `supplementary` 分列发现数、验证通过、缺失、损坏、未核验和未请求项。可重复指定 `--evidence-dir`，只读取指定目录的补图回执及标准交付目录。图片需匹配 DOI、`source_identity`（原 `run_id`、`record_id`、`index` 和对象索引 SHA-256）、对象 ID、文件大小和哈希。`source_manifest_path` 仅供定位，带身份的补图回执可随主库和证据目录一起迁移。附件按论文、来源、发现清单与实际文件核对。发现冲突或证据不足时保留未知状态。原快照、原验收和 `lookup.assets` 的文件状态保持不变。

`--missing` 与定向选择器互斥，必须指定 `--output-dir`。默认继承原请求的下载意图、范围和清晰度要求。可用 `--asset-profile body` 明确补正文图片，或用 `all` 加上适用附件。仅下载缺失或损坏项，需要重新发现附件时只执行附件任务。自动核验输出目录内的历史交付，也接受 `--evidence-dir`。每次在 `.paper-fetch-repairs/<run_id>/<index>/` 独立交付，已满足目标的快照不会再次下载。

单篇返回 JSON。批量清单每行一个 manifest 路径，按顺序输出 JSONL。回执包含 `before`、`after`、剩余问题及失败原因。可用 `--batch-summary` 输出同口径的统计。所有补缺目标满足时退出 0，失败、部分完成或无法确认时退出 1，参数错误退出 2。

### 按对象选择

```bash
paper-fetch fetch-assets --compact --manifest /absolute/path/manifest.json \
  --asset-id img_first --asset-id img_second
paper-fetch fetch-assets --manifest /absolute/path/manifest.json --kind formula
paper-fetch fetch-assets --query DOI --asset-url https://example.org/figure.png
```

AMS 用 `fetch-assets --query` 时通过元数据定位官方 HTTPS 页面，在已授权浏览器中验证论文身份后发现图片。已有本地索引可直接用 `--manifest`。该模式只按索引选择图片，即使索引不完整或选择器未命中也不会重读正文。详细结果中的 `discovery_complete` 沿用索引记录，缺少该字段时为 `false`。

`--manifest` 与 `--query` 互斥。`--asset-id`、`--asset-url` 可重复，或使用 `--kind {formula,figure,table}`，三种选择器互斥。每个独立来源对象都有自己的稳定 ID，按论文身份、资产类型和来源键生成。同一 URL 可以对应多幅图。`--asset-id` 单选该对象，`--asset-url` 按来源顺序返回全部匹配对象，各项保留自己的图注、正文位置和下载结果。`fetch-assets` 从 v7 manifest 恢复论文身份和已有对象索引，并按对象 ID 和选中的表示核对图像。读取前校验索引归属、大小与 SHA-256，复用本地图片还需校验文件证据。一次选择多图时，先复用本地文件，再将同篇缺图交给出版社下载器批量处理。默认文件保存在本次调用的系统临时目录，进程退出后仍可访问。用 `--output-dir` 指定存放位置。

使用 `object_index_path` 打开 `objects.json`。将 `object_id` 传给 `--asset-id`。选择父图表时展开面板或表内图，纯文本表返回 `no_binary_required`。每个对象的 `representations` 记录来源、清晰度和媒体绑定。实际文件从 `media_files` 按 `media_id` 读取。

默认 stdout 返回详细 JSON。`--compact` 输出一行 JSON，包含 `schema_version=2`、`contract=paper-fetch/asset-receipt`、`doi`、总体 `status`、逐项 `results` 和 `details_path`。成功项包含 `status=ok`、`asset_id` 和绝对 `path`。详细和紧凑结果均按最终交付文件记录成功项的 `size` 和 `sha256`，包括本地复用。manifest 模式还返回 `source_manifest_path` 与实际读取的 `object_index_sha256`，可与原 manifest 的对象索引摘要对照。失败项包含 `status=failed`、`asset_id` 或未匹配的 `selector`，以及 `reason`。总体结果为 `ok`、`partial` 或 `error`。命令级错误使用相应的错误状态和简短、脱敏的 `reason`，且 `results` 为空。无法确定 DOI 时 `doi` 为 `null`。

使用 `--manifest PATH --compact` 时，若成功项有 `body_positions`，其回执还提供 `kind` 和去重、升序的 `lines`。紧凑模式每次调用原子保存一份独立的脱敏明细，保留完整 `body_positions`、图注和逐项诊断。`details_path` 为明细的绝对路径，跟随 `--output-dir` 或本次保留的临时目录。明细写入失败时，`details_path` 为 `null`，stderr 给出简短提示，回执仍包含实际文件路径和下载结果。

全部成功退出 0，部分成功或失败退出 1，参数错误退出 2。按 `--kind`、`--asset-id` 或 `--asset-url` 选择时，未命中的选择器会返回 `asset_not_found`。如果没有任何匹配项，整体状态为 `error`。

## 独立补充材料任务

```bash
paper-fetch fetch --target supplementary --preset archive --query DOI --output-dir ./papers
paper-fetch fetch --target supplementary --query DOI --reuse-manifest /path/to/manifest.json --output-dir ./resumed
```

续传时，`--reuse-manifest` 接受同 DOI 的单篇附件 manifest，或已审计全部资产的正文 manifest。工具重新发现当前附件清单，按文件核对 SHA-256，只下载缺失、损坏或无校验记录的项。跨目录时将核验通过的文件复制到新输出目录。若在原目录更新已有 Markdown，按现有覆盖规则显式传入 `--overwrite`。

独立获取附件、Source Data、Extended Data 或媒体。仅 `--target supplementary` 默认下载附件，两个抓取预设均使用 `asset_profile=all`、`artifact_mode=markdown-assets`，显式参数优先。随正文取材料用 `--asset-profile all`。独立附件任务可用 `--asset-profile none` 或 `--artifact-mode none` 仅索引。回执的 `acceptance.asset_summary.supplementary` 提供 `operation`（`index` 或 `download`）、发现状态和已落盘、失败、未归档数量。独立索引完成同篇发现且有材料时退出 0。下载需要完整归档才退出 0，部分归档仍交付文件和清单。

支持独立附件的 [来源](../tests/README.md#随文附件离线验证) 在正文任务使用 `--asset-profile all` 时同时验收正文和随文材料。确认无附件或仅有排除的同行评议材料可通过。有附件时须完成同篇发现并归档全部文件。身份未确认、发现不完整、下载失败或文件缺失时，`target_satisfied=false`，退出 1，保留可读正文和已下载文件。显式 `--artifact-mode none` 仅验收发现。正文图片的额外严格要求仍由原选项控制。

独立和随文附件共用 `diagnostics.json` 的 `diagnostics.supplementary_inventory`。先用 manifest 对应的 `diagnostic` 记录核对大小和 SHA-256。结合 `identity_verified`、`operation` 和 `discovery_status` 区分未请求 `not_requested`、发现不完整 `incomplete`、确认无附件 `empty`、仅同行评议 `peer_review_only` 和发现完成 `complete`。按来源顺序读取 `items` 的 `name`、`source_url_sha256` 和 `status`。对 `verified` 项复核 `path`、`size`、`sha256`，对 `failed` 查看 `reason`。其余 `not_requested`、`not_archived`、`unverified` 不计入已核验文件。发现完成仍可能只有部分下载成功。

回执的 `supplementary_index_path` 指向 `supplementary.md`。随文验收见 `acceptance.asset_summary.supplementary`，对应 manifest 中的 `acceptance.asset.supplementary`。从 `diagnostic_paths` 找到 `diagnostics.json`，其中 `diagnostics.supplementary_files` 记录路径、来源地址哈希和文件 SHA-256，`diagnostics.supplementary_failures` 记录发现或下载失败。未提供随文验收字段的旧交付仍可用 `lookup` 读取，无法满足新的严格 `all` 请求或跳过相应批次项。

Wiley 正式附件区的文件缺少有效地址时，发现状态为 `incomplete`，诊断中的 `unsupported_media` 保留文件名、行内说明和来源位置。索引列出已知文件名和说明，不生成下载链接。只有确认没有附件入口时才报告空清单。

Springer 回退到正文 PDF 时复用已取得的同篇 HTML 发现材料。PDF 提取的 PNG 可从 `object_index_path` 查看各自的 `object_id` 和正文行号，再用原 manifest 定向获取。

独立附件的文本进度显示 `scope=supplementary`。仅索引时显示发现数，下载时显示落盘数与发现数，有失败时另列失败数。

独立附件任务在 v7 manifest 的 `acceptance.asset` 和 v3 回执的 `acceptance.asset_summary` 中可提供 `discovery_status`。`complete` 表示完成发现且有合格材料，`empty` 表示确认无附件，`peer_review_only` 表示官方附件区只有规则排除的同行评审文件，`incomplete` 表示发现未能完成。未取得完整发现证据时，不能据空列表断言无附件。`empty` 和 `peer_review_only` 的获取结果为 `no_result`。

## 主输出与 Artifact

不符合[持久目录归档](#持久目录归档)自动更新条件时，若同名主输出存在且内容不同，默认保留原文件并退出 1，回执的 `error.status` 为 `output_conflict`。`body_path`、`section_index_path` 和 `diagnostic_paths` 指向本次保存的新快照。确认覆盖时可使用 `--overwrite`。

`--artifact-mode none` 不保留常规 provider 文件或下载图片，仍交付正文、manifest、对象索引与诊断。`markdown-assets` 保存 Markdown 与所选资产、必要 PDF 来源。`all` 另保存来源快照和 provider 产物。`--asset-profile none|body|all` 选择下载范围。`--require-local-body-assets` 与 `--require-full-size-body-assets` 分别要求本地图片和原图，后者隐含前者。要求未满足时 `overall=degraded`。已取得全文且随文验收通过时，`body` 和 `all` 均为 `target_satisfied=true`，退出 0。附件不齐仍退出 1。PDF 转换输出不清洗、不修复。

## 实时进度与机器取消

`resolve` 和 `check` 当前仅解析 `--progress {auto,text,jsonl,none}`，stdout 始终为 JSONL。`check` 的探测遇到 HTTP 或网络失败时，`probe_failures` 记录 `provider`、`stage`、`http_status`、`error_category` 和 `retryable`。

`fetch --progress {auto,text,jsonl,none}` 将进度写到 stderr。JSONL 进度的 `protocol_version=1`，以 `run_id/index` 标识事件。`--control-stdin` 要求 `--progress jsonl`，stdin 逐行接收 JSON 命令。

Springer 的 `pdf_download`、`pdf_conversion` 和 `supplementary_discovery` 阶段会在 stderr 显示。PDF 和附件传输的 JSONL `transfer` 事件包含脱敏 URL、`bytes_downloaded`、`bytes_total` 和传输状态。诊断保留候选 URL、分段、重试及下载和转换耗时。

```json
{"protocol_version":1,"run_id":"<run_id>","command":"cancel","index":1}
{"protocol_version":1,"run_id":"<run_id>","command":"cancel","index":null}
{"protocol_version":1,"run_id":"<run_id>","command":"pause","index":null}
```

批量 `pause` 停止派发新的身份解析和抓取，在途请求按正常流程完成并落盘。收到 `pause_response` 的 `pausing` 后可关闭 stdin。Linux 和 macOS 的批量进程也接受 `SIGUSR1` 暂停。未派发项写入 `aborted`，原因码为 `batch_paused`。显式 `cancel`、`SIGINT`、`SIGTERM` 仍取消任务。运行中提前关闭控制 stdin 会触发一次 `type=control_closed`、`index=0`、`status=cancelling` 事件，受影响的项仍以 `request_cancelled` 写入终态回执。

普通无人值守调用使用 `--progress text` 并关闭交互输入。宿主能保持子进程 stdin 管道开启时，可用 `--progress jsonl --control-stdin` 处理硬超时。以下示例从 `run_started` 取得 `run_id`，在 90 秒时暂停派发，并给在途请求留出落盘时间。stdout 写入本批的独立文件。

```python
import json
import subprocess
import tempfile
from contextlib import suppress
from pathlib import Path
from threading import Timer

output = Path("papers").resolve()
output.mkdir(exist_ok=True)
batch = Path(tempfile.mkdtemp(prefix="batch.", dir=output))
with (
    (batch / "receipts.jsonl").open("w") as stdout,
    subprocess.Popen(
        [
            "paper-fetch",
            "fetch",
            "--query-file",
            "queries.txt",
            "--output-dir",
            str(output),
            "--batch-results",
            str(batch / "batch-results.jsonl"),
            "--progress",
            "jsonl",
            "--control-stdin",
        ],
        stdin=subprocess.PIPE,
        stdout=stdout,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
    ) as child,
):

    def pause(run_id):
        with suppress(BrokenPipeError, ValueError):
            child.stdin.write(
                json.dumps(
                    {
                        "protocol_version": 1,
                        "run_id": run_id,
                        "command": "pause",
                        "index": None,
                    }
                )
                + "\n"
            )
            child.stdin.flush()

    run_id = None
    timer = None
    for line in child.stderr:
        with suppress(json.JSONDecodeError):
            event = json.loads(line)
            if event.get("type") == "run_started":
                run_id = event["run_id"]
                print("run_id", run_id, flush=True)
                timer = Timer(90, pause, args=(run_id,))
                timer.start()
    if timer is not None:
        timer.cancel()
        timer.join()

if run_id is not None:
    for path in (output / ".paper-fetch-results" / run_id).glob("*/receipt.json"):
        receipt = json.loads(path.read_text(encoding="utf-8"))
        print(receipt["index"], receipt["target_satisfied"])
```

文本进度在运行开始时显示一次回执目录，逐篇终态显示状态、验收与正文范围。排队状态为 `waiting_profile`。`executing_browser` 显示排队秒数，`browser_finished` 显示排队、执行和已就绪 context 的启动秒数。诊断记录 `profile_queue_seconds`、`browser_startup_seconds` 和 `browser_execution_seconds`。等待无超时，等待与执行期间均可取消。context 由所属线程关闭后释放锁。

等待浏览器 profile 的请求保留本 provider 名额并释放全局执行槽，其他 provider 可继续执行。IEEE 与 Oxford Academic 的批量论文并发上限为 1，单篇资产下载沿用各自的并发配置。批次汇总原子写入后，stderr 的 `run_finished` 事件给出 `batch_results_path`、`scheduler_queue_seconds`、`profile_queue_seconds`、`browser_startup_seconds` 和 `browser_execution_seconds`。浏览器启动耗时从取得 profile 锁和执行槽后计至 context 就绪。浏览器执行总耗时包含启动。已派发请求计入统计，重复 DOI 的回执共用一次抓取计时。

manifest 的 `trace` 以 `duration_ms` 记录 resolver 和 Crossref 元数据的耗时。Springer 另记录 `springer_html_http` 主页面请求、`springer_html_parse` 响应解码及元数据解析，以及 `springer_html_extract` 本地正文提取的耗时。

Wiley TDM 和 Copernicus 直连 PDF 在逐篇 `diagnostics.json` 的 `diagnostics.pdf_fallback` 中记录 `download_ms`、`conversion_ms` 和 `pdf_markdown_cache.status`。下载耗时累计实际 HTTP 调用及重定向，转换耗时对应转换器调用。命中转换缓存时 `conversion_ms` 为 0。

正文 HTML、XML、全文 API 和 PDF 回退默认使用 240 秒超时，取得并验收正文后立即返回。各出版社继续沿用原有的 HTML 与 PDF 预算共享方式。浏览器可用 `PAPER_FETCH_BROWSER_TIMEOUT_MS` 设置更短的超时。元数据、认证、附件下载和独立探测各有自己的时限。

Copernicus 的 HTML、XML 和 PDF 共用 240 秒的 HTTP 总预算。PDF 下载超时的 trace 记录 `pdf_fallback_timeout`，该事件的 `duration_ms` 为 PDF 下载阶段的累计耗时。配有 TDM 凭据的 Wiley 无资产正文批次，在同一 profile、同一首选主机确认导航超时后的 60 秒内优先尝试 TDM，允许回退时继续浏览器路线。

## Browser 登录态

Linux 和 Windows x86_64 上的 AMS 使用 Byparr，其余浏览器路线使用 Solverr Chrome。运行 `paper-fetch doctor --catalog` 查看当前环境的配置。

所有浏览器路线使用配置解析后的实际 profile 路径作为资源键，展开用户目录、解析符号链接并按平台规范化大小写。不同 profile 可并行，同 profile 在批内与跨进程排队。等待者让出执行名额，不阻塞其他空闲 profile；HTTP/API 不申请 profile 资源，出版社限流独立保留。页面预算在取得锁后建立，同一请求内重用、页面重试及 fallback 共用剩余预算；HTTP 时限独立。

外部浏览器占用报 browser_profile_external_occupancy；provider 归属冲突报 browser_profile_provider_conflict。抓取、补图、auth 和 browser-preflight 使用同一协调机制。

Science 遇到占用时仍尝试独立 HTTP PDF 路线。该路线也失败时，回执保留已解析 DOI 与 `browser_profile_external_occupancy`，对应 manifest 保留抓取 trace。

AMS 正文抓取直接使用现有 profile，目录不存在时由浏览器创建。遇到站点登录或验证要求时，交互终端在同一 profile 认证，经重开验证后重试一次。非交互终端、`--control-stdin` 和 Python 入口返回 `auth_required`（统一验收 `action_required`）。认证提示只写 stderr。批量认证在 AMS 执行通道内进行，认证期间让出全局执行槽。跨 CLI 按实际 profile 路径协调，取得协调权后复查是否已有新的认证结果。同一批次中该 profile 的认证失败保留原始阶段和原因，供后续仍被站点阻断的 AMS 项复用。

独立的补充材料发现／下载和定向补图仍在联网前要求 `paper-fetch auth ams` 成功且同一原生 profile 重开验证通过。已验证的本地图片可直接复用。`resolve` 和 `check` 保持原有探测范围。

## 静态诊断、真实预检与人工认证

```bash
paper-fetch doctor --help
paper-fetch browser-preflight --provider wiley
paper-fetch auth wiley
```

`doctor` 在本地检查配置。`browser-preflight` 实际访问样例页面，`auth` 打开浏览器进行人工认证。两者支持 `--timeout-ms`，使用浏览器原生 User-Agent。旧参数 `--browser-user-agent` 已移除，传入时退出码为 2。配置及安装见 [部署指南](deployment.md)，profile 细节见 [浏览器运行时](browser-runtime.md)。

## 更新官方安装包

`paper-fetch update` 验证并运行最新稳定官方安装包。安装、升级和卸载仅管理当前版本的 runtime、PATH 与静态 Skill 目录，保留其他服务、登录态、论文和缓存。静态 Skill 的 `--check` 严格只读。

## 默认目录

临时阅读使用独立系统临时目录。`archive` 使用 `PAPER_FETCH_DOWNLOAD_DIR` 或用户数据目录。`--output-dir` 优先。新版 `fetch` 获取正文并交付逐篇产物。历史正文通过 `lookup` 从 v7 manifest 验证读取。
