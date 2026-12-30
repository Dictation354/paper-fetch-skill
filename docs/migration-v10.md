# 从 9.x 迁移至 10.0.0

## 读取契约

提取修订号为 52。常规读取、复用、续跑、历史回退、补件和按对象获取只接受 v6 清单。HTML/XML 派生记录还必须是修订 52，独立附件同样适用。新旧运行目录分开保存。原有两种抓取预设和五种用法保持不变。

| 产物 | 版本 | 消费方操作 |
| --- | --- | --- |
| manifest.json | 6 | 先校验运行目录、原始交付记录、请求指纹和文件证据，再读取产物 |
| sections.json | 3 | 以 section_id、parent_id 建树。按顺序读取 content_ranges 或 subtree_ranges |
| objects.json | 1 | 按 object_id 选择对象，沿 representations 的 media_id 查询 media_files。停止读取 images.json |
| acceptance | 4 | 分开使用 object_counts、media_obligations、media_files 和 pdf_exports。observations 只供复核 |
| paper-fetch/receipt | 3 | 从 object_index_path 定位对象清单，按 target_satisfied 判断本次交付 |
| paper-fetch/asset-receipt | 2 | 用原始运行、记录、输入序号、对象清单摘要和对象 ID 关联补件 |
| source_snapshot | 2 | 保留来源与绑定线索，离线重新提取独立核验文件 |

正文读取同时需要 `body.md`、章节索引和对象索引。独立附件读取使用 `supplementary.md` 与对象索引，`fulltext_verified` 始终为假。对象的 `occurrences` 指明所属文件。字节范围左闭右开，以最终文件 UTF-8 编码计算。只对单段连续范围使用快捷位置字段。裁剪后未显示的对象可以没有可见位置。

修订 52 在单个资产上保留可选的 `preview_url` 和 `full_size_url`。模型往返与缓存读回时，缺失字段保持为空。验收按实际请求及最终媒体核对来源，限宽链接即使标为原图也按预览处理。仅文件摘要一致无法确认对象绑定。离线重提取会重新检查原始正文、已保存的查看页与表页，旧文件仅与预览链接有交集时不继承。

修订 51 保留 PNAS 明示的公式编号及原交叉引用链接。Springer/Nature 图表的 `label`、`title` 和 `caption` 分别记录编号、短标题和说明。按 `occurrences` 中的 `caption` 区间读取可见标题和说明，图片或表体将它们隔开时需分段读取。`cross_reference` 按同篇文章的明确链接目标登记，包括重复引用和分图引用。DOM 引用目标只用于定位，已有对象 ID 和文件绑定保持不变。

独立表页成功生成的结构化表有 `table_body` 区间。定向获取返回 `no_binary_required`，不增加媒体文件数或下载义务。要生成新定位信息，需从含原页和相应表页的来源快照执行 `reextract`。

来源章节的 `source_scope_id` 和 `region` 为节级字段。缺少归属信息的旧 HTML/XML 章节不能从显示级别还原。续段归入明确指定的原节。文章级署名列表保留来源顺序，未提供的机构、注记、贡献及资助关系保持为空。作者名行和 ORCID 不产生标题。

同一 URL 可对应多个独立对象。使用 `--asset-id` 时传入对象 ID。父图表按来源展开分图或表内图，结构化表本身不要求下载。文件完整、对象绑定和清晰度分别核对。`unknown` 可满足普通本地交付，严格原图条件仅认可有证据的 `full_size`。补充区嫌疑图表保留文件和原因。下载任务未满足时退出 1。仅索引不要求文件。PDF 导出图片单列为 `pdf_extracted_image`，不推断图号或图题。

## 离线导入与 Desk 接入

有 v1 来源快照的 v5 归档可逐篇执行以下命令。输入为原记录路径，输出为独立目录。

```bash
paper-fetch reextract --manifest "$old_manifest" --output-dir "$new_archive"
paper-fetch lookup --doi "$doi" --output-dir "$new_archive" --verify-assets
```

仅离线导入入口接受旧来源证据。主来源缺失、摘要不符或归属不明时不应把旧正文作为新提取结果。旧本地媒体须在新来源中重新发现，并通过路径、大小、SHA-256 和目标归属核对。重新判定清晰度。旧验收等级只用于追溯。

Desk 的 8.4.3–9.0.1 无快照存量和关闭快照的 Nature 批次需要单独分批重抓，启用 `--save-source-snapshot`。下游切换前分别核对读取范围、正文与附件任务、媒体绑定和严格原图要求。已满足普通请求的预览图不会因 `--missing` 自动升级。迁移保留旧原件和异常证据。本文不执行主库重建或切库。
