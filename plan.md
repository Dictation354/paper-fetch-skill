# paper-fetch v10.0.0 系统性修复与架构重构方案

> 本方案以 `v9.1.0`（`a60f7d20`）为基线。Desk 审计线索、仓库原始存档回放与源码证据按第一节分级。本文确定 v10 的实施范围与验收标准，缺页样本的具体成因由 P0 核实。

**已确认的版本决策**

- v10 不兼容历史派生归档。唯一的旧版读取入口为 `reextract`，仅可按 §3.5 单向离线导入经核验的旧来源快照，生成独立的新归档。
- 保留多对多结构化署名。只有原始来源明确支持的关系才能写入关联 ID，无法归属个人的说明仍按原位交付。
- 请求下载的补充图表若最终仍有占位嫌疑，保留文件和诊断，附件目标未满足。独立下载和要求随文下载的单篇抓取均返回 `target_satisfied=false`，退出 1。

---

## 一、审计背景与证据分级核验

### 1.1 一手审计来源与版本边界

本次评估交叉核对了三批 Desk 实盘数据与本地仓库 19 个出版平台（及 arXiv）的原始 HTML/XML 存档回放：

1. **全库专项核查**（`Desk:~/mining_workflow/work/paper_audit_20261230`）：覆盖 4,505 篇历史归档（均由 `8.4.3–9.0.1` 生成，采用旧版 `sections.json` v1），确认至少 63 篇（1.40% 下限）存在图表分类错误或播放器界面污染，另有历史 Science / Science Advances 817 篇中 640 篇存在作者贡献串入补充材料或更正章节（当前 `9.1.0` 已改变相应作者卡与后置信息提取实现，历史统计不能直接等同于 `9.1.0` 错误率）。
2. **逐篇全文校读**（`Desk:~/mining_workflow/work/paper_read_20261230`）：已完成 970 篇，共 3,589 条 `confirmed` 记录。经核查，其中混杂了旧版本历史产物、校读预处理脚本 `reader.py` 隐藏 URL 正则在右括号处截断含括号 SICI/PII DOI 造成的伪“链接残片”、以及出版社原文固有笔误，**不能将 3,589 条直接作为当前提取器缺陷总数或验收清零指标**。
3. **当前 `v9.1.0` 最新实盘批次**（`Desk:~/mining_workflow/papers/archive/nature_20261230`，对应 `.paper-fetch-results/bd91037e-369c-4d0b-ba09-117bca11173e`）：25 篇 Nature 系列论文（24 篇 HTML、1 篇 PDF，全部关闭了 `save_source_snapshot`；运行目录直接保存 17 份章节索引，其余 8 条为跨 run resume 记录），排除了历史版本干扰，直接证实当前 `9.1.0` 仍存在结构性缺陷。

### 1.2 证据四级分类与已确认的系统性问题

所有审计线索严格按以下四个证据等级分类管理，禁止相互冒充：

- **E1（当前版本已有原始来源回放或可独立复现的源码契约缺陷）**：各项均区分原始存档正常入口回放与源码/最小构造变体复现（最小变体仅证明触发条件，不代替对应实盘样本的历史原始页面）。
  - **跨出版社章节子树归属错误**（原始存档正常入口回放确认）：`src/paper_fetch/models/sections.py` 的 `bind_section_scopes()` 在缺少显式 `parent_id` 时仅按标题等级 `level` 全局推断父子关系，`src/paper_fetch/delivery/receipts.py` 的 `section_index()` 据此扩张 `subtree_end_byte/line`。在仓库原始存档回放中，PNAS、Annual Reviews、RSC、Taylor & Francis、IEEE、Wiley、arXiv、Springer/Nature 均复现了跨独立来源容器的章节串树（如 PNAS `#tab-information` 中的 `Classifications`/`Notes` 被挂入 `Supporting Information`；arXiv 正文段落挂入脚注；Nature 后置作者信息挂入数据可用性章节）。
  - **页头 ORCID 作者伪装成三级正文章节**（原始存档回放与源码确认）：`src/paper_fetch/providers/_springer_sections.py:793-808` 为每位带 ORCID 的作者生成 `Section(name, 3, "front_matter", ...)`；在 `9.1.0` 直接保存的 17 份 Nature 章节索引中亦有 16 份在正文开头每篇生造 2–10 个人名三级章节。
  - **独立图页/表页无归属选图与默认原图晋升**（源码与最小构造变体复现，并有 Royal Society 真实存档对照）：`src/paper_fetch/extraction/html/assets/figures.py:618-661` 的 `extract_full_size_figure_image_url()` 无条件优先读取 `twitter:image`/`og:image` 并遍历全页 `<img>`/`<source>`，`resolved_full_size_url()` 与 `_build_figure_entry()` 又将未命中 preview 条件的候选默认记为 `full_size`；`_springer_tables.py:161` 还将 `/lw536/` 限宽表图直接写入 `full_size_url` 排在 `/full/` promotion 之前。上述共享路径存在将未经目标对象核验的非目标图晋升为 `full_size` 的风险，具体受影响模板以正常入口回放为准。
  - **附件归档身份覆盖与双表示合并缺陷**（源码与最小构造变体复现）：`providers/supplementary.py:finalize_supplementary_archive()` 用 `html_asset_identity_key()`（URL 优先键）字典覆盖回填，导致两个独立源节点共用同一 URL 时前一条的源身份与标题被覆盖；`_springer_downloads.py:_supplementary_from_attempt()` 对同一张扩展表的表页入口与已核验表图未能按源对象合并；`delivery/asset_audit.py:235` 还将合法重复的 `source_url_sha256` 直接判为库存冲突。
  - **资产质量作用域错位与跨区重复视觉资产漏报**（源码与 PLOS/Frontiers XML 最小变体复现）：`src/paper_fetch/quality/assets.py:logical_asset_kind()` 将 `section="supplementary"` 的 `figure` 压扁为 `supplement`（逃逸 `_apply_duplicate_sha_suspicions()` 的重复哈希检查），却把补充区的 `table` 和 `formula` 保留原 kind 误计入 `body_assets.discovered`。
  - **表格与图像分类及索引残缺**（原始存档正常入口回放与源码确认）：`targeted_assets.image_index()` 过滤掉无 URL/本地路径的纯文本结构化表格；ACS `10.1021/acsomega.4c03987` 的整表位图（`.table-wrap .fig-graphic`，无 `<table>`）被归为 `figure`；RSC `10.1039/c4sc02365j` 数据表内的 58 张化学图形（含 54 张 `<td>` 图与 4 张 `<th>` 图）被平铺为 58 条 `table` 记录；Nature 主图索引丢失 `body.md` 已保留的科学短标题；`_pdf_common.py:678` 为未绑定图题的 PDF 导出图虚构了 `Figure N` 编号。
- **E2（当前版本最终交付异常已确认，原始来源页待 P0 补证）**：
  - `sub 23`（Nature 实盘产物）：无标题主文 `springer-7` 直属第 42–67 行，子树却吞并文末 `Authors and Affiliations` 与 `Contributions` 延伸至第 111 行。
  - `sub 3/4/6/25`（4 篇 `9.1.0` Nature 实盘产物）：补充材料清单均重复登记两条完全相同的 `Extended Data Table 1` 记录。
  - `P5564`（`sub 25`, `10.1038/s41586-020-2591-3`）：`Figure 3` 与 `Extended Data Fig. 5` 最终均落盘为 1,921 字节的同一期刊页眉 SVG（SHA-256 `c46fe32f88140bf8...`），`Extended Data Fig. 5` 在 `images.json` 中缺失下载事实而在补充材料清单中标记已核验，整篇 `manifest.json` 验收仍为 `overall: "complete"`。原始查看页究竟由哪条候选分支命中该 SVG，以及 `Extended Data Table 1` 的 `/full/` 线上可用性，纳入 P0 取证确认，不在缺页时武断锁定唯一触发分支。
  - `P5540`（`sub 1`, `10.1038/s41467-026-79952-1`）：`springer_html` 返回 HTTP 200 但被判为 `abstract_only`，随后回退 `springer_pdf`（`degraded`）。究竟是出版社当时仅返回摘要、HTML 模板发生变化，还是正文选区或充分性误判，纳入 P0 取证诊断。
