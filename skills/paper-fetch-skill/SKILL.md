---
name: paper-fetch-skill
description: "获取、下载或核验指定论文全文或补充材料，或探测全文可用性。支持 DOI、URL、arXiv ID、标题和引用条目；阅读、总结、比较或翻译已知论文而需要全文时使用。不用于尚无明确候选的开放式领域检索。"
---

# 论文抓取

获取已知论文并继续完成用户要求的阅读、总结、比较或翻译。优先使用用户指定文件或已有结果；身份不明时先消歧。搜索摘要和网页片段不能当作论文全文。

## 核心流程

多个阅读任务共用一个结果目录时，由发起方先汇总 DOI。用 `paper-fetch lookup --query-file dois.txt --output-dir ./papers` 批量复用正文。退出码 1 时继续处理逐项回执，单列 `invalid_doi`，只把 `not_found` 写入缺项清单。有缺项时执行一次 `paper-fetch fetch --preset cacheable_read --query-file missing.txt --output-dir ./papers --progress text`。将验收通过的正文与索引按 DOI 分派，同一 DOI 共用一份正文。[批量分派示例](references/cli-workflow.md#批量)可直接用于无人值守任务。

有可读文件、回执、manifest 或交接记录时，核对论文身份和验收范围，直接复用满足要求的文件。正文回执中的 `body_path` 指向可读正文。只有 DOI 或链接且需要正文时，直接抓取。Unix 离线安装若未将命令加入 PATH，可用 `~/.local/bin/paper-fetch` 调用下例。

```bash
paper-fetch fetch --progress text --query "10.1186/1471-2105-11-421"
```

已知历史结果目录时，用 `paper-fetch lookup --doi <DOI> --output-dir <DIR>` 查单篇。单篇 `fetch` 使用一次 `--query`。查询可重复传入 `--output-dir`。若要核对新版提取器是否补回遗漏，用当前版本重新执行 `fetch` 并读取新回执的 `body_path`。只需解析论文身份时，用 `paper-fetch resolve --query <QUERY>`。

需要跨会话保留新结果时，用 `--preset cacheable_read` 并通过 `--output-dir` 指定任务输出目录。交接时记录论文身份、验收范围、`body_path`、`section_index_path`、`manifest_path`、`image_index_path`，以及已下载图片的 asset ID 和实际路径。

通过 `identity` 和 `error` 核对身份与失败原因。紧凑回执按 `target_satisfied` 统计目标满足数，按 `acceptance.has_fulltext` 统计全文。最终 manifest 按 `acceptance.content.has_fulltext` 统计全文。默认紧凑回执 `paper-fetch/receipt` 在顶层提供 `body_path`、`section_index_path` 和 `image_index_path`。直接用这些字段定位文件，完整产物清单见逐篇 manifest 的 `output_artifacts`。默认正文及索引保存在独立系统临时目录，命令退出后仍可读取。Nature 文章的无标题引言可从 `Main` 起读。

读取方法章时，按每篇回执分别操作。

1. 打开 `section_index_path`，按索引中的实际 `title` 找到方法章，例如 `2 **Materials and methods**`，记下其 `start_line` 和 `level`。
2. 优先用该项的 `subtree_end_line` 作为整章末行。旧索引缺少该字段时，从该项向后查找第一个 `level` 小于或等于方法章的标题，以该标题的 `start_line - 1` 为末行。如果方法章是最后一章，以最后一个索引项的 `end_line` 为末行。
3. 打开 `body_path`，从方法章的 `start_line` 读到上述末行（含）。即使父标题后紧接 `2.1`，这个范围也包含各子节的方法正文。

依据读取工具**实际交付**的行、字符和截断信息续读，不能把请求的范围当成已读范围。区分取得全文与已阅读的内容。局部问题只需读取相关证据。核对公式定义、符号或图内数值时实际查看表达或图片，图注与链接不能替代原图。

回执的 `acceptance.formula_fallback_count` 表示使用替代表达的公式数，`formula_missing_count` 表示缺失公式数。需要查看公式图时，按正文位置选取图片索引里已有的 `asset_id`。

只缺图片时，从已有 `image_index_path` 定位缺失项。图片有 `body_positions` 时，可按已读正文的行范围筛选，再用原 manifest 补取对应的 `asset_id`。可以一次传入多个 ID。

```bash
paper-fetch fetch-assets --compact --manifest /absolute/path/manifest.json \
  --asset-id img_first --asset-id img_second
```

`--kind {formula,figure,table}` 按类型补取图片。从回执的 `results` 打开成功项的实际图片路径，并把 asset ID 和路径记入交接记录。需要跨会话保留新下载的图片时，将 `--output-dir` 指向任务输出目录。

只要补充材料时：

```bash
paper-fetch fetch --progress text --target supplementary --query DOI --output-dir ./papers
```

续传同一 DOI 的附件时，给上面的命令加 `--reuse-manifest <上次的单篇 manifest 路径>`。工具重新核对来源清单，复用 SHA-256 校验通过的本地文件，只下载缺项。

仅 `--target supplementary` 默认下载附件。随普通正文一起下载附件时用 `--asset-profile all`。显式 `--asset-profile none` 或 `--artifact-mode none` 仅保留发现结果。按[材料交接](references/reading-handoff.md)读取实际落盘文件，区分仅发现链接、部分下载和完整下载。

## 参数与边界

- 尊重用户明确的来源、路径、资产范围及覆盖授权。默认预设只补全未指定选项。
- 建库从逐篇回执或最终批次 JSONL 读取，按 DOI、已验证规范 URL、最后按 manifest 路径识别论文，保留实际获取状态。普通目录扫描排除 `.paper-fetch-results`，避免重复计入正文快照。
- 无人值守 shell 调用使用 `--progress text`，在 Unix 上可用 `</dev/null` 关闭交互输入。宿主可保持子进程 stdin 管道开启并发送暂停命令时，使用 `--progress jsonl --control-stdin`。收到暂停确认后再关闭管道，让在途项完成落盘。用原清单和原输出目录传 `--resume-run <run_id>` 续跑。命令见[进度与取消](references/cli-workflow.md#进度与取消)。
- 仅解析用 `paper-fetch resolve --query ...`；仅探测用 `paper-fetch check --query ...`，都支持 query-file；探测不自动升级为抓取。
- 依据 `target_satisfied`、acceptance 和实际文件判断交付，`status` 只表示任务生命周期。依据 acceptance 判断全文、摘要、元数据及降级。全文降级结果仍可成功；仅摘要、元数据或失败退出码为 1，保留文件回执；参数错误为 2。
- AMS 正文抓取直接使用现有 profile，首次使用时创建。遇到站点登录或验证要求时，交互 CLI 认证后重试一次，非交互及 `--control-stdin` 返回 `auth_required`。独立获取补充材料或定向补图仍要求已验证的 profile。兼容缓存和已有本地文件可直接复用。`resolve` 和 `check` 不自动认证。
- 浏览器任务按实际 profile 目录排队，等待可取消且不消耗页面预算。返回 challenge/auth_required 时按[环境说明](references/environment.md)处理人工认证，遵守登录、验证码、付费墙及访问权限。
- PDF 正文以现有转换器输出为边界，不清洗或修复内容。
- 最终回答对应实际阅读的证据、用户要求与影响结论的降级，不追加固定审计或额外验证流程。

## 按需参考

- [CLI 工作流](references/cli-workflow.md)：入口发现、单篇、批量、进度与取消。
- [预设](references/presets.md)：临时阅读、缓存阅读、归档、探测与批量归档。
- [工具契约](references/tool-contract.md)：回执、manifest、路径与退出码。
- [工作流](references/workflow.md)：消歧与用户指定来源。
- [验收](references/acceptance.md)：实际交付与最终报告。
- [图件与材料](references/reading-handoff.md)：补图及文件读取。
- [环境](references/environment.md)与[失败处理](references/failure-handling.md)：实际遇到的问题。
