# CLI 参数

Unix 离线安装的默认入口为 `~/.local/bin/paper-fetch`。各命令的 `--help` 提供当前参数。

## 正文与材料

- 保存回执用 `paper-fetch fetch --query DOI --output-dir DIR > receipt.json`。导出结构化论文用 `--format json --output article.json`。两种情况下 stdout 都是回执。
- `fetch --reuse-existing --output-dir DIR` 适用于单篇或批量正文。可直接确定 DOI、请求设置相同且归档校验通过时跳过联网，未命中时按本次发现的图片核验同目录的历史文件，合格图片会复制到本次归档。需要重新下载时省略该选项。它与 `--output`、`--manifest`、`--resume-run` 互斥。
- `fetch --query QUERY` 用于单篇。单个 DOI 可简写为 `fetch DOI`，位置 DOI 与 `--query`、`--query-file` 互斥。单篇 `--output FILE` 导出本次抓取并返回回执，`--output -` 将本次正文写到 stdout。`--format {markdown,json,both}` 选择主输出格式。
- `--output-dir DIR` 指定持久目录。`--include-refs {none,top10,all}` 和 `--max-tokens {full_text,N}` 控制渲染。`--save-markdown` 另存 Markdown。`--overwrite` 授权覆盖有冲突的输出。
- `--asset-profile {none,body,all}` 控制资产范围。`--artifact-mode {none,markdown-assets,all}` 控制随文资产及原始产物落盘。`--require-local-body-assets` 与 `--require-full-size-body-assets` 启用正文资产验收。
- 随正文获取附件用 `--asset-profile all`。独立下载用 `--target supplementary`，仅取索引再加 `--asset-profile none`。其默认参数详见[预设](presets.md)。同 DOI 的 `--reuse-manifest PATH` 可复用校验通过的附件。
- `fetch-assets` 的 `--asset-id` 和 `--asset-url` 可重复传入。`--kind` 支持 `formula`、`figure` 和 `table`。`--compact` 返回逐项文件路径和详细结果路径。

## 批量

`--query-file PATH` 接受 UTF-8 文件，每行一个查询。`fetch` 按规范 DOI 去重，每项保留独立索引和回执。`--batch-concurrency` 最多 16。`--batch-results PATH` 指定汇总文件，默认在输出目录下写入 `batch-results.<run_id>.jsonl`。`--resume-run RUN_ID` 依据原输出目录和原抓取参数校验已完成项，其余项执行新抓取。

跨目录阅读时用 `paper-fetch lookup --query-file dois.txt --output-dir ./papers --output-dir ./archive > lookup.jsonl`。每行一个 DOI，按原始获取时间查找已验收且正文、章节索引校验通过的全文。退出 1 时仍逐行处理结果。命中读取 `body_path`，`invalid_doi` 单独核对，`not_found` 检查 `lookup.miss_reason`。每个目录应直接包含 `.paper-fetch-results`。`invalid_output_dir` 先修正目录，`verification_failed` 表示已有匹配归档未通过校验，`no_record` 表示有效目录没有匹配记录。仅将确认缺失的 DOI 写入 `missing.txt`，文件非空时执行 `paper-fetch fetch --query-file missing.txt --output-dir ./papers --reuse-existing > receipts.jsonl`。

## 进度与取消

`fetch --progress {auto,text,jsonl,none}` 控制 stderr 的进度。`--control-stdin` 要求 `--progress jsonl`，接受协作取消和批量暂停控制。回执和批量汇总的字段见[工具契约](tool-contract.md)。

批量正文用 `--stop-after-denials N` 可在同一出版社连续 N 个不同 DOI 明确被拒后暂停新派发。用 `--batch-summary PATH` 查看执行数和 `repairs`。将待补正文 manifest 路径每行一个写入清单，执行 `paper-fetch fetch-assets --missing --manifest-list manifests.txt --output-dir ./repairs`。重复运行自动核验同目录交付。额外证据目录可重复指定 `--evidence-dir`。