- **E3（历史产物或校读线索，需在当前正常入口与原页核实后再定修复点）**：
  - Springer/Nature 有序列表双重编号（`1. (1)` / `1. 1.`，经 `_render_html_list()` 链路核查）、Science 空 `License information` 标题（须同时保护 `10.1126/science.ady3136` 含 538 字符真实许可内容的反例）、Science 资助记录受资助人关联与 `Bio-protocol` 推广控件、PNAS `EXPAND FOR MORE` 按钮及播放器/表内图清理完备性。
- **E4（明确排除项）**：
  - 校读脚本正则截断造成的 URL 残片；出版社原文自身交叉引用笔误或原网站自身重复图片（如 `P568` 官网两张扩展表与原 PDF 本身即为同一张图）；以及受 `docs/extraction-rules.md#rule-pdf-conversion-boundary` 严格禁止的 PDF 转换文本清洗、页眉页脚删除、段落重排与导出图片删改。

---

## 二、总体架构目标与契约版本矩阵

根本问题在于：**提取阶段已获得的来源容器结构、逻辑对象身份与绑定证据，在中间模型与交付层被压扁成了“线性标题流 + URL 键资产字典 + 乐观文件存在性验收”。**

**`paper-fetch 10.0.0`** 在同一主版本切换文档结构、论文对象、资产质量和归档交付契约。共享层负责跨来源一致的身份、归属、索引与验收规则。具体模板选择器、控件排除和候选生成留在对应 provider，沿用既有注入点。保留 resolver、抓取状态机、浏览器运行时、全局 HTTP 重试与并发预算、合法访问判定、`ArtifactStore`、两个抓取预设、五种任务用法及 CLI 落盘语义。

| 契约项 | v9 现状 | v10 目标版本 | 兼容性与迁移策略 |
|---|---:|---:|---|
| `paper-fetch` 包版本 | `9.1.0` | `10.0.0` | 主版本不兼容升级 |
| `manifest.json` | `v5` | `v6` | 严格隔离 `<= v5` 派生记录，仅 `reextract` 专用入口可读经核验的旧快照 |
| `sections.json` | `v2` | `v3` | 直接替换，支持显式容器作用域与非连续 `subtree_ranges[]` |
| `objects.json` | 无（旧 `images.json` v1） | `v1` | **彻底废除 `images.json`**，不双写；统一覆盖正文与独立补充材料任务 |
| `acceptance` | `v3` | `v4` | 正交区分对象/义务/文件计数，分离 `observations` 与降级 `issue_codes` |
| `CLI receipt` | `v2` | `v3` | 切换 `object_index_path` 与新版验收摘要 |
| `paper-fetch/asset-receipt` | `v1` | `v2` | 定向补件及 repair 证据统一使用新版对象身份、对象索引摘要和媒体校验事实 |
| `source_snapshot` | `v1` | `v2` | 扩展附属查看页/媒体来源记录；`reextract` 支持 `v1 -> v10` 单向离线重提取 |
| `EXTRACTION_REVISION` | `48` | `49` | 标识新版提取与对象绑定规则 |

---

## 三、核心技术契约设计

### 3.1 文档结构与署名契约（`sections.json` v3 + 多对多结构化署名）

#### 1. 保留真实跨语义嵌套的正反例基准
已从仓库原始来源确认以下**合法跨语义嵌套正例**，重构不得将其强行拆平：
- `10.1038/s41467-018-07899-z`：Methods `#Sec10` 容器内真实嵌套 `Code availability` `#Sec181`（`body` 父节包含 `availability` 子节）。
- `10.1038/s41467-022-32108-3`：Introduction `#Sec1` 内真实包含原位专栏 `#box-Sec2`、`#box-Sec3`。
- `10.48550/arxiv.1406.2661v1`：Conclusions `section#S7` 内真实嵌套 Acknowledgments `section#S7.SS0.SSSx1`。
- `10.1073/pnas.2310157121`：`#acknowledgments` 内真实嵌套 `Author contributions` 与 `Competing interests`（而来自另一独立容器 `#tab-information` 的 `Classifications` 与 `Notes` 绝不能挂入 `Supporting Information`）。
- `10.5194/gmd-17-1-2024`：XML 段落内真实归属的脚注节点。

#### 2. `SectionNode` 模型与父子绑定规则
```text
SectionNode
  section_id: str
  parent_id: str | None         # 绑定完成后必传，根节点为 null
  region: Literal["front_matter", "lead", "abstract", "body", "appendix", "floating_box", "footnotes", "availability", "supplementary", "back_matter", "references", "diagnostics"]
  kind: str                     # 保留具体角色，如 data_availability / code_availability
  source_scope_id: str          # 实际已确认语义容器实例 ID（两个不同 back_matter 容器绝不共用）
  source_selector: str | None
  source_order: int
  language: str | None
  heading: str | None           # 无标题导言/续段为 None 或空串
  source_heading_level: int | None  # 真实来源标题的结构等级，无可靠等级时为 null
  heading_level: int            # 仅决定 Markdown 呈现层级
  continuation_of: str | None   # 仅由提取器在退出内嵌容器恢复父节时显式绑定
  content_ranges: list[TextRange]
  subtree_ranges: list[TextRange]
```

**父子归属硬性规则**（下沉至 `render_source_sections()` 与各 Provider 章节构建器，废除 `bind_section_scopes()` 的全篇无边界猜测）：
1. **显式来源结构优先**：已确认的 DOM/XML 语义容器包含关系（排除普通布局 `<div>`、`article` 根容器及导航壳）直接建立显式 `parent_id`，允许跨 `region`/`kind`。离开语义容器时恢复其真实父级，独立来源容器绝不继承上一容器的标题栈。
2. **隐式标题等级推断四条件**：在缺少显式子容器包裹时，唯有**同时满足**以下四项才允许按标题等级建立隐式父子关系：
   - 相同 `source_scope_id`；
   - 相同 `region`；
   - 处于同一连续标题流；
   - 两节都有真实来源标题及可靠的来源等级，且 `candidate.source_heading_level < current.source_heading_level`。渲染层级、合成的边界标题和无标题块均不参与推断。
3. **区域切换栈清理**：同一扁平容器内发生 `region` 切换时，立即清空当前容器内的**隐式标题栈**，并将父级恢复到**最近的显式来源父级**（而非无条件退回文档根，确保显式 `Methods` 容器内的扁平 `Experimental design [body]` 与 `Code availability [availability]` 同属 `Methods` 且互不误挂）。
4. **续段显式化与空父节保留**：无标题续段仅由提取阶段在容器进出边界显式绑定 `continuation_of`，禁止下游凭相同 `kind + level + source_selector` 猜测；拥有真实子节的语义父节即使无直属正文也必须完整保留。
5. **结构与正文证据分开**。按本节来源角色决定正文证据，不能把父节整棵子树计入正文。Methods 中的代码声明、正文内的附录及后置说明保留位置和角色，退出后恢复原父节。正文引用附录图表时仅增加引用位置。Elsevier `10.1016/j.rse.2026.115369` 中 `f0055` 和 `t0040` 的定义均留在 `appendices`，不得随正文引用前移或重复插入。

