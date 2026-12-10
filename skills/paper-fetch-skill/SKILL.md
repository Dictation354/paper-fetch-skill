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

持久目录中的正文 `fetch` 先执行本次抓取。完整新结果优先，同级采用本次结果。更高等级的同 DOI 历史全文通过请求条件与文件校验后可回退交付。单篇显式 `--output` 导出本次结果。回退的历史来源和本次尝试见 `archive_fallback`。

v2 回执的 `body_path`、`section_index_path`、`image_index_path` 和 `manifest_path` 指向落盘产物。验收范围见 `acceptance` 和 `content_kind`，交付成功见 `target_satisfied`。正文交付成功（含降级全文与历史回退）退出 0，仅摘要、元数据或失败退出 1，参数错误退出 2。

尊重用户指定的文件、来源、资产范围和覆盖授权。登录和验证码由用户在授权会话中完成，资料获取遵守访问权限。PDF 正文以原转换器输出为边界。

- [CLI 参数](references/cli-workflow.md)
- [任务预设](references/presets.md)
- [回执、验收、归档和退出码](references/tool-contract.md)
- [配置和浏览器环境](references/environment.md)
