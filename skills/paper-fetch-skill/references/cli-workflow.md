# CLI 工作流

## 入口发现

优先运行 `paper-fetch --help`。命令不在 PATH 时检查用户指定环境。Unix 离线安装可直接调用 `~/.local/bin/paper-fetch` 或安装目录的 `bin/paper-fetch`，Windows 使用安装目录的 `bin/paper-fetch.cmd`。源码环境可用项目 Python 执行 `-m paper_fetch.cli`。不要为普通阅读自动安装或修改宿主配置。

## 单篇

```bash
paper-fetch fetch --progress text --query "10.1186/1471-2105-11-421"
```

解析 stdout 的单行 JSON，按 `section_index_path` 的章节范围读取 `body_path`。默认保留完整正文、逐篇 manifest、回执、诊断、章节和图片索引。`--output-dir ./papers` 指定目录。`--output - --format markdown` 显式导出正文到 stdout，回执仍保存在 `receipt.json`。

## 复用已交付正文

`paper-fetch lookup (--doi DOI | --query-file PATH) --output-dir DIR [--output-dir DIR ...]` 优先选最近的可校验全文。单篇返回一个 JSON 对象。批量文件每行一个 DOI，stdout 按输入顺序逐项输出 JSONL。`lookup --query-file` 各项的 `index` 始终为该 DOI 在查询文件中的行号，从 1 开始。

返回 `not_found` 时按任务需要抓取。

## 批量

将所有阅读任务的 DOI 汇总到 UTF-8 的 `tasks.tsv`，每行依次为任务名、制表符、DOI。一篇论文可列给多个任务。由发起任务在共用的 `./papers` 执行下面的无人值守示例，stdout 按任务顺序逐项输出回执。

```python
import json
import subprocess
from pathlib import Path
from tempfile import mkdtemp

papers = Path("papers")
papers.mkdir(exist_ok=True)
batch = Path(mkdtemp(prefix="batch.", dir=papers))
tasks = [
    line.split("\t", 1)
    for line in Path("tasks.tsv").read_text(encoding="utf-8").splitlines()
]
queries = batch / "dois.txt"
queries.write_text("".join(doi + "\n" for task, doi in tasks), encoding="utf-8")

lookup = subprocess.run(
    ["paper-fetch", "lookup", "--query-file", queries, "--output-dir", papers],
    stdin=subprocess.DEVNULL,
    stdout=subprocess.PIPE,
    encoding="utf-8",
)
if lookup.returncode not in (0, 1):
    lookup.check_returncode()
results = {item["index"]: item for item in map(json.loads, lookup.stdout.splitlines())}

missing = [
    index for index, receipt in results.items() if receipt["status"] == "not_found"
]
if missing:
    missing_queries = batch / "missing.txt"
    missing_queries.write_text(
        "".join(tasks[index - 1][1] + "\n" for index in missing), encoding="utf-8"
    )
    receipts = batch / "fetch-receipts.jsonl"
    with receipts.open("w", encoding="utf-8") as stream:
        fetch = subprocess.run(
            [
                "paper-fetch",
                "fetch",
                "--query-file",
                missing_queries,
                "--output-dir",
                papers,
                "--progress",
                "text",
                "--batch-concurrency",
                "4",
                "--batch-results",
                batch / "batch-results.jsonl",
            ],
            stdin=subprocess.DEVNULL,
            stdout=stream,
        )
    if fetch.returncode not in (0, 1):
        fetch.check_returncode()
    for receipt in map(json.loads, receipts.read_text(encoding="utf-8").splitlines()):
        index = missing[receipt["index"] - 1]
        results[index] = {**receipt, "index": index}

for index, (task, _) in enumerate(tasks, 1):
    print(json.dumps({"task": task, **results[index]}, ensure_ascii=False))
```

命中项直接使用 `lookup` 返回的路径。可重复传入 `--output-dir` 搜索多个历史目录。缺项通过新批次抓取，按缺项文件的序号映射回原任务。新的逐篇 manifest 和 `receipt.json` 随抓取终态保存。重复 DOI 只抓取一次，回执逐项交付。抓取回执按完成顺序写入 `fetch-receipts.jsonl`，抓取汇总按缺项文件的输入顺序保存。分派阅读时依据 `target_satisfied`、`truncated` 和实际文件。按对应回执的 `manifest_path` 定向补图。

统计紧凑回执时用 `target_satisfied` 计算目标满足数，用 `acceptance.has_fulltext` 计算全文数。使用最终 manifest 汇总时，全文字段为 `acceptance.content.has_fulltext`。

## 定向补图

`paper-fetch fetch-assets --manifest PATH --compact --kind {formula,figure,table}` 按类型补取索引中的图片。成功项有 `body_positions` 时，紧凑回执还提供 `kind` 和去重、升序的 `lines`。完整行列位置见 `images.json` 或 `details_path`。

## 进度与取消

独立 `resolve` 和 `check` 当前仅解析 `--progress {auto,text,jsonl,none}`，stdout 始终为 JSONL。

自动抓取显式传 `--progress text`，即使 stderr 接入管道也显示进度。`executing_browser` 显示排队耗时，`browser_finished` 同时显示排队、启动和执行耗时。Wiley TDM 和 Copernicus 直连 PDF 的下载、转换耗时及转换缓存状态见逐篇诊断。`--progress jsonl` 将 protocol 1 事件写入 stderr。`--control-stdin` 需同时启用 JSONL 进度，取消命令详见 CLI 契约。正常 profile 等待没有排队超时。

宿主可维持子进程 stdin 管道时，可用 `--progress jsonl --control-stdin` 处理硬超时。将 stdin 接至 `subprocess.PIPE` 并保持开启，从 stderr 的 `run_started` 取得 `run_id`。在硬超时前写入一行暂停命令并刷新。若控制输入先关闭，stderr 会发出 `control_closed`，抓取随即取消。

```json
{"protocol_version":1,"run_id":"<run_id>","command":"pause","index":null}
```

收到 `pause_response` 的 `pausing` 后可关闭 stdin。未派发项写入 `aborted` 回执，原因码为 `batch_paused`。用 `<output-dir>/.paper-fetch-results/<run_id>/<index>/receipt.json` 读取已落盘项。Linux 和 macOS 也可向批量进程发 `SIGUSR1` 暂停。要取消整个批次或单篇，发送 `cancel` 并使用 `index: null` 或对应序号。显式取消及 `SIGINT`、`SIGTERM` 可以中断在途请求。

续跑时保留原查询文件的顺序、原输出目录和抓取参数，追加 `--resume-run <run_id>`。符合原请求且文件校验通过的项直接复用，并以 `resumed_from` 关联旧记录。续跑使用新批次 ID。其余项进入抓取流程。同名主文件沿用 `--overwrite` 规则。

批次汇总写入后，`run_finished` 给出汇总文件路径及累计的调度等待、profile 等待、浏览器启动和浏览器执行秒数。浏览器从取得 profile 锁和执行槽计时至 context 就绪。Science 等待 profile 时仍占一个 provider 名额，其他 provider 可使用释放的全局槽。

读取输出被截断时，根据实际返回范围续读。
