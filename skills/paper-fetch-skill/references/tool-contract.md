# 工具契约

## 回执与验收

文件交付的 stdout 每篇一行 `paper-fetch/receipt` v3。相同回执与 v7 manifest 存放于 `.paper-fetch-results/<run_id>/<index>/`。批量汇总按输入顺序记录 v7 manifest。单篇 `--manifest PATH` 提供额外副本。

- `index`、`query`、`identity` 和 `doi` 对应请求和识别结果。
- `status` 表示任务生命周期，`target_satisfied` 表示交付是否满足目标，`error` 给出结构化错误。
- 指定 `lookup --doi DOI --manifest PATH` 始终返回 `lookup.fulltext_verified`，失败不切换快照。可加 `--verify-assets` 检查 `lookup.assets` 的文件状态。
- 目录查询仅当 `lookup` 核验全文命中且 `target_satisfied=false` 时，返回 `lookup.fulltext_verified=true`。支持随文附件的来源在 `all` 范围缺少附件验收记录时，另返回 `lookup.target_reason=supplementary_evidence_missing`。已有下载失败记录时不返回该原因。原始回执和 manifest 保持不变。
- `acceptance` 表示各分面验收，含 `has_fulltext`、`has_abstract`、`asset_summary` 及两个公式计数 `formula_fallback_count` 和 `formula_missing_count`。内容范围见 `content_kind`。可选的 `acceptance.formula_summary` 按文章内实际使用的公式对象统计。`native_image` 是已确认的原生图片数，`native_image_local` 是其中通过本地验收的数量，`conversion_fallback` 是结构化表达转换回退数，`unknown_image` 是来源无法确认的图片数。
- 未获得全文时，回执可包含按执行顺序排列的 `failure_details`，涵盖失败、仅摘要和仅元数据。每项只列出有证据的 `stage`、`provider`、`route`、`code`、`http_status`、`error_category`、`retryable` 和 `retry_after_seconds`。缺少 `retryable` 时可重试性未知。`empty_html_attempts` 和 `empty_pdf_attempts` 表示对应路线没有实际尝试。
- 请求资产时，`acceptance.asset_summary` 中的 `full_size`、`accepted_preview`、`fallback_preview` 分别统计原图、符合验收要求的预览和降级预览。
- 正文路径见 `body_path`，章节见 `section_index_path`，对象见 `object_index_path`，归档清单见 `manifest_path`。章节索引 v3 分别用 `content_ranges` 和 `subtree_ranges` 表示直属和整章区间。读取 `objects.json` v2 中的 `objects[].occurrences` 定位内容，按每次出现的 `artifact` 选择 `body.md` 或 `supplementary.md`，再读取对应的 UTF-8 字节范围。用表示的 `media_id` 查找 `media_files` 中的文件。
- `--asset-profile all` 的随文验收见 `acceptance.asset_summary.supplementary`。同篇发现完整且确认无附件、仅有同行评议材料或已归档全部附件时可通过。`--artifact-mode none` 仅验证索引。旧回执缺少验收字段时仍可阅读，不能作为新请求的完整证据。
- Science 正文任务的可选字段 `eletters_path` 指向 `eletters.md`，按页面顺序保存已加载的来信与作者回复，独立于正文和附件验收。
- 回执的 `supplementary_index_path` 指向随文清单。按 `diagnostic_paths` 找到 `diagnostics.json`，先核对 manifest 中的诊断文件摘要，按 `diagnostics.supplementary_inventory.discovery_status` 判断发现情况，按 `items` 的 `source_url_sha256`、`status`、`reason` 和文件事实逐项核验。旧记录用 `diagnostics.supplementary_files` 核对来源哈希、路径与 SHA-256，用 `diagnostics.supplementary_failures` 检查失败。
- `acceptance.fidelity` 的 `scope`、`status`、`issue_codes` 和 `snapshot_status` 分别表示核对范围、结论、已知问题和快照状态。HTML/XML 全文及独立附件须有请求、来源与交付证明才能自动复用。
- `source`、`acquisition`、`truncated` 及原因码标记来源、获取路线及交付限制。完整验收、trace 与产物 SHA-256 见逐篇 manifest。
- `fetch-assets --compact` 返回 `paper-fetch/asset-receipt` v2，包含 DOI、状态、逐项结果 `results` 和 `details_path`。成功项有实际文件 `path`、`size` 和 `sha256`。manifest 模式用 `source_identity` 关联原始记录和对象索引哈希，`source_manifest_path` 用于展示。

## 归档

v5、v6 manifest 只供 `reextract` 使用验证通过的来源快照离线重建。长期归档时保留 `.paper-fetch-results` 及关联文件。v7 内部文件路径相对归档根目录，`scope=external` 的导出只作历史记录。移动归档后用 `lookup` 获取新的绝对路径。`--reuse-existing` 按 DOI、渲染参数、资产范围和本次质量要求重评已验收全文。命中时回执的 `resumed_from` 指向原记录，正文等文件沿用原路径。

普通持久目录正文请求先抓取，再比较结果等级。完整全文优先于降级全文，同级采用本次结果。历史候选按 DOI、渲染与资产要求筛选，校验正文、索引、主文件和本地资产的大小和 SHA-256，同级历史候选优先原始获取时间最新的一份。同名主文件可在同 DOI 的历史 manifest 证明文件归属且哈希一致时更新。手工更改、归属不明或校验失败的同名文件遵循覆盖冲突规则。摘要或元数据写入本次结果目录，保留已有主文件。显式 `--output` 导出本次结果。

历史回退后的回执、索引和验收指向已校验的正文。v3 回执与 v7 manifest 的可选 `archive_fallback` 记录历史 manifest、原始获取时间及本次尝试的 manifest、内容等级和错误。`lookup` 按原始获取时间查找未截断的已交付全文。`--resume-run` 依据原请求指纹和文件校验复用已完成项，并用 `resumed_from` 记录来源。

## 退出码

正文和请求的随文验收均通过为 0，包括降级全文和历史回退。仅缺少要求的本地图片或原图时，`overall=degraded`，`body` 和 `all` 均遵循这一规则。仅摘要、元数据或失败为 1，参数错误为 2。批量任一项未满足目标即退出 1。独立附件按附件验收判断。`lookup` 全部命中退出 0，缺项或无效 DOI 退出 1。补图全部成功退出 0，部分成功或失败退出 1。

固定快照的 `lookup --verify-assets` 增加 `lookup.asset_audit`，跨回执核验不会改写原 `target_satisfied`。缺少证据和清单冲突保留未知。补缺模式返回 `paper-fetch/asset-repair` v1，按 `before`、`after`、`failures` 和本次 `target_satisfied` 判断。单篇 JSON，清单 JSONL，全部满足退出 0，未满足退出 1，参数错误退出 2。
