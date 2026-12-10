# 任务预设

预设补全未显式传入的选项。

| 用途 | CLI | 默认交付 |
| --- | --- | --- |
| 临时阅读 | `fetch --preset temporary_read --query DOI` | 独立临时目录，命令退出后保留 |
| 持久目录阅读 | `fetch --preset cacheable_read --query DOI` | 与 `archive` 共用默认持久目录 |
| 单篇归档 | `fetch --preset archive --query DOI --output-dir DIR` | 单篇正文和逐篇产物 |
| 批量可用性探测 | `check --query-file PATH` | 按输入逐项返回身份和可用性信号 |
| 批量归档 | `fetch --preset archive --query-file PATH --output-dir DIR` | 逐项正文、回执和有序汇总 |

普通正文默认 `--include-refs all --max-tokens full_text --asset-profile none --artifact-mode none`。单独获取附件时，`--target supplementary` 默认 `--asset-profile all --artifact-mode markdown-assets`。附件使用 `--asset-profile none` 或 `--artifact-mode none` 时交付索引。随正文获取附件的资产范围为 `--asset-profile all`。
