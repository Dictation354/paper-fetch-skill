# CLI 参数

Unix 离线安装的默认入口为 `~/.local/bin/paper-fetch`。各命令的 `--help` 提供当前参数。

## 正文与材料

- `fetch --query QUERY` 用于单篇。单篇 `--output FILE` 导出本次抓取并返回回执，`--output -` 将本次正文写到 stdout。`--format {markdown,json,both}` 选择主输出格式。
- `--output-dir DIR` 指定持久目录。`--include-refs {none,top10,all}` 和 `--max-tokens {full_text,N}` 控制渲染。`--save-markdown` 另存 Markdown。`--overwrite` 授权覆盖有冲突的输出。
- `--asset-profile {none,body,all}` 控制资产范围。`--artifact-mode {none,markdown-assets,all}` 控制随文资产及原始产物落盘。`--require-local-body-assets` 与 `--require-full-size-body-assets` 启用正文资产验收。
- 随正文获取附件用 `--asset-profile all`。独立下载用 `--target supplementary`，仅取索引再加 `--asset-profile none`。其默认参数详见[预设](presets.md)。同 DOI 的 `--reuse-manifest PATH` 可复用校验通过的附件。
- `fetch-assets` 的 `--asset-id` 和 `--asset-url` 可重复传入。`--kind` 支持 `formula`、`figure` 和 `table`。`--compact` 返回逐项文件路径和详细结果路径。

## 批量

`--query-file PATH` 接受 UTF-8 文件，每行一个查询。`fetch` 按规范 DOI 去重，每项保留独立索引和回执。`--batch-concurrency` 最多 16。`--batch-results PATH` 指定汇总文件，默认在输出目录下写入 `batch-results.<run_id>.jsonl`。`--resume-run RUN_ID` 依据原输出目录和原抓取参数校验已完成项，其余项执行新抓取。

先按 DOI 检查项目索引与本地文献。`lookup` 只匹配有验收记录且正文和章节索引校验通过的全文，`not_found` 不能排除本地已有副本。查询文件每行一个 DOI。多个 `--output-dir` 按原始获取时间共同查找，结果按输入顺序返回。`resolve` 和 `check` 也支持单篇和批量参数。

## 进度与取消

`fetch --progress {auto,text,jsonl,none}` 控制 stderr 的进度。`--control-stdin` 要求 `--progress jsonl`，接受协作取消和批量暂停控制。回执和批量汇总的字段见[工具契约](tool-contract.md)。
