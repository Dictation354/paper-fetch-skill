# 随文附件离线验证

[回放测试](../tests/golden/test_attached_supplementary.py) 从提供方能力声明核对全部 21 个来源，覆盖 23 篇论文。下表为各篇随文文件数。每篇分别核对源对象归属、下载地址、成功归档和首项下载失败。成功时核对模型往返、Markdown 路径、来源哈希与文件 SHA-256，再删除一份文件确认验收失败。模拟下载失败时保留其余文件并检查失败记录。所有行均通过这两种交付场景。

| 来源 | DOI | 文件数 | 发现证据 |
| --- | --- | ---: | --- |
| Springer | 10.1038/s41561-022-00912-7 | 4 | HTML，另核对 4 张 Extended Data 图的归属 |
| Wiley | 10.1111/gcb.16414 | 1 | HTML |
| Science | 10.1126/sciadv.adl6155 | 1 | HTML |
| PNAS | 10.1073/pnas.2509692123 | 2 | HTML |
| AMS | 10.1175/jcli-d-23-0738.1 | 1 | HTML |
| MDPI | 10.3390/s23010001 | 1 | HTML |
| Royal Society | 10.1098/rsif.2019.0334 | 1 | HTML |
| Annual Reviews | 10.1146/annurev-neuro-062111-150343 | 5 | HTML |
| Oxford Academic | 10.1093/bioinformatics/btaa161 | 1 | HTML |
| ACS | 10.1021/acsomega.4c03987 | 1 | HTML |
| IOP | 10.1088/1748-9326/ab7d02 | 1 | 原始 HTML 和独立数据页的下载控件 |
| AIP | 10.1063/5.0129134 | 1 | HTML |
| Taylor & Francis | 10.1080/15481603.2026.2667034 | 1 | HTML |
| RSC | 10.1039/d5gc03562g | 1 | 原始 HTML 的附件控件 |
| Elsevier | 10.1016/j.agrformet.2024.109975 | 2 | XML 对象引用 |
| Elsevier | 10.1016/j.ecolind.2024.112140 | 2 | XML 对象引用 |
| Elsevier | 10.1016/j.envres.2018.12.059 | 2 | XML 对象引用 |
| IEEE | 10.1109/RITA.2026.3668995 | 1 | 落地页和多媒体响应 |
| arXiv | 10.48550/arxiv.0811.2625v2 | 2 | 指定版本的摘要页和 ancillary 目录 |
| Copernicus | 10.5194/acp-24-1-2024 | 1 | XML |
| PLOS | 10.1371/journal.pone.0218513 | 18 | XML |
| Cambridge | 10.1017/s030500092400045x | 1 | 原始 HTML 附件标签页的下载链接 |
| Frontiers | 10.3389/fmars.2023.1101972 | 1 | 原始 XML 与 supplemental-data 响应 |

原始页面、XML、接口响应和文件均来自仓库的 [golden_criteria 存档](../tests/fixtures/golden_criteria)。16 个已有资产回放来源用存档的目标清单比对地址。新增的 arXiv、IOP、Frontiers、RSC、Cambridge 从原始目录、控件或响应独立取预期。Elsevier 每篇按当前提供方范围计入一个作者接受稿对象和一份补充文件，接受稿使用已存档的文件字节。

Frontiers 的同篇变体只将 supplemental-data 响应替换成空列表。独立附件和随文附件在索引与下载模式下都记录 `supplementary_url_unresolved`，保留 XML 原始链接与原因，发现状态为 `incomplete`，不计入下载失败。

文件传输使用离线模拟响应和真实临时目录，未请求出版商服务。Springer 的扩展数据图片由既有图片回放核对，表中只统计附件文件。CLI 退出码、正文保留、跨批次复用和断点恢复见[归档集成测试](../tests/integration/test_cli_archive.py)。使用规则见[命令行契约](cli.md#独立补充材料任务)。
