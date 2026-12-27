---
name: paper-fetch-skill
description: "获取、下载或核验指定论文全文或补充材料，或探测全文可用性。支持 DOI、URL、arXiv ID、标题和引用条目。"
---

# 论文抓取

`paper-fetch` 面向身份可解析的已知论文。支持单篇、批量、项目归档、补充材料和定向补图。

| 命令 | 能力与主要参数 |
| --- | --- |
| `fetch` | `--query QUERY` 或 `--query-file PATH`，正文或 `--target supplementary` |
| `lookup` | `--doi DOI` 或 `--query-file PATH`，只读查找一个或多个 `--output-dir` 中的已验收全文 |
| `resolve` / `check` | `--query QUERY` 或 `--query-file PATH`，分别解析身份、探测全文可用性 |
| `fetch-assets` | `--manifest PATH` 或 `--query QUERY`，按 `--asset-id`、`--asset-url` 或 `--kind` 定向下载 |

单篇 DOI 可简写为 `paper-fetch fetch 10.5194/gmd-15-1875-2022 --output-dir ./papers`。URL、标题和其他查询使用 `--query`。多篇用 `--query-file`，每行一个查询。

## 项目中先复用，再补缺

仅读正文时先按 DOI 检查项目索引和本地文件。每个 `--output-dir` 必须指向 `.paper-fetch-results` 的直接父目录。可同时查询主库和按需论文库。

```bash
paper-fetch lookup --doi "$doi" --output-dir ./papers --output-dir ./on-demand
paper-fetch lookup --query-file dois.txt --output-dir ./papers --output-dir ./on-demand
```

固定引用时执行 `paper-fetch lookup --doi "$doi" --manifest "$manifest_path" --verify-assets`，只用该快照。核对 `lookup.fulltext_verified` 与 `lookup.assets`，资产异常单独记录。

按阅读预算从 `sections.json` 选择章节。用 UTF-8 字节区间 `[start_byte, end_byte)` 读取直属内容，整章读到 `subtree_end_byte`，旧索引按行读。用 `images.json` 的 `body_positions` 对照正文行号。已发现的图可能还未下载，按需用 `fetch-assets --manifest "$manifest_path" --asset-id ID` 补图。核验 SI 时先对照 manifest 核对 diagnostics.json，再逐项检查 `diagnostics.supplementary_inventory.items` 的状态、路径、大小和哈希。

命中直接读 `body_path`，缺图时用原 `manifest_path` 调用 `fetch-assets`。对 `status=not_found` 按 `lookup.miss_reason` 处理。

- `invalid_output_dir` 先修正目录再查，避免直接重新抓取。
- `verification_failed` 已有匹配归档未通过身份、验收或文件校验，不能直接复用。
- `no_record` 在有效目录中没有匹配记录，用 `fetch` 补缺。

按指定设置归档时，单篇和批量都优先用 `--reuse-existing`。同一批查询放在一个文件中。需要刷新时省略该参数。

```bash
paper-fetch fetch --query "$doi" --output-dir ./papers --reuse-existing > receipt.json
paper-fetch fetch --query-file dois.txt --output-dir ./papers --reuse-existing > receipts.jsonl
jq -c '[.doi, .acceptance.has_fulltext, .target_satisfied, .body_path]' receipt.json
```

`lookup` 命中时可读取正文。若 `target_satisfied=false`，`lookup.fulltext_verified=true` 表示正文已核验。`lookup.target_reason=supplementary_evidence_missing` 表示历史归档缺少附件验收记录，不能据此断定附件下载失败。仅读正文时仍可复用 `body_path`。

**保存回执请重定向 stdout。** `--output FILE` 导出论文，默认写 Markdown，即使文件名是 `receipt.json` 也不会写入回执。阅读正文无需加 `--save-markdown`。长期归档请保留 `.paper-fetch-results` 及关联文件。

| 实际任务 | 推荐的 `fetch` 参数 |
| --- | --- |
| 仅读取正文 | 默认参数 |
| 正文及正文插图 | `--asset-profile body` |
| 正文、插图及补充材料 | `--asset-profile all` |
| 单独获取补充材料 | `--target supplementary` |
| 仅获取附件索引 | `--target supplementary --asset-profile none` |
| 额外保存原始来源 | `--artifact-mode all` |

同一 DOI 同时需要正文和附件时，优先用 `--asset-profile all` 一次获取。对支持独立附件的来源，分别读取 `acceptance.has_fulltext` 和 `acceptance.asset_summary.supplementary`，按 `supplementary_index_path` 查看清单。附件不齐时仍可保留正文，整项退出 1。需要独立目录、独立验收或补取附件时，再单独调用 `--target supplementary`。

`--reuse-existing` 整篇命中后用 `resumed_from` 标明来源。未命中时还可核验同目录的历史图片，查看图片索引中的 `reused_from` 与 `failures`。普通 `fetch` 先抓取，更高等级的历史全文通过校验后可回退交付，详见 `archive_fallback`。

阅读 Science 的发表后讨论时，按回执的 `eletters_path` 打开独立的 `eletters.md`。正文抓取自动保存页面已加载的来信和作者回复。历史归档缺少该字段不能说明没有来信。

v2 回执的 `body_path`、`section_index_path`、`image_index_path` 和 `manifest_path` 指向落盘产物。验收范围见 `acceptance` 和 `content_kind`，交付成功见 `target_satisfied`。正文交付成功（含降级全文与历史回退）退出 0，仅摘要、元数据或失败退出 1，参数错误退出 2。

尊重用户指定的文件、来源、资产范围和覆盖授权。登录和验证码由用户在授权会话中完成，资料获取遵守访问权限。PDF 正文以原转换器输出为边界。

- [CLI 参数](references/cli-workflow.md)
- [任务预设](references/presets.md)
- [回执、验收、归档和退出码](references/tool-contract.md)
- [配置和浏览器环境](references/environment.md)