**组装与读回**。提取器在本次来源遍历中完成绑定，提交模型前确定父级。没有可靠父级证据时保持独立并保留来源定位，不能借用上一容器。每个 HTML/XML 来源章节的 `source_scope_id`、`region`、`parent_id` 为 v10 必备字段。显式 `parent_id=null` 表示已定根节点。缺必备字段的派生记录不可复用，缺来源标题等级时禁用该节的等级推断，缺语言时沿用 `None`。反序列化、缓存读回和索引生成均不得重新绑定章节。整篇 `body_sections=None` 表示未提供来源章节，沿用组装入口的既有回退。已检查的空序列不能触发 Markdown 重扫。

#### 3. `RenderMap` 唯一正式索引契约
- 废除 HTML/XML 模型路径中 `blocks or _scanned_sections(markdown)` 的回退逻辑，严格区分“无章节模型”与“有模型但无可渲染章节”。
- 扩充 `src/paper_fetch/models/render_map.py`，全程跟踪直属内容起止、无标题块与续段、论文对象（图、图注、结构化表体、表注、单元格图）游标，并在**最终本地资产链接改写与 token 预算裁剪全部完成后**结算区间。
- `content_ranges[]` 记录直属内容，`subtree_ranges[]` 记录自身及真实后代的有序区间并集（支持非连续区间；仅当由单一连续区间构成时才同步提供顶层快捷起止字段）。字节偏移统一采用最终 UTF-8 落盘文件的半开区间 `[start_byte, end_byte)` 并附带 1-based 行号区间。纯无模型文本路径若需扫描，必须显式标记 `index_source="markdown_scan"`。未实际渲染、因预算裁剪而完全移除的章节或对象不得产生虚假位置；部分渲染的对象只记录最终可见范围。`ObjectOccurrence` 必须记录所属交付文件、出现角色和精确区间，正文交叉引用与对象原位分别表达，引用不增加逻辑对象数量。

续段的可见区间并入原父节的直属区间，保留其在子节之后的位置。正文充分性使用裁剪前的来源主文证据。用户预算只改变当前交付的可见区间和截断标记，沿用截断结果不可作为完整全文复用的规则。

#### 4. 多对多结构化署名与原位呈现契约
为完整表达多人共享机构、共同贡献、团体作者、独立地址及无法强行归属个人的资助记录，在 `Metadata` / `ArticleModel` 中建立显式关系记录（保留有序 `metadata.authors` 姓名列表投影）：

```text
AuthorRecord(author_id, display_name, source_order, identifiers[], affiliation_ids[], note_ids[], contribution_ids[], source_selector)
AffiliationRecord(affiliation_id, source_label, text, source_selector)
AuthorNoteRecord(record_id, role, author_ids[], source_text, links[], source_selector)
ContributionRecord(record_id, role, author_ids[], source_text, links[], source_selector)
FundingRecord(funding_id, agency, award_numbers[], recipient_ids[], source_text, source_selector)
```

- **禁止猜测关联**：`note_ids[]` 与 `contribution_ids[]` 分别引用 `AuthorNoteRecord` 和 `ContributionRecord`。允许多人共同关联同一条记录，也允许无法确认个人归属的独立说明保留空关联（`author_ids[]` 或 `recipient_ids[]` 为空）；缺乏原始交叉引用（如 `rid`/`href`/同卡片容器）时原样保留 `source_text`，绝不凭姓名缩写或顺序猜测。结构化记录与 Markdown 原位呈现共享同一来源事实，不得因结构化拆分产生重复说明或遗漏原文。
- 关联 ID 限于同篇论文，双向引用须一致。姓名相同的独立源节点分别保留，独立地址和未指名受资助人的记录允许无关联。缺少可核验关系时保留原文、顺序和链接，读回不得补猜。沿用各 provider 既有署名来源优先级，防止仅有 ORCID 的子集覆盖完整作者列表。
- **三层交付契约**：
  1. **JSON 模型**：完整保存上述结构化列表与关联 ID。
  2. **`body.md`**：保持各出版社来源原位（不把后置作者信息强搬到文首），页头署名/ORCID/作者卡以普通段落或列表呈现（例如 `**J. A. G. Cooper** · [ORCID](...)`），仅当原文存在 `Author information`、`Authors and Affiliations`、`Contributions` 等真实章节标题时才保留该章节标题；**彻底取消为每位作者生成的 `### <作者名>` 伪章节**。
  3. **`sections.json`**：只收录真实章节节点，署名内容归属于所在 `front_matter` / `back_matter` 内容块范围，不进入正文充分性词数/段数统计。

---

### 3.2 论文对象—表示—媒体三层契约（`objects.json` v1）

#### 1. 三层数据模型（采用子对象方案表达独立媒体部件）
为同时支持多清晰度/多格式互斥候选、纯文本结构化表格、多面板独立分图、表格单元格内嵌图以及跨对象合法文件共享，统一采用 **`PaperObject → Representation → MediaFile`** 三层模型，独立分图（`figure_panel`）与表内图形（`table_graphic`）作为带 `parent_object_id` 的子对象建模：

```text
PaperObject
  object_id: str                # 由 (canonical_article_id, provider, kind, canonical_source_anchor) 稳定派生
  kind: Literal["figure", "figure_panel", "table", "table_graphic", "formula", "box", "attachment", "source_data", "decoration", "pdf_extracted_image"]
  parent_object_id: str | None  # 直接所属的来源对象，独立对象为 null
  parent_role: str | None       # 在父对象内的角色，如 panel、caption、table_cell、table_note、box_content
  region: str                   # 遵循所属来源区域，含 abstract、appendix、supplementary
  formula_source: str | None    # 仅公式适用，沿用现有来源分类
  formula_local: bool | None    # 仅公式图适用，由本次实际使用的表示及文件审计确定
  section_id: str | None
  source_anchor: str            # 优先真实 DOM/XML ID 与显式对象键，无 ID 时用稳定容器路径
  source_order: int
  label: str | None             # 短标签，如 "Figure 3" / "Extended Data Table 1"（Markdown 图片 alt 继续使用短标签）
  title: str | None             # 科学短标题（如 Nature 主图 caption 首句加粗标题）
  caption: str | None           # 完整说明/表注
  caption_bound: bool           # 仅在真实图题与目标对象明确关联时为 True；无图题、未绑定及 PDF 导出图为 False
  source_alt: str | None        # PDF 导出图按转换器原值记录
  export_order: int | None      # PDF 导出顺序，不作科学图号
  occurrences: list[ObjectOccurrence]       # 带 artifact 归属、角色（definition / caption / table_body / inline_media / cross_reference）与精确区间
  representations: list[Representation]     # 同一逻辑对象的不同格式或清晰度表示

Representation
  representation_id: str
  role: Literal["structured_markdown", "structured_html", "image", "vector_image", "inline_svg", "attachment_file", "viewer_entry"]
  source_locator: dict          # URL / source_href / click 控件定位，持久化按 §5.2 脱敏
  binding_status: Literal["verified", "ambiguous", "rejected", "not_applicable"]
  download_tier: Literal["full_size", "preview", "unknown"] | None
  preview_accepted: bool | None # 仅 download_tier=preview 时适用
  source_kind: str | None       # 承接原混入 download_tier 的 arxiv_source 等来源方式
  capture_kind: str | None      # 承接 playwright_canvas_fallback / http_direct / browser_download 等捕获方式
  conversion: dict | None       # 承接 source_converted（如 EPS/TIFF -> PNG）转换事实
  acquisition_status: Literal["available", "not_requested", "not_archived", "no_binary_required", "failed"]
  media_id: str | None
  suspected_reasons: list[str]  # 基于目标对象、来源绑定及文件事实产生
  evidence: dict                # 候选核验与失败轨迹

MediaFile
  media_id: str
  path: str                     # archive 为规范化归档相对路径；external 按现有外部路径契约处理
  scope: Literal["archive", "external"]
  sha256: str
  byte_count: int
  real_mime: str | None
  width: int | None
  height: int | None
  verification_status: Literal["verified", "missing", "corrupt", "unverified"]
```

**嵌套对象的归属**

- 通过来源节点、容器和显式引用确定直接父对象。分图归所属图，单元格图归所属表，Box 内图表归所属 Box。表头、数据单元格及表注中的图形保留各自定位，单元格图留在单元格中。标题、说明、脚注及关联链接按源序随对象交付，不为普通说明另造下载对象。
- 先识别公式节点及其备用图片，再按图表结构分类。图注、表注或单元格内的公式仍为 `formula`，通过 `parent_object_id` 和 `parent_role` 标明所属图表和位置，禁止重复生成主图或 `table_graphic`。Annual Reviews `10.1146/annurev-control-090419-075625` 的 `eq-075625-124.gif` 至 `127.gif` 仅在 Figure 3 图注中出现。公式布局表不产生数据表对象。
- 图文摘要留在摘要，附录图表留在附录。对象的归属由定义位置确定，交叉引用不改变父对象、区域、下载范围或主图主表计数。同一对象的不同表示共享身份，清晰度只由 `download_tier` 表达。`viewer_entry` 只提供发现入口，只有表页链接时保留题注及链接并注明尚未取得表体。
- 保留现有 `decoration` 诊断与分项计数，仅在 `all` 范围按原策略处理，不计入科学对象数及严格正文资产条件。不得把无法分类的已确认论文内容降为装饰或静默丢弃。

#### 2. 八类来源结构的分类与计数示例

| 来源结构形态 | `PaperObject` 建模 | 主图数 | 主表数 | 正文二进制媒体义务 |
|---|---|---:|---:|---:|
| 单幅图（同时存在原图与预览候选） | `1 figure`（2 个互斥图像 `Representation`） | 1 | 0 | 1 |
| 四幅独立图像节点组成的分图（如 arXiv `S3.F1` 用 `<table>` 布局 4 个 SVG） | `1 figure` + `4 figure_panel` 子对象 | 1 | 0 | 4 |
| 单张位图内部绘制 a–d 四个子面板 | `1 figure`（严禁凭图注文字或视觉猜测拆分为 4 个义务） | 1 | 0 | 1 |
| 纯文本结构化 HTML/XML 数据表 | `1 table`（`structured_markdown` 表示，`no_binary_required`） | 0 | 1 | 0 |
| 整表位图（如 ACS `gr8`/`gr9` 无 `<table>` 的 `.table-wrap`） | `1 table`（图像 `Representation`） | 0 | 1 | 1 |
| 数据表含 N 张独立表内图（含 `<th>` 与 `<td>`；如 RSC `10.1039/c4sc02365j` Table 2 含 18 张 `<td>` 图和 1 张 `<th>` 图） | `1 table` + `N table_graphic` 子对象（该例 N=19） | 0 | 1 | N（该例 19） |
| 补充区整表位图（如 Nature `Extended Data Table 1`，表页 + 表图） | `1 table`（`region="supplementary"`，合并 `viewer_entry` 与图像 `Representation`） | 0 | 0 | 正文 0（请求补充下载时为 1） |
| PDF `pymupdf4llm` 导出图片 | `1 pdf_extracted_image`（`caption_bound=false`） | 0 | 0 | 单列 PDF 导出交付计数 |

- **身份合并与共享不变量**：不按标题（如 Copernicus `10.5194/gmd-17-1-2024` 存在多个合法同名 `Table 1`）、文件名、SHA-256 或单一 URL 盲目合并独立源对象；同一对象的原位入口、弹窗与独立表页/图页通过显式 DOM 引用或已核验链接关联为同一 `PaperObject` 的不同表示；表内图归属覆盖表头、数据单元格及来源明确关联的表内图形，响应式图片、`srcset`、`picture/source`、modal 和 gallery 中同一图形的替代表示不得重复生成独立子对象；不同 `PaperObject` 共享同一 URL 或 `MediaFile` 时各自保留独立身份、标题与绑定证据，同时移除 `delivery/asset_audit.py` 将重复 `source_url_sha256` 直接判为冲突的旧逻辑。
- **定向获取（`fetch-assets` / `targeted_assets`）与独立补件回执（`asset-receipt` v2）语义**：保留 `--asset-id`、`--asset-url`、`--kind` 三种互斥选择方式；`--asset-id` 使用新版稳定对象 ID，选择父 `figure` 或父 `table` ID 时自动展开其下需要二进制媒体的子对象（`figure_panel` / `table_graphic`），选择子对象仅处理该子对象，父子同时命中时按实际交付对象去重。图注、表注及单元格中的公式沿用独立公式选择语义，不因选择父图表重复下载。`--kind figure` 和 `--kind table` 对每个匹配的父对象应用同一展开规则，`--kind formula` 按公式对象选择；选择纯文本 `table` 返回明确的 `no_binary_required` 而非下载失败；按 URL 选择时按源顺序返回所有匹配的独立对象。定向补件回执（`paper-fetch/asset-receipt` v2）和独立 `repair` 证据以原始 `reading_owner` 的 `run_id`、`record_id`、`index`、`object_index_sha256` 及 `object_id` 绑定来源，并记录实际表示、文件大小和 SHA-256，禁止以单一 URL、路径或旧 `image_index_sha256` 替代新版对象归属核验；补件不修改原快照和原始验收结果。
- **正文与独立补充材料统一 `objects.json` 及独立注册表能力**：
  - `--target paper` 输出 `objects.json`（`inventory_scope="paper"`，记录实际执行的 `asset_profile` 与补充材料发现完成状态）；
  - `--target supplementary`（含 `index` 与 `download` 模式）同样输出 `objects.json`（`inventory_scope="supplementary"`）及 `supplementary.md`；
  - 废除 `diagnostics.json` 中作为第二套事实账本的私有 `supplementary_inventory`，`article.assets` 与 `supplementary.assets` 仅作为统一对象注册表上的只读筛选视图；
  - 统一对象注册表可脱离完整 `ArticleModel` 独立构建，支持仅索引、独立附件、按需获取、缓存读回及离线回放；对象发现范围和二进制下载范围独立表达，不得因 `asset_profile=none` 自动丢弃已确认的可索引对象。

#### 3. 来源发现、呈现、请求和归档范围

| 范围 | 判定依据 | 交付结果 |
|---|---|---|
| 来源发现 | provider 实际检查的区域、来源对象和明确的附件入口 | 注册表保留已确认对象及发现状态。未检查不得报告为已确认空，也不为补齐索引额外开启抓取路线。 |
| 可见内容 | 当前任务、`include_supplementary` 的有效值、参考文献选项及 token 预算 | 各文件只记录实际可见位置。关闭补充内容时，从正文和对应渲染资产中排除补充区，不能在尾部再次追加。 |
| 请求范围 | `target`、`asset_profile`、provider 已有筛选和附件操作 | 正文 `none` 不请求媒体，`body` 只请求该模板的正文资产，`all` 按既有规则扩展到附录、随文材料及其他适用资产。独立附件任务只处理附件范围。 |
| 实际归档 | `artifact_mode`、交付义务及文件审计 | 仅实际文件进入物理计数。策略禁存、未请求、无需二进制和下载失败分开记录。已落盘文件可有质量嫌疑。 |

附件发现遵循[各来源明确的附件范围](docs/extraction-rules.md#rule-supplementary-discovery-explicit-scope)。Source Data 保留原类别和目录，Extended Data 归补充区，普通数据可用性链接不能自行升级为附件。正文预算裁剪不取消已请求的媒体义务。显式仅索引时只验收发现，不创建下载义务。

---

### 3.3 独立图页、表页与弹窗候选的四重核验契约

废除 `figures.py:extract_full_size_figure_image_url()` 无归属读取 `twitter:image`/`og:image` 及遍历全页 `<img>` 的共享实现，覆盖三条生产调用链：
1. **Springer/Nature/SpringerLink/BMC 专用图页与表页链路**（`_springer_assets.py`、`_springer_tables.py`）；
2. **Browser workflow 图页预发现与下载链路**（Royal Society、Annual Reviews、PNAS、Science、AIP、AMS、IOP、RSC、MDPI、T&F）；
3. **通用 HTML 候选下载链路**（Oxford Academic 独立 `ProviderClient`、IEEE、arXiv、The Innovation）；
4. **保持既有禁用与专用策略不变**：ACS、Wiley、Elsevier HTML 继续禁用独立浏览器图页发现；Cambridge、Frontiers、PLOS、Copernicus、Elsevier XML 迁移至新对象/证据模型并保留各自经验证的候选生成逻辑。

#### 四重独立验证准则

1. **论文归属（Article Binding）**：核验请求页、最终落地页与目标论文 canonical URL / DOI / 出版商专属文章号的一致性；允许来源证实的 CDN 跨域与动态签名 URL，不要求图片 CDN URL 字符串必须包含 DOI。
2. **对象归属（Object Binding）**：必须具备至少一项正面绑定证据——原位对象显式指向该已核验查看页、显式 DOM 引用（`id` / `aria-controls` / `data-id` / XML `rid`）、独立查看页中的目标专属图形容器（如 Royal Society `.figure-wrapper .fig-section .graphic-wrap`，天然隔离 OneTrust 等站点组件）、或 Provider 规则证实的同一媒体对象标识。**注意：禁止要求查看页路径序号等于显示图号**（如 `Extended Data Fig. 5 -> /figures/8 -> Fig8_ESM.jpg`，`Extended Data Table 1 -> /tables/2 -> Tab1_ESM.jpg`）。
3. **媒体候选归属（Media Candidate Binding）**：
   - 禁止全页无作用域 `<img>`/`<source>` 兜底；禁止未经目标对象独立证据支持直接采用 `twitter:image` / `og:image`。
   - 多分图共用同一查看页时，可缓存查看页 HTML，但**禁止按查看页 URL 缓存单一选图结果**，须按目标子对象逐一匹配。
   - 请求原始签名 URL 时原样发送，不剥离或重排签名参数；最终重定向响应仍须通过 MIME、字节及来源一致性校验。
4. **清晰度分级（`download_tier`）正面证据契约**：
   - `full_size`：仅限 ① 分层来源中已核验的原图/高清端（如 Springer `/full/` 且最终响应核验通过），或 ② **同时满足四项正面证据的单源正式媒体**（出自已确认原位正式图形节点 + 与目标对象明确对应 + 模板契约证明为正式交付表示 + 无已知预览/缩略/限宽替代证据，如 arXiv 官方 LaTeXML 图/内联 SVG、JATS/Copernicus 原生图形、PLOS `size=large` 正式图）。
   - `preview`：明确已知的缩略图、限宽衍生图或原图失败后的预览回退。**Springer 专项修正**：`/lw536/`、`/lw685/`、`/lw850/` 等限宽路径一律定性为 `preview`（即使来源仅提供该路径亦为 `preview`）；修复 `_springer_tables.py` 将 `/lw536/` 写入 `full_size_url` 的缺陷，统一优先尝试同一媒体对象的 `/full/` promotion，`/full/` 核验通过标 `full_size`，回退限宽图则按尺寸阈值记为 `accepted_preview` 或 `fallback_preview`，且归属同一 `table` 对象绝不产生重复记录。
   - `unknown`：`binding_status="verified"` 且文件内容有效，但缺乏足以确认清晰度层级的正面证据。

---

### 3.4 质量审计、统一 Acceptance v4 与 PDF 边界契约

#### 1. 正交计数与状态转换真值表
- `object_counts` 按来源区域和对象类别统计独立对象。主图、主表只计所属区域内的父图表，分图和表内图另列。
- `media_obligations` 按本次请求分别列出正文与附件等范围的二进制交付义务。同一义务有多个候选时只结算一次。`BodyAssetCounts` 只投影适用的正文义务，排除补充区图表和公式、纯文本表及装饰。摘要和附录沿用各模板的资产选择范围，不能因正文交叉引用提升为正文义务。
- `media_files` 按实际落盘文件计数。两个已独立核实的对象共用一个文件可满足两项义务，同哈希的两份实际文件也不能被合并计为一份。

在正文、身份、输出及其他适用条件均合格的前提下，下表描述单个已请求正文媒体义务对整体验收的影响。`accepted_preview` 与 `fallback_preview` 是由 `download_tier="preview"` 和 `preview_accepted` 联合确定的验收分类。Provider 既有更严格策略继续优先，包括 PNAS 仅允许原图、Wiley/Oxford 预览回退降级及规范公式位图的既有接受规则：

| 最终绑定或状态 | `download_tier` | `preview_accepted` | 有效目标媒体 | 普通请求 | `--require-local-body-assets` | `--require-full-size-body-assets` |
|---|---|---|---|---|---|---|
| `verified` | `full_size` | 不适用 | 是 | `complete` | `complete` | `complete` |
| `verified` | `preview` | `true` | 是 | `complete` | `complete` | `degraded` |
| `verified` | `preview` | `false` | 是 | `degraded` | `degraded` | `degraded` |
| `verified` | `unknown` | 不适用 | 是 | `complete`（记录 `observations`） | `complete` | `degraded` |
| `ambiguous` | 任意 | 不适用 | 否 | `degraded` | `degraded` | `degraded` |
| `rejected` | 任意 | 不适用 | 否 | `degraded` | `degraded` | `degraded` |
| 最终下载或文件验证失败 | 不适用 | 不适用 | 否 | `degraded` | `degraded` | `degraded` |
| `placeholder_suspected` 未解除 | 任意 | 任意 | 未核实 | `degraded` | `degraded` | `degraded` |
| 策略禁存的 `not_archived`，已审计且无其他问题 | 不适用 | 不适用 | 仅远程 | `complete` | `degraded` | `degraded` |

先结算每项义务的最终表示，再套用表格。绑定冲突、文件失败及占位嫌疑优先于清晰度。取得合格替代表示后，先前拒绝的候选只保留尝试诊断。已请求的实际下载全部失败且无有效目标媒体时，`asset.status="failed"`，合格全文的 `overall="degraded"`。疑似占位单独计入 `placeholder_suspected`，不得仅凭嫌疑累计下载失败。`not_requested`、仅索引、`no_binary_required` 不产生下载义务。策略禁止归档的已请求正文媒体记 `not_archived`，保留严格条件判断，禁止用于掩盖实际下载或文件验证失败。`--require-full-size-body-assets` 隐含严格本地要求。

#### 2. 任务成功条件与退出码

以下适用于无其他错误的单篇 `fetch`。保留既有身份、访问、内容、输出及来源验收优先级。媒体结果不改写 `has_fulltext`。由统一 acceptance 和 `evaluate_request_satisfaction()` 计算结果，CLI 不另作判断。

| 请求 | 达到目标的条件 | 结果与退出码 |
|---|---|---|
| 正文任务 | 已验收全文，且适用的随文附件目标满足 | 正文缺失或附件目标未满足，退出 1。仅正文媒体降级或严格要求未满足仍保留全文，`overall=degraded`、`target_satisfied=true`，退出 0。 |
| 支持随文附件的正文 `all` | 同篇身份已核验、发现完整。确认 `empty` 或 `peer_review_only` 可通过。有材料时按操作验收。 | 发现不完整或要求下载的材料未交齐时保留全文，`target_satisfied=false`，退出 1。 |
| 独立 `supplementary` | 同篇身份已核验、发现完整且有适用材料，按操作验收，满足时退出 0 | 无适用材料、发现不完整或下载未交齐均退出 1，不声明已取得全文。 |

- `index` 只验收发现。独立附件的 `asset_profile=none` 或 `artifact_mode=none`，以及随文 `all` 的 `artifact_mode=none` 走此操作。发现不完整单独报告，不计为下载失败。
- `download` 要求每项应交材料的绑定和文件校验通过。若补充图表最终仍有占位嫌疑，即使文件完整也不得计入已核验交付。保留物理文件、对象绑定和嫌疑原因，附件验收降级，`overall=degraded`、`target_satisfied=false`，退出 1。此规则同时适用于随文及独立下载。未请求的补充对象不影响正文任务。
- 合法共享或已获得合格替代表示时按实际交付验收，不因早先诊断拒绝成功。复用、续跑和离线重提取遵循相同条件。`lookup --verify-assets` 只读报告文件和对象状态，不追改原验收和退出结果。

#### 3. 跨区视觉审计、物理校验解耦与 `observations` 分离
- **跨区重复视觉内容审计**：按 `(object.kind, object.region)` 正交审计；所有 `figure`、`figure_panel`、`table`（位图表示）无论位于 `body`、`abstract`、`appendix` 还是 `supplementary`（Extended Data），统一纳入全篇跨区域重复 `sha256` 检查。若两个独立科学图表引用不同来源媒体标识却落盘相同字节且缺乏来源显式共享证据，一律触发 `duplicate_sha256` -> `placeholder_suspected`；`table_graphic`（不同单元格可能合法复用相同化学结构/符号）、同一对象的多处引用、不同编号同内容普通附件、以及原网站本身即明确共享同一媒体 URL 的对象不误判为抓取错误（若原站本身异常重复如 `P568`，记录客观异常证据且不声称对象内容已独立核实）。
- **物理文件完整性与对象质量嫌疑分离**：物理文件完整性、对象绑定可信度和清晰度分别核验。`placeholder_suspected` 属于对象与媒体表示（`Representation.suspected_reasons`）的质量诊断，不直接改变共享 `MediaFile` 的物理完整性状态（防止污染其他合法引用同一文件的对象）。疑似占位不得计为已核验的正式原图，亦不得仅因质量嫌疑删除或改写来源文件。跨区域审计记录全篇完整诊断，但只有**本次请求范围内**受影响的对象参与验收降级。公式位图继续遵守现有针对尺寸与重复哈希的专用例外。
- **`observations` 与 `issue_codes` 解耦**：由于 `_overall_status()` 在 `warning_codes` 非空时会把 `complete` 降为 `degraded`，新增不影响验收等级的 `observations` 字段承载纯复核事实（如 `tier_unknown`、普通静态 CDN 路径等）；真正影响资产可信度的问题继续进入 `issue_codes`。
- **公式质量显式关联**：废除 `quality/formulas.py` 中 `zip(article.assets, diagnostics)` 的位置硬配对，统一改为按显式 `object_id` 关联。依据[现有公式规则](docs/extraction-rules.md#rule-preserve-formula-image-fallbacks)按实际使用的来源公式计数，同一公式多候选只计一次，结构化表达成功不计备用图片。原生图片仍计入 `formula_fallback_count`，仅当 `formula_source=native_image` 且所用本地文件通过真实性、占位及质量审计时，才以 `formula_local=true` 免除该项公式降级。转换回退、被拒绝的 TeX 和来源不明的图片保留既有诊断，缺少证据不得升级。缺失仍计入 `formula_missing_count`。严格原图条件独立判断。对象索引、公式诊断及 manifest、receipt 中的公式摘要须可按同一组对象核对。

#### 4. PDF 转换边界契约
- 在 `src/paper_fetch/providers/_pdf_common.py` 中取消 `f"Figure {len(assets) + 1}"` 虚构科学图号，将转换器导出图像统一登记为 `kind="pdf_extracted_image"`、`caption_bound=false`、保留转换器原始 `source_alt` 与 `export_order`，在 `acceptance` 中单列 PDF 导出文件完整性计数（`caption_bound=false` 本身不触发额外降级）。
- **红线重申**：不修改 PDF Markdown 原文与图片 alt，不筛选、删除、合并或重排导出图，不利用页码/尺寸/邻近文本推断图号，不新增任何 PDF 版面或转换质量验收。

---

### 3.5 历史归档版本隔离与 `source_snapshot` v1 单向离线升级

1. **派生交付产物硬隔离**：`v10` 的 `archive` reuse、batch resume、archive fallback、`lookup`、`repair` 及定向资产复用仅接受符合 `v10` 对应任务契约的产物。正文阅读归档须核验 `manifest` v6、`body.md`、`sections.json` v3 与 `objects.json` v1；独立 `supplementary` 归档须核验 `manifest` v6、`objects.json` v1 与 `supplementary.md`，不得要求其存在正文章节索引；其他非全文任务、失败记录及未请求产物按各自适用契约处理。自动扫描时排除不兼容旧记录（彻底杜绝旧版虚假 `complete` 覆盖新版 `degraded`），显式指定旧 manifest 时返回明确的版本不支持错误，仅 `reextract` 专用来源导入入口例外。完整保留跨 run `reading_owner` 所有权核验与相对路径契约。
2. **`reextract` 专用单向导入（`source_snapshot` v1 -> v10）**：
   - **允许读取**：通过完整性与所有权核验的旧主文档及附属 HTML/XML/JSON/PDF 输入（注意识别 v1 快照已经过脱敏处理的事实）、原始 `acquired_at`、来源 URL、provider、DOI、表示类型及原请求参数。旧 manifest 仅用于定位、核验证据和记录溯源，普通归档读取器不接受旧格式。
   - **禁止继承**：旧章节树与范围、旧对象分类/图号/`asset_id`、旧 `download_tier`/质量/补充材料完整性结论及旧 `acceptance`（旧验收等级仅记入 `reextracted_from` 溯源元数据）。
   - **旧本地媒体文件核验复用五条件**：① 路径与所有权合法；② 大小与 SHA-256 与归档证据一致；③ v10 从来源重新发现了对应 `PaperObject`；④ 存在足以核实该文件归属目标对象的正面证据（旧 `asset_bindings` 仅作待核验定位线索）；⑤ 按 v10 规则重新计算 `download_tier`。
   - **离线铁律与来源链溯源**：缺失可选查看页快照时仅使用可核验表示并诚实报告清晰度/未核实状态；缺失必需主来源或成员校验失败时明确报错；全程禁止联网、禁止启动浏览器、禁止触发历史回退、禁止覆盖来源 run、快照或历史主文件。新结果使用独立 `run_id`，沿用真实来源所有者的 `acquired_at`，通过 `reextracted_from` 关联原始 `reading_owner`、快照 SHA-256、来源提取修订号及历史验收等级；成功导入时输出 v2 快照及全新 v10 派生产物，按原请求重新验收，包括补充图表占位嫌疑规则。缺少可验证快照时终止导入，不从历史 Markdown 反推来源。
3. **`lookup --verify-assets` 重构**：按 `target` 区分正文查验（核对 `body.md`、`sections.json` v3、`objects.json` v1 及 `reading_owner`）与独立 `supplementary` 查验（核对 `objects.json` v1、`supplementary.md`、身份与文件证据，禁止冒充已验证全文）；废除将正文资产本地数与附件本地数简单相加对比物理文件数的旧 `_asset_checks()`，改为按 `PaperObject` 交付义务与 `MediaFile` 绑定逐项对账。

---

## 四、十六条强制工程不变量（实施与代码审查红线）

1. **版本隔离**：v10 不双写 `images.json`，不保留旧派生模型兼容推断。旧产物不得进入 v10 的 reuse、resume、archive fallback、lookup、repair 或定向资产复用。仅允许 `reextract` 专用入口单向读取通过核验的旧来源快照。
2. **章节归属**：显式来源结构优先，允许真实跨语义嵌套。只有同一来源容器、同一区域、同一连续标题流中的真实标题可以按来源等级推断父子关系。显示层级不能参与绑定。无标题节点不得充当隐式标题父节。区域切换时清空当前隐式标题栈，恢复最近的显式来源父级。
3. **索引准确性**：HTML/XML 模型路径必须通过渲染游标生成最终位置索引，禁止通过扫描最终 Markdown 标题重建来源章节树。直属范围与子树范围分别记录，支持非连续区间。
4. **署名保真**：署名、机构、ORCID、通讯、作者注记、贡献和资助按来源显式关联并原位呈现。禁止生成人名伪章节，禁止依据姓名、缩写或语义猜测人员关联。
5. **对象身份**：统一采用 `PaperObject → Representation → MediaFile`，分图、表内图、图表中公式和 Box 内图表保留直接父对象及角色。不同来源对象允许共享 URL 和文件，任何归档、复用及合并路径不得覆盖独立来源身份。
6. **对象分类**：结构化表格、整表位图、表内图、布局表承载的多分图及公式布局表必须依据真实来源结构分别建模。纯文本表格必须进入对象索引，不产生二进制下载义务。
7. **计数正交**：科学对象数量、实际媒体交付义务和独立物理文件数量分别统计。按来源、可见、请求和归档范围分别核对。同一对象的替代表示不得重复计算，补充区图表及公式不得计入严格正文资产条件。
8. **候选归属**：独立图页、表页、弹窗和重定向响应须核实论文归属、对象归属和媒体归属。禁止使用无归属证据的全页图片或社交元图作为目标媒体。
9. **清晰度**：`full_size` 必须具备正式来源正面证据。已确认限宽表示属于 `preview`。已核验归属但清晰度未知的媒体属于 `unknown`，可以满足普通本地交付，不能满足严格原图要求。已有 provider 特殊策略继续生效。
10. **质量审计**：媒体质量按对象类型和语义区域独立审计。来源允许的共享文件不得误判或删除。未解决的对象归属冲突不得通过完整验收。要求下载的补充图表仍有占位嫌疑时保留文件和诊断，附件目标未满足。仅供复核的 `observations` 与影响验收的 `issue_codes` 分离。
11. **统一交付**：正文与独立附件任务使用同一 `objects.json` 契约。manifest、receipt、lookup、repair、复用及来源回放必须以同一对象与媒体绑定事实为依据。
12. **快照升级**：v1 来源快照仅允许通过离线重新提取生成全新 v10 产物。不得继承旧派生内容和质量结论。来源不完整或证据不足必须如实报告，禁止联网补齐、篡改原快照或触发历史回退。
13. **PDF 铁律**：PDF 转换文本与所有导出图片保持原样，仅取消无来源依据的科学图号声明，将导出图片明确标记为 `pdf_extracted_image` 和 `caption_bound=false`。禁止新增任何 PDF 转换质量修复、图题推断、专项 fixture 补齐或排版保真验收目标。
14. **来源证据**：HTML/XML 修复必须依据正常提取入口和原始来源正反例验证。历史产物、当前回放、当前线上重新采集样本和人工构造变体分别记录，不得相互冒充。禁止词面黑名单、尺寸一刀切、哈希删重和原文科学内容改写。
15. **工程边界**：不新增外部依赖，保留现有状态机、两个抓取预设、五种任务用法、resolver/provider adapter、合法访问约束、缓存与归档所有权、安全校验及统一 acceptance。未经明确跨路径证据不得扩大为全局执行策略调整。
16. **验收纪律**：所有受影响路径必须核对来源、最终模型、序列化往返、可读交付、对象索引和验收结果。更新 golden 基线前逐项核对变化，不允许批量接受新输出替代来源验证。发布前执行仓库规定的完整 unit、integration、golden、版本一致性和对应 build/install 终验。

---

## 五、分阶段实施路线（P0–P8）与受管浏览器取证规范

### 5.1 P0–P8 实施阶段与完成门禁

内部按阶段模块化推进，但对外交付契约一次性切换，避免在代码库中并行维护新旧两套可写资产模型：

| 阶段 | 核心任务与涉及模块 | 阶段完成门禁 |
|---|---|---|
| **P0 证据冻结与缺页取证** | 对齐 Desk 审计记录、当前磁盘产物与仓库 golden 存档；按下方取证规范使用项目受管浏览器补齐缺页代表样本（`P5564`（`sub 25`）、`P5540`、`sub 23`、其余扩展表重复论文 `sub 3/4/6`、PNAS 播放器/表内图代表页、Science 许可/资助/推广入口代表页、Springer 双重编号代表页）。 | 按 E1–E4 记录来源、版本、正常入口及实际经过的选区、清理、组装和渲染路径。来源未证实的个案保留为线索，不能据此制定模板规则。 |
| **P1 v10 核心模型与 Schema** | 在 `models/schema.py`、`models/codec.py`、`manifest.py`、`workflow/acceptance/models.py`、`delivery/contracts.py`、`source_snapshot.py` 中定义 `SectionNode`、结构化署名与贡献记录、`PaperObject → Representation → MediaFile`、新版计数与 `observations` 字段及版本矩阵全部新 schema（`manifest` v6、`sections.json` v3、`objects.json` v1、`acceptance` v4、`receipt` v3、`asset-receipt` v2、`source_snapshot` v2）。 | 逐项标明新增行为字段的作用域、必填性及缺失行为。核对模型往返和缓存读回，验证旧派生记录拒绝与来源导入隔离。 |
| **P2 章节结构、署名与渲染游标** | 重构 `extraction/markdown_render/sections.py`、`models/sections.py`、`models/render_map.py` 及各 Provider 章节构建器（重点清除 `_springer_sections.py` 作者伪章节）；落地显式容器 + 四条件隐式栈 + 区域切换恢复显式父级 + `RenderMap` 结算 `content_ranges[]` / `subtree_ranges[]`。 | 核对空父节、续段、无标题块、跨区域嵌套及 Elsevier 附录。改变渲染等级不改变来源父级。多人共享机构、未指名资助、ORCID 及真实作者信息节原序保留，署名不增加主文计数。 |
| **P3 统一对象与媒体注册表** | 重构 HTML/XML 对象发现与归并，PDF 仅调整导出资产登记，打通正文与补充材料双管道（`extraction/html/assets/*`、`providers/supplementary.py`、`_springer_downloads.py`、`_acs_html.py`、`_pdf_common.py` 等）；覆盖 §3.2 的八类示例及嵌套关系（含纯文本表、`figure_panel`、`table_graphic`、`pdf_extracted_image`）与 `label`/`title`/`caption` 分离。 | 核对同 URL 独立对象、同一扩展表的多表示、纯文本表、RSC 三表中 2/19/37 张单元格图、Annual Reviews 图注内公式及 Box 内图表。相同对象在各交付物中的绑定一致。 |
| **P4 候选归属与清晰度核验** | 废除无归属 `extract_full_size_figure_image_url()`，在 Springer 专用链路、Browser workflow 与通用 HTML 候选下载（含 Oxford Academic）落地四重核验；修复 `_springer_tables.py` `/lw536/` 优先级与分级；剥离 `download_tier` 中的 `arxiv_source` / `source_converted` / `playwright_canvas_fallback`。 | 页眉 SVG、未经目标对象独立证据支持的社交元图、OneTrust 组件及跨图跳转候选无法晋升；具有明确对象绑定证据的合法媒体、Royal Society 签名变化、分图共用查看页及 Springer `/full/` promotion 正常通过。 |
| **P5 质量审计、Acceptance 与交付产物切换** | 重构 `quality/assets.py`、`quality/formulas.py`（显式 ID 关联）、`workflow/acceptance/*`、`workflow/rendering.py`、`delivery/receipts.py`；正式写出 `sections.json` v3、`objects.json` v1（含 `paper` 与 `supplementary` 作用域）、`manifest.json` v6、`receipt` v3、`asset-receipt` v2、`source_snapshot` v2，移除 `images.json` 与 `diagnostics.json` 私有 `supplementary_inventory`。 | 覆盖 §3.4 正文媒体表与任务成功条件。核对公式计数、合法共享、跨区嫌疑、合格替代、未请求及仅索引。随文和独立下载均验证嫌疑未解除时文件保留、目标未满足及退出 1。 |
| **P6 工作流闭环与快照单向导入** | 迁移 `targeted_assets.py`（`fetch-assets` 父子对象展开与纯文本表 `no_binary_required`）、`delivery/{archive*,image_reuse,supplementary_reuse,asset_audit,batch_resume,lookup,source_snapshot,manifest_io}.py`、`providers/_replay.py`、`cli/{repair,reextract,subcommands}.py`；实现 `reextract` 对 `source_snapshot` v1 的单向离线升级与五条件媒体核验复用。 | 旧版归档严格按任务契约隔离不回退污染；跨 run `reading_owner` 与 `asset-receipt` v2 正常；`lookup --verify-assets` 按对象义务对账通过；`v1 -> v10` 仅 `reextract` 可读，经核验后离线生成新结果。验证缺快照、成员损坏和媒体证据不足，确认无网络、无浏览器、原件未变。 |
| **P7 Provider 局部模板问题清理** | 依据 P0 固化的当前入口证据，精准修复 Springer 有序列表双重编号、Science 空 `License information`（保护 `ady3136` 有内容反例）/ 资助受资助人关联 / `Bio-protocol` 控件、PNAS 表格展开按钮及播放器/表内图边界（若 P0 证实 `P5540` 存在 Springer HTML 选区误判则一并局部修复）。 | 每项修复从正常入口用来源正反例核对最终模型及 Markdown。同一 provider 的其他现用模板或回退分支若也决定同类内容取舍，核对同一条规则，保留混合容器中的相邻研究内容。 |
| **P8 全量验证、文档同步与迁移接入说明** | 运行完整并行测试套件与发布前检查，逐项人工核对变化的 golden 基线，同步 `docs/extraction-rules.md`、架构文档、CLI/SKILL 说明与版本号一致性检查；提供新版契约迁移说明及 Desk 下游接入要求（Desk 主库批量重建、下游程序修改和正式库存量切换作为独立迁移任务执行）。 | 使用仓库 `.venv/bin/python` 执行完整并行 unit、integration、golden 验证及 `.venv/bin/python scripts/sync_version.py --check`，运行 `scripts/dev-preflight.sh --with-golden`；发布候选按 `docs/deployment.md` 完成适用的 build/install 终验（涉及 macOS 适配边界时遵守仓库相应契约和验证要求）全部绿灯。 |

### 5.2 P0 缺页受管浏览器取证规范

1. **合法链路**：统一走项目现有受管浏览器运行时、HTTP 传输层与合法访问链路，不绕过访问控制或付费墙，不用截断预览页推断对象不存在。
2. **双态留存与元数据**：同时保存原始 HTTP 响应与受管浏览器渲染后 DOM（分别标注来源类型），完整记录请求 URL、最终 URL、HTTP 状态码、文章身份标识、目标对象定位及精确采集时间戳。
3. **附属视图完整捕获**：对涉及图表异常的样本，一并捕获影响候选选择的独立图页（`/figures/N`）、独立表页（`/tables/N`）、弹窗 payload 及实际返回的媒体字节与响应头。
4. **安全脱敏、签名边界与历史隔离**：请求执行期间保留原始签名 URL 及参数顺序；持久化的取证记录、快照、索引、日志、诊断与响应头均须严格通过仓库既有脱敏规则（禁止落盘 Cookie、`Authorization` 头、`storage_state` 或可复用会话凭据，敏感签名仅保留安全身份投影或不可逆摘要，无法安全保存的输入明确记录回放能力限制）。新采集页面必须显式标注采集日期，与 Desk 历史运行产物分开存放，不将当前线上页面冒充历史抓取现场。

---

## 六、最终验收门槛与 Desk 文献库迁移策略

### 6.1 硬性验收标准
1. **实盘缺陷复现阻断**。下列样本按 P0 取得的来源验收，缺失历史原页时标明当前重采或同篇变体，禁止宣称已复现历史选图分支。`P5564` 类异常重放中，期刊页眉 SVG 不得被绑定为目标图或用于满足媒体交付义务（若未取得合格替代表示，不得通过完整验收；若成功取得符合请求要求的真实目标图片，则按统一验收规则正常判定）；4 篇 Nature 中经核实属于同一扩展表的入口与表图，每篇仅登记为 1 个补充表对象，不能仅凭同名合并；`sub 23` 主文子树不再吞并后置作者信息，页头不再出现人名三级标题。
2. **正反例双向守恒**：Nature Methods 内 `Code availability`、Introduction 内 `Box`、arXiv 结论内 `Acknowledgments`、Science `ady3136` 非空许可节、Royal Society 动态签名图页、同 URL/同 SHA 合法独立对象及 `P568` 原站重复表图反例全部符合预期契约。
3. **按范围核对交付**。以 `objects.json` 的来源身份为依据，核对适用的模型、Markdown、章节索引、manifest、回执、补件证据和 `lookup --verify-assets`。同一范围内对象与媒体绑定一致。裁剪、仅索引、未请求和共享文件造成的数量差异须可逐项解释。至少核对完整预算与受影响的裁剪输出，验证序列化往返和缓存读回后的内容、位置、充分性与验收结论。
4. **任务结果**。同一组跨区重复图表分别核对普通正文、随文下载、独立下载及仅索引。正文媒体嫌疑只降低已合格全文的等级。要求下载的补充图表若仍有嫌疑，文件和诊断保留，随文及独立下载均为 `target_satisfied=false`、退出 1。明确共享、合格替代及未请求的补充图表不得引发该失败。
5. **历史隔离**。常规入口拒绝旧派生记录。经核验的 v1 快照仅通过 `reextract` 离线生成新归档，禁止沿用旧验收或覆盖旧文件。
6. **测试与基线纪律**：遵循仓库并行测试规范执行完整 `tests/unit`、`tests/integration`、`tests/golden` 及 `scripts/dev-preflight.sh --with-golden`；任何 golden 基线更新均从原始 HTML/XML 受影响区域独立核对值、归属与顺序，严禁批量盲目覆盖快照。

### 6.2 Desk `mining_workflow` 文献库迁移路线（作为独立下游迁移任务执行）
待 `paper-fetch 10.0.0` 通过全部门禁发布后，Desk 文献库按两条路径升级至统一的 `sections.json` v3 + `objects.json` v1 契约，并使下游 `mining_workflow` 切换至读取 `objects.json`：
1. **具备完整 `source_snapshot` v1 的归档**：直接批量调用 `paper-fetch reextract` 单向离线升级生成 `v10` 产物；对于缺少原图证据且下游明确要求高清文件的条目，依据严格原图要求重新核验并执行定向补取（若现存索引缺少必要候选发现证据，则另行使用合法在线获取链路补采，不得假设普通 `--missing` 会自动升级已满足普通请求的预览图）。
2. **无原始快照的历史归档（`8.4.3–9.0.1` 存量及关闭了快照的 25 篇 Nature 批次）**：在独立 `v10` 归档目录中开启 `--save-source-snapshot` 分批重抓；新旧归档物理隔离，下游核验并切换至新版产物后停止使用旧派生索引，历史原件及异常取证材料保持不变。
