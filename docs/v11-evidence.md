# 内容保真核对记录

## M0 固定来源与判据

原版本 10.0.0，提取修订 52。按[逐篇清单](v10-52-corpus.tsv)逐份重算了 22 家平台、185 个 DOI、200 条模板记录中的 218 个来源文件的 SHA-256，全部相符。清单中同一记录的多份输入按原顺序配对，保留独立测试、全篇回放与仅索引回放的区别。下表中的构造来源见 [fidelity_sources.py](../tests/support/fidelity_sources.py)，均按无预算上限、正文全量、保留书目、未要求下载媒体核对，个别行单列请求。样本定位使用文档顺序，代码下标从零开始。归档和构造样本的结论分别记录。

| 项 | 输入与独立判据 | 修订 52 的结果或注入点 | 门禁 |
|---|---|---|---|
| F01 | JATS_CONTROL 的 body/T1 与 floats-group/T7，HTML_CONTROL 的 #s3 和下载入口 | 共存时正文与资产仅有 T1。另从账本与提取结果同时去掉相邻区域 | G1 |
| F02 | HTML_CONTROL 的 #s1 下 Menu、Subscribe 和两个独立同文段，JATS_CONTROL 的 xref.tail | 通用清洗删除前两项，未选到主根时连同 aside 和隐藏内容一起丢失。另分别注入重复、顺序、边界和尾文缺失 | G2 |
| F03 | HTML_CONTROL 的嵌套、续段和独立附录，Science adl5889 的结构化摘要 | 代码注释会新建 References 节。Desk 结构化摘要实际登记为后置材料 | G4 |
| F04 | JATS_CONTROL 的 a1→i1/i2、a2→i2、两条 ORCID、共同贡献与无个人 ID 的资助原文 | 原回放保留两个 ORCID 和单位原文。注入错边、缺人、资助人臆测及短标题和日期覆盖 | G2、G4 |
| F05 | Nature #28、#240 独立表页的四段和两段 | 分别被截到第一段。保留题目清空内容也是缺表体 | G3 |
| F06 | SCIENCE_GROUP 的 A 跨两个观测，Desk 两个越界样本和 Golden adm9732 | 预处理把两行压成一个 10 20。另按原始行组与表头独立核对，区分可恢复和真实冲突 | G4 |
| F07 | 将 JATS_CONTROL 的 T7 原样移入 body/sec，观察首格的两个 p、相邻格的列表、图片公式和链接 | 产生 1020、零公式回退、相对地址未解析 | G2、G4 |
| F08 | arXiv 公式布局、T&F 子标题、Silverchair 弹窗与表注 | 布局载荷必须保留。等价网格合并，另加的独立脚注必须单独交付 | G1、G3、G4 |
| F09 | PLOS 原始 table-wrap 与 JATS_CONTROL 的 T7 | 位图和结构化表有相同父对象，旧索引漏结构化表示。另分别移除位图、拆分父对象及错用位图状态 | G3 |
| F10 | Nature #28 Extended Data Table 1 的主文和附件入口，另构造相同 URL 的独立来源 | 502 后出现两个失败对象。成功、未请求、失败应保持同一身份，错绑媒体应失败 | G3、G5 |
| F11 | ASCE、SICI、WILEY_REF、JATS_CONTROL 的 r9 和 Desk 表题 | 右括号丢失、半边实体、7. 变 1.、可读引用丢失 DOI 和标题年份。另对照公式原编号与辅助层 | G2、G4 |
| F12 | 双字节字符和表体、外链、围栏代码，改索引后重新算摘要 | 缺区间、串表、悬空章节及错列声明可读回，围栏与外链被错认 | G3、G5 |
| F13 | 同一模型按完整、190 和 155 token 回放 | 表、公式、链接、代码和列表可被裁断，续段可指向已裁掉的父节 | G5、G6 |
| F14 | #94 的 18 份源文件及附件、PNAS 两个电影，索引和下载两种请求 | 只认 14 份、漏电影，独立下载缺失文件仍计为本地 | G1、G5、G6 |
| F15 | 正常、未知、多模板缺项和跳过深度规则 | v4 接受多余保真字段，不能证明已执行。新契约逐门禁验证 | G6、深度 |
| F16 | 同一正文重评资产、并发写入和 XML 模型往返 | 重评可丢故障，XML 变 HTML。按文件和历史适用范围核验 | G6 |
| F17 | URL 矩阵参数、SICI、术语、局部口令和边界不明凭证的构造输入 | 旧版误拒部分可安全保存来源。校验局部替换、拒存和未请求三种情形 | G6 |
| F18 | 旧快照仅绑定 14 个候选，另移除媒体或子页 | 原流程继承缺件。核对离线重发现、来源不变、获取时间和出处 | G1、G5、G6 |

AMS 的 11 篇中，10 篇在原始 `.reference .citationText` 含 SICI 地址。逐篇对照解码后的不同标识符共 64 项，其中 63 项可在旧正文找到单边转义。另一项是 mwr-d-24-0060.1 的 Levine 1959，来源可见值和正文均使用百分号编码，作为保留对照。

Desk 按原 418 条唯一记录核对。只读复制后，413 份主来源、193 份表页、3,830 份媒体与关联清单等共 6,914 份文件通过摘要复查。另两条缺可回放主文，三条受限。逐项路径、摘要、请求与输出定位留在本地 `failures/v11/desk/`，不作为持续集成输入。

## 两篇 Springer 原件的表页补证

2026 年 12 月 31 日（北京时间）按旧 HTML 的正式公开链接另行取证。两篇原始归档均只提供了表页入口。仅回放历史文件时，四次查看器请求都缺少已归档响应，G3 报告四个 `table_body_missing`。原件与该结果均保留。

| 原始论文 | 另取原件后核对的事实 | 最终文件 |
|---|---|---|
| [10.1038/s41586-020-1941-5](https://www.nature.com/articles/s41586-020-1941-5) | 第 1 个表页提供 JPEG，预览为 850 × 1001，原图为 2125 × 2503。另取两张正文图和一份 PDF 补件。 | `objects.json` 中表仍是单一对象，保留查看器和位图。正文引用原图一次。全篇共 4 个本地文件。 |
| [10.1186/s40359-026-04991-8](https://link.springer.com/article/10.1186/s40359-026-04991-8) | 三个表页的 HTML 表依次有 7、18、9 个物理行和 28、288、54 个原始单元格。另取一张正文图和一份 DOCX 补件。 | 三张表均有独立表体和原始格位，结构状态均为 `exact`。全篇共 2 个本地文件。 |

四个表页和七份媒体的公开请求均返回 HTTP 200。网页在保存前按快照规则脱敏，分别记录原响应与保存件摘要。仅补齐表页和表图时，两篇仍各有 3、2 个 `media_evidence_missing`。五份其他实物也逐件核验后，两篇沿相同入口重提取，经模型序列化往返，按 `all` 档核对正文、表格、对象索引和实物，G1–G6 均无未决项。独立补证及分步报告位于本机 `failures/v11/desk/fresh/golden/`，未覆盖 Golden 归档或预期。

## 共享表格与 B、C、E 批的迁移核对

以下记录对照[路线与模板识别](../src/paper_fetch/extraction/fidelity_templates.py)中的第 1 版规则。主文、独立页与其他响应各用自己的来源路径。表内所列归档编号是[回放清单](v10-52-corpus.tsv)中的 DOI 尾段，按同一行的原文件和摘要复核。除单列媒体请求外，这里核对保留全部书目、无正文预算上限的模型和正文。下载实物及其他请求的结论按各自交付记录判定。

### 物理表与文内位置

[表格清单](v11-table-evidence.tsv)逐份记录路线、模板、原件路径、SHA-256 和按文档顺序判定的角色。`pipe_bodies_52` 仅定位旧版曾交付管道表的 51 篇 HTML。62 条 HTML 记录还覆盖 13 篇的 549 个公式布局表、20 个弹窗副本及其他非数据用途。22 份 XML 有 98 个表对象和 102 个结构化部件，其中 Copernicus 45 个对象、Elsevier 23 个、Frontiers 6 个、PLOS 24 个。

- HTML 经 `source_objects.read_table_fields`、XML 经 `xml_tables.read_xml_table` 进入 [table_grid.table_parts](../src/paper_fetch/extraction/table_grid.py)。每个单元格调用 `rich_text.read_blocks`。注册表中的 `PaperObject(kind="table")` 持有题文、各 `TablePart`、脚注和插入次序。[table_fragment](../src/paper_fetch/extraction/table_parts.py) 从物理格生成管道表、语义 HTML 或带未决标记的原行。读回使用同一份对象记录。已删除 `LogicalTable` 及其独立编解码、`MarkdownTable`、字符串替换和把跨度副本当物理格的测试路径。
- [原件回放](../tests/golden/test_table_evidence.py)按节点定位行组、格值、跨度、表头与各网格的顺序。[来源与文件检查](../src/paper_fetch/workflow/acceptance/table_fidelity.py)用原始行序和占用列核对各物理格，又按对象索引的 `table_body` 区间读取实际文件，分别验证绑定、位置与内容。[独立故障](../tests/unit/test_table_fidelity.py)覆盖交换表头、覆盖空格位、丢失列表及改写公式。Science 的 `adm9732` 和 `adf5041` 分别验证可恢复跨度与未解冲突，冲突时保留原行与原声明。
- [PLOS 入口的构造用例](../tests/unit/test_v11_xml_tables.py)将单格的两段 `10`、`20` 拼为 `1020`，另将纯 MathML 的 `x` 改为 `y`。仅损坏文件时 G5 检出，模型和文件同时损坏时原 XML 在 G2、G4 检出。这两项为局部故障注入。另以[整篇原件与变体](../tests/golden/test_jats_object_contents.py)核对同一表的结构化表示和位图、表号的 DOI、多段表体前后的公式、说明和署名。表题的独立译文保留自己的顺序，交换两个 `part_id` 会触发 G4。
- [CLI 入口](../tests/integration/test_source_delivery.py)在 F05、F07 检查独立表页缺失网格、段落边界、相对链接和公式诊断。[F08](../tests/integration/test_mirror_delivery.py)在 Oxford 互为副本的两张网格中，删除仅见于弹窗的脚注。[F09、F11](../tests/integration/test_table_reference_delivery.py)改变结构化表示的定位、表内图片归属或原编号。每项核对实际文件、交付状态和后续读取。

### 各路线的入口与证据

HTML 主文由各家选择原始区域，按同一来源会话生成章节、书目与对象。原件检查先按 [publisher_regions.py](../src/paper_fetch/workflow/acceptance/publisher_regions.py) 区分正文、栏目和控制项，再按 [publisher_citations.py](../src/paper_fetch/workflow/acceptance/publisher_citations.py) 核对每条书目的来源位置、可见片段、明确标签和 DOI。各家共用[受控用例](../tests/unit/test_v11_publisher_regions.py)。命中 `.table-modal table` 或 `.table-overflow > table` 时分别附加 `silverchair-modal` 和 `inline-tables`。恢复同一网格前先查原行与单元格，独立脚注须另有去向。

| 批次、路线与主模板 | 正常入口和已删除的旧路径 | 原件核对及最小变体 |
|---|---|---|
| B　`elsevier/xml_api`　`elsevier-xml` | `_article_markdown_elsevier_document.build_article_structure` 读取 `sections`，由 `read_elsevier_sections` 处理文内对象。`xml_formulas.read_xml_formula` 选择原生 TeX、MathML 或位图，保留标签和局部诊断。删除另存图表字典、二次扫描公式与逐段 Markdown 替换。 | 15 份 XML 中有 9 份含表。[专项回放](../tests/golden/test_elsevier_markdown.py)还核对 `e-component` 的原始标签和 `alt-text`。按 `tgroup`、`colspec`、`namest`、`nameend`、`morerows` 和原 `entry` 查位。以 [CALS 变体](../tests/unit/test_elsevier_markdown.py) 验证多组中只有一组出错、重叠列、图形公式和缺图诊断。 |
| C　`oxfordacademic/direct_html`　`silverchair-oup` | `_oxfordacademic_html.extract_markdown` 处理 `.chapter-para`、图注和引文，删除 `_render_tables`。 | [7 份 HTML](../tests/golden/test_oxfordacademic_provider.py)中 `nwae442` 的图注保留内联 TeX 与图锚点。变体按两个网格原位置核对题文和多条表注，元书目单独核对大小写与年份。 |
| C　`aip/browser_html`　`silverchair-aip` | `_aip_html.extract_source_markdown` 读取 `.article-section-wrapper`，图与附件从注册对象取用。删除平行的资产范围提取器。 | [3 份 HTML](../tests/golden/test_aip_provider.py)中 `5.0129134` 的四个原图链接与预览分开核对。[标题徽标和元书目变体](../tests/unit/test_aip_provider.py)保留邻接原文。 |
| C　`acs/browser_html`　`silverchair-acs` | `_acs_html.extract_source_markdown` 从 `.article-section-wrapper` 和 `.mixed-citation` 读取，删除 `render_acs_table` 与单独资产扫描。 | [4 份 HTML](../tests/golden/test_acs_provider.py)保留 `acsomega.3c06992` 的原表。[变体](../tests/unit/test_acs_provider.py)检查图像候选、引文和附件范围，另将资助号及图号与原字段逐项核对。 |
| C　`royalsocietypublishing/browser_html`　`silverchair-royal` | `_royalsocietypublishing_html.extract_markdown` 从 `.article-section-wrapper` 读取，删除表题重写、公式替换和引文补号。 | [7 份 HTML](../tests/golden/test_royalsocietypublishing_provider.py)含 `rsif.2019.0334` 的表格。仅有检索工具的引用区按原 `citation_reference` 查证，保留 DOI 原值。[同图源变体](../tests/unit/test_royalsocietypublishing_provider.py)验证两个独立图注仍各有对象。 |
| C　`rsc/browser_html`　`silverchair-rsc` | `_rsc_html.extract_markdown` 从 `.article-section-wrapper` 及 `.js-splitview-ref-list` 读取，删除图表和公式的 Markdown 占位替换。 | [4 份原件](../tests/golden/test_rsc_provider.py)复核 239 条引用、116 图和 217 格。另改动同一引文内的链接、移去显式编号、互换两条记录和更改公式上下标。正文媒体档已复核，归档中另有 6 项仅记录链接的附件，不能计为已取得实物。 |
| C　`annualreviews/browser_html`　`annual-reviews` | `_annualreviews_html.extract_markdown` 读取 `.articleSection`，按署名面板上标关联单位，按文首星号关联共同贡献。删除独立的表格生成、表注拼接和二次解析图注。 | [5 份 HTML](../tests/golden/test_annualreviews_provider.py)共 12 名作者、7 项单位声明。[文首声明](../tests/golden/test_publisher_source_fidelity.py)核对两位共同贡献者和一次可见原文。对照章内菜单与正文，[变体](../tests/unit/test_annualreviews_provider.py)复核跨度表头和图注内图片公式。 |
| E　`iop/browser_html`　`iop` | `_iop_html.extract_source_markdown` 处理 `.wd-jnl-art-full-text` 或 `.article-text`，明确书目共用 `html_citation`。移除单独媒体扫描、旧元书目拆分和人名标题节。 | [4 份原件](../tests/golden/test_iop_provider.py)共 25 张作者卡、28 项单位声明、15 个 ORCID、6 个邮箱和 4 个明确通讯声明。[槽位回放](../tests/golden/test_november_extraction_audit.py)核对空记录在内的原始位置。`aa9f73` 第 54 槽 DOI 含 `;2`，核对原值、规范值、可见文本和编码目标。变体另核实研究注记只保留一次。 |
| E　`innovation/official_html`　`innovation`、`innovation-landing` | `InnovationClient.fetch_raw_fulltext` 登记原响应，`section.section1` 或 `section.section2` 与 `landing.html` 的摘要、书目共用来源会话。地学原件另有一幅图文摘要及四条公众摘要，能源原件的同名面板为空。删除二次字符串化引文和独立图片列表。 | [2 组落地页和 JSON 响应](../tests/golden/test_innovation_html_replay.py)按资源分开核对。[最小变体](../tests/unit/test_innovation_provider.py)保留 `.td1` 标号、`.td2` 斜体和链接，删除记录及截断 DOI 分别触发 G2、G4。 |
| E　`cambridge/browser_html`　`cambridge-core`、`cambridge-document` | `_cambridge_html.extract_markdown` 读取 `.body .sec`。同次导航的 `subresources/main-document.html` 有原始 TeX 时按公式身份关联，移除独立图像重扫。 | [2 篇原件](../tests/golden/test_cambridge_provider.py)中 `jfm.2024.1175` 对照 557 个 TeX 位置、83 个显示公式标签和 550 个有真实地址的位图，7 个模板占位不计下载物。[变体](../tests/unit/test_cambridge_provider.py)验证同名冲突、不同文章及关键词分隔。 |

### 文内锚点、署名与历史版本

Elsevier 的 15 份 XML 有 125 个 `float-anchor`。图表定义紧随锚点所在语段，保留交叉引文与其尾文。[原件检查](../src/paper_fetch/workflow/acceptance/xml_objects.py)按原 `refid`、定义、插入位置和序号核对。修复了四篇的五处位置，涉及 `j.edumed.2018.09.002`、`j.jhydrol.2021.126210`、`j.rse.2024.114346` 与 `j.rse.2025.114648`。其中 `114346` 正文的图 2 定义在列表前，图 3 在第二项中，分图字母 `b` 仍在引文旁。[最小反例](../tests/unit/test_elsevier_markdown.py)仅把定义移到列表后，G4 在原锚点检出错位。

[Silverchair 署名核对](../src/paper_fetch/workflow/acceptance/silverchair_byline.py)从原卡片、脚注指向、声明段落和完整姓名查验两端关联。ACS 的 `jacs.6c10062` 有三名作者共用同一贡献说明，Royal Society 的 `rsif.2019.0334` 有两名。AIP 的 `5.0188905`、`5.0260731` 和 Oxford 的 `gaaf013` 由声明中的唯一全名关联。`nwae442` 的缩写仅保留原文。[受控用例](../tests/unit/test_publisher_attribution.py)另查重名与错绑。RSC 四份历史页没有卡片，按原始 `citation_author` 后相邻的 19 项单位声明核对 16 名作者。ACS 两份历史页有两条检索链接指向卷期，文章 DOI 取同项明示的出版标识，保留独立引文链接。

[IOP 和 Annual Reviews 署名核对](../src/paper_fetch/workflow/acceptance/publisher_attribution.py)另读未改动的卡片、邮箱、ORCID、作者元数据及相邻单位。共用机构地址中的邮箱不推断个人身份。旧版 IOP 两篇摘要末的 BibTeX、RIS 导出控件按原结构排除。Annual Reviews 的 `annurev-neuro-062111-150343` 旧版有四个关联媒体落地页，按原文 2、1、4、3 的顺序保留链接。另有一份 PDF 附件和四个视频文件，按下载入口分别核验。

批 C 与 IOP 七家共 34 份现行 HTML 和 25 份历史 HTML 经来源入口、模型序列化和交付文件回放，另四份 PDF 原件和 AIP 的一份 PDF 回退单列。原件中的检索按钮、重复网格与公式位图各按关联关系核验。上述变体能证明对应的触发条件，来源缺件及未命中模板仍按各自证据记载。

## A、D、E 批的文章页、查看器与接口响应

下表覆盖八条路线。主文样本计数来自本机 `failures/v11/templates.tsv`，共 87 篇。IEEE 两条路线有同篇原件，另行记录复用关系。表页、图页和 Desk 记录单列。[模板识别规则](../src/paper_fetch/extraction/fidelity_templates.py)版本为 `1`，在原始资源上判定。登录提示、接口状态或同站其他模板均不能证明某篇具备深度覆盖。

各入口在改动前用 [DocumentSources](../src/paper_fetch/extraction/source_ledger.py) 保存原始资源。作者、出版信息及准入判断只读原件，正文在可编辑副本中保留来源位置。验收独立读取原始区域、段落、控件和物理单元格，将其与模型及交付文件的位置逐项对应。表中“原件”指按该入口实际回放的已存响应。“变体”只证明相应触发条件。

| 批次、路线和模板 | 正常入口与移除的处理 | 已核对的原件和变体 |
|---|---|---|
| A　`springer/direct_html`　`nature` 23 篇、`springer-link` 3 篇 | `_springer_html._extract_attempt` 识别文章体和站点，`_springer_tables` 从主文入口关联 `springer-table` 子页。Extended Data 和 Source Data 按原始分区及控件定位。移除只取首个网格、把表格 Markdown 写回页面及按媒体地址合并对象的处理。 | [原件](../tests/golden/test_springer_html_tables.py)另有 Desk 381 份主文和 193 个已存表页。[F05](../tests/integration/test_source_delivery.py)按来源顺序核对 `#28`、`#240` 的全部部件，并注入只剩题文或缺个别部件的故障。[F10](../tests/integration/test_attachment_delivery.py)验证未请求、502 和成功时身份相同，两个原始入口使用同一响应时仍有两个对象。 |
| A　`science/browser_html`　`atypon-science` 14 篇 | `_science_sections.extract_source_markdown` 从 `#bodymatter` 或原始内容容器读取编辑导语、作者摘要及独立段落。混合声明保留原段位置和分段序号。删除重复图像扫描、声明重解析和书目纯文本中转。 | [原件](../tests/golden/test_science_source_sections.py)含 2 个结构化摘要模板和 2 个内联表模板。另核 Desk 16 份，含 `adl5889` 的折叠表行。[F03](../tests/integration/test_abstract_delivery.py)检出摘要角色、标题和致谢父节错位，同时保留编辑导语、独立短摘要及真正的续段。 |
| A　`pnas/browser_html`　`atypon-pnas` 13 篇 | `_pnas_html.extract_source_markdown` 读取正文、分类列表、附注和作者卡。仅合并可按同篇标识和内容证明的侧栏副本。移除从元素 ID 构造可见公式号和单独扫描图像的分支。 | [原件](../tests/golden/test_pnas_source_sections.py)含 3 份内联表，另核 Desk 16 份。`1915921117` 保留两组数据可用性声明，`2621377123` 保留分类层级，`2629360123` 按播放器与下载控件核对 PDF 和两个 MP4 的发现。媒体可得性逐件判定，[F14](../tests/unit/test_attachment_fidelity.py)对照缺一件、错件与仅请求索引。 |
| D　`mdpi/browser_html`　`mdpi` 9 篇 | `_mdpi_markdown.extract_markdown` 读取 `.prose-article` 或 `.html-body`，延迟公式和折叠机构均定位到同篇页面状态。移除旧的表格投影、专属 MathML 转换及图像复扫。 | [原件](../tests/golden/test_mdpi_provider.py)含 7 份内联表。`s23010001` 按原小节核对公式、术语和显式列表标号。`w15040758` 的机构有 4 条可见、6 条折叠，按脚本位置和字段指针核对。[署名核验](../src/paper_fetch/workflow/acceptance/attribution_fidelity.py)检出指针错误及正文与模型同时改写。 |
| D　`tandf/browser_html`　`taylor-francis` 6 篇 | `_tandf_html.extract_source_markdown` 从 `.hlFld-Fulltext .NLM_sec` 和原控制链接关联 `tandf-figure`、`tandf-table`。删除按旧合并矩阵重建表格和手工展开公式的处理。隐藏公式需与可见公式的标识和内容对应。 | [原件](../tests/golden/test_tandf_provider.py)另有 36 幅图页及 14 份表页。2 篇出现 `list-layout`。[F08](../tests/integration/test_tandf_lst_replay.py)沿浏览器入口检查 `table.listgroup` 子标题和正文顺序，分别注入误作数据表、整段缺失与丢第二行。 |
| E　`ams/browser_html`　`ams` 11 篇 | `_ams_markdown.extract_source_markdown` 读取 `.section.border-bottom`，按原图标识和链接关联弹窗。移除专属行内 Markdown、手写 MathML 转换和段落合并。 | [原件](../tests/golden/test_ams_provider.py)核对署名字段冲突、伪代码的 U+2003 缩进和脚注号。[三种公式载体](../tests/unit/test_ams_provider.py)检查图注中的公式仍归原对象、位置可读回。 |
| E　`ieee/rest_html`　`xplore` 8 篇 | `_ieee_html._extract_ieee_html` 读取 `#BodyWrapper` 或 `#article .section`，分别登记落地页、书目和多媒体响应。删除独立图片发现和书目借用正文文本的处理。 | [原件](../tests/golden/test_acquired_ieee_inputs.py)的 8 组书目数依次为 60、15、41、51、16、22、23、46。`RITA.2026.3668995` 主文没有引文行，已存两页 API 响应中的第 30 条为相同副本，合并后与声明的 41 条一致。[F01](../tests/integration/test_attachment_delivery.py)同时删除多媒体响应、请求记录和发现结果，仍由原落地页检出。 |
| E　`ieee/browser_html`　`xplore` | 受管浏览器的文章 DOM 进入同一 `_extract_ieee_html`。删除从仅含状态的响应通知生成正文的不可达分支，保留访问预算、响应状态与错误契约。 | [同篇浏览器原件](../tests/golden/test_ieee_browser_fidelity.py)以 `TBME.2024.3434477` 的 DOM、HTTP 证据和两个书目页核对 51 条书目、两条公式和最终文件。删标题、删公式诊断和丢一条书目分别触发对应问题。浏览器未读取响应正文。 |

### 署名、附件与安全回放

[署名对照](../tests/unit/test_attribution_fidelity.py)从作者卡片和原始互引核对作者、单位、邮箱、共同贡献及其两端。13 篇 Wiley 的 138 张卡片按原位置保留 CRediT 和其他独有字段。同名卡片、多人共用说明、姓名缩写和明确关联分开处理。跨机构错绑、交换 ORCID、漏掉共同贡献者均有反例。

[附件发现](../src/paper_fetch/extraction/attachment_ledger.py)由随文、独立任务和离线重提取共用。[F01、F10、F12、F14、F18](../tests/integration/test_attachment_delivery.py)从原始控件检查索引行、结构表、位图和独立附件的归属及可用性，核对 CLI 回执、manifest、交付文件及 lookup。仅请求索引时无需下载。离线从已核实的原始输入重新发现，逐件复用可核实的文件，保留未恢复项与原获取时间。

[F17](../tests/integration/test_body_redaction.py)在正常 HTML、XML 和表页入口核对明文 URL、可见链接与目标、格式标记隔开的口令和句中凭据。局部口令仅替换值，URL 保留公开参数的原顺序和 SICI 的 `;2`。下载用的临时签名与公开阅读地址分开处理。无法安全保存的原件拒存，按是否请求快照判定 G6。另有[诊断日志](../tests/unit/test_page_diagnostics.py)和[快照篡改](../tests/unit/test_source_snapshot.py)对照。

Desk `#309`、`#353` 的历史主文快照缺失。2026-12-30 21:58 UTC 再次通过普通公开 GET 取得 `s41467-023-39205-x` 主文及 `s41467-024-51305-w` 主文和一份表页。原始响应只在内存中用于核对，安全快照分别检查 2,333、3,879 个字段。两篇经正常生产与离线重提取的完整 Markdown 逐篇字节相同。此次新证据摘要在本机 `failures/v11/desk/m5_body1.jsonl`，不能补证历史页面的实际内容。

## 按 Provider 独立提取迁移（2026-12-31）

本节接续以上历史记录。原有 G1–G6 和模板结论仅适用于当时的实现。

### 基线及接口

- 起点为 `a5391e230763f2d4da9fb7ba4837e95207ee44bd` 加工作区。无暂存改动，885 项修改、19 项删除、82 个未跟踪文件。仓库外 `~/paper-fetch-baseline.URW7iDd8/` 保存 HEAD、完整状态、两份二进制补丁、未跟踪及在场路径清单、工作树 tar 和 SHA256SUMS。tar 比对通过。恢复时可解到空目录并按 status 确认删除项。首次测试在解包副本 original 中使用同一 conda 环境运行。
- 沿用 ProviderBundle、ProviderContent 和来源章节入口。Section.segments、ObjectRegistry、TablePart 是正文、对象与表部件的依据。保留 Fragment 和 RenderMap 的最终字节定位。Provider 声明附件控件和特殊引用规则，DocumentSources 固定原件、顺序和来源位置。交付与判级仍归统一工作流。
- 首次 unit 4495 通过、2 失败。失败为 manifest schema 未同步及 T&F 公式图配对的独立证据检查。两项均在迁移前出现。
- 首次 integration 960 通过、10 跳过、1 失败。副本最初缺少被忽略的 `.formula-tools`，接入工作区同一工具目录后，`tests/integration/test_frozen_delivery.py -k real_rejected_tex` 两个分支均通过。工具目录仅用于本地测试，未加入工作树副本。
- 首批共享契约检查使用 `PYTHONPATH=src PYTEST_XDIST_AUTO_NUM_WORKERS=5 .venv/bin/python -m pytest tests/unit/test_provider_catalog.py tests/unit/test_attachment_fidelity.py tests/unit/test_springer*py tests/unit/test_elsevier*py -q`，286 项、94 子项通过。核实附件候选、注册、入口和对象表格关系后启动 Science。后续各家记录中的 pytest 均指上述项目解释器和默认并行方式。

### 第一批及 Atypon

- Springer `direct_html`，Nature、SpringerLink、新闻。沿 `_extract_attempt` → `_springer_markdown` → sections / tables / assets，附件角色、清理及公式常量、参考文献 DOI 回退归本家。复用登记和网格算法。Nature `s41586-020-1941-5` 的六段分属四段正文与两段图注，逐项检查混排和 JSON 往返。只读运行 `PYTHONPATH=src:. .venv/bin/python /tmp/springer_desk.py`：#28 表 1 四部件各 4 格、#240 表 2 两部件 66 和 91 格，逐格核值、跨度、上下标、表注、10 个链接和字节切片。#28 另一表页历史失败，按失败回放。#94 的 18 个控件对应六扩展图、两附件、十源数据，14 个文件摘要可核，MOESM3–6 缺件。专属 `pytest tests/unit/test_springer*.py tests/golden/test_{springer*,nature*}.py tests/integration/test_{nature*,springer*}.py -q` 180 通过、15 子项通过。未声称逐篇重新验证全部 Desk。
- Science `browser_html`。站点选区、刊头和简单表尾缺格策略由 science.py 声明，走 `_science_sections.extract_source_markdown`。与 PNAS 共用 Atypon 控件函数。核读 16 份 Desk，补正历史范围：adl5889 原件无表，实测四项结构摘要及其父节和附件。adk5737 的 21 行精确，adf5041 的 10 行保留原始冲突与列映射诊断。abj3309 两份原件 T3 早期四行末格缺失、后期十九行有引用，核对格位和切片。A 跨 10/20 两行是最小变体。专属 `pytest tests/unit/test_science_{provider,reference_loading,source_sections}.py tests/golden/test_science_source_sections.py -q` 53 通过。
- Elsevier `xml_api` 与 `browser_html`。API locator 与内部链接前缀归适配器。ScienceDirect 的两种 Appendices 包装及其表格使用显式区域标记，修复 j.rse.2025.114648 七图及 j.rse.2026.115369 一图一表所在附录的归属。15 对原件经 ElsevierClient.fetch_result 两条单源路径核对 271 个节的 ID、父节、顺序，617 个直属段，125 个浮动和 9 个内嵌位置。j.rse.2024.114346 的 f0015、f0010 在两格式的顺序相反。两条路线均按 Table A.1 索引切出 20 行 14 列含上下标的内容。专属 unit、integration 的 elsevier 选择 187 通过，`pytest tests/golden/test_elsevier_html.py -k final_acquisition` 15 通过、1030 子项通过，`-k appendix_table_index` 两项通过。
- PNAS `browser_html`。pnas.py 显式绑定站点选区及 Atypon 附件。2322622121 核对空角格、两组三列合并、单位和表体切片。只读 `/tmp/pnas_desk.py` 核对 2611696123 的 11 行 8 列、78 个物理格，Biome area 原始 rowspan=6 按两行表头解释为 2。2629360123 两个视频和 PDF 对应三个附件，未下载。专属 `pytest tests/golden/test_pnas_source_sections.py tests/unit/test_attachment_fidelity.py -q` 31 通过。

### JATS 三条 XML 路线

- PLOS `_extract_xml_payload → parse_plos_xml → parse_jats_xml`。显式绑定 JATS 附件和 PLOS 年份规则。8 份 XML 有 285 条 ref、24 个双表示表及 24 个附件，0218513 核对 18 项及 33 处正文引用、地址、次序和切片。多表体和 floats-group 为变体。PLOS 与 JATS 定向 pytest 51 通过，年份回调复核 4 通过。
- Copernicus `_extract_xml_payload`。显式绑定 JATS、出版年份与 natbib 标签。8 份 XML 核对 635 条书目（84 条 natbib、21 条仅有访问日期）、60 图、45 个单 tgroup 表及五个附件入口。多 tgroup、浮动表是变体。专属 `pytest tests/unit/test*copernicus*.py tests/unit/test_jats_problem_fixes.py -k copernicus` 35 通过，`pytest tests/golden/test_{copernicus_provider,frozen_artifacts,jats_problem_fixes}.py -k copernicus` 22 通过。
- Frontiers `_frontiers_xml` 复用 JATS 并显式绑定附件。两篇 NLM 2.3 原件各节中 9 图 6 表的 position=float、引用、切片和 7 个附件逐项检查。fmars.2023.1101972 有接口文档，fpls.2020.01216 六项只有落地页证据。双 tbody 是变体。`pytest tests/unit/test_frontiers_provider.py tests/golden/test_frontiers*.py -q` 30 通过。

## 按修订后的 §2、§5、§6 重新盘点（2026-12-31）

### 中断点与分组

- 保留上节基线。旧备份七项 SHA-256 均相符。另在仓库外 `~/paper-fetch-checkpoint.85c9dc2O/` 保存同一 HEAD 下的状态、两份二进制补丁、未跟踪文件与在场路径清单、工作树 tar 和摘要。无暂存，888 项修改、19 项删除、91 个未跟踪文件。tar 与现场逐文件比较通过，七项摘要复查通过。上次 Golden 停在 98%，无完成结论。旧定向日志 u2、i2 分别有 1、8 项失败，需从当前树重跑。
- 以注册表的 22 家 24 路为范围。修订 52 清单 218 个文件引用（209 个路径）与表格清单 84 行逐项摘要匹配。真实来源按 manifest 的样本和资产来源核对，Innovation 的 JSON 由同 DOI 落地页的 articleId 与 POST 采集记录关联。AIP `1.39658` 仅有 Main abstract，剔除。独立于旧清单的两份 Nature 正文 `s41467-021-21079-6`、`s41586-024-08252-9` 有明确 DOI、研究章节和既有回放，另算摘要。IEEE 的 TBME 浏览器 DOM 按独立 provenance 复核，与 REST 是同篇。
- Desk 418 条中 413 份历史主文、193 份表页摘要相符。三条受限、两条历史缺主文不计。#309、#353 另采的两篇按 `m5_body1.jsonl` 与 `body-proof-20261231` 七份文件逐项核实，单列为后补。Springer 原 26+381 去重 404，另加两篇 Nature 专项和两篇后补。共 617 条主文输入、614 个路线与 DOI 组合、598 个 DOI。历史变体、同篇旧采集、子页、落地页和 PDF 不重复计篇。用于复核的逐件定位、SHA-256 与分组见本机 `failures/provider-20261231/sources.tsv`。全部存量按已接触的回归证据处理。
- 以下列出已有模板和本轮需要验证的差异。末列来自已知原件中的引用或链接，是定向候选，未表明已取得全文。同篇两路共同分组。先确认原件，再按结构缺口选用候选，另留未用于设计的论文。新采集和原始响应的安全保存摘要分开登记。

| Provider | 路线 | 存量 DOI | 结构与缺口 | 候选 DOI |
|---|---|---:|---|---|
| springer | direct_html | 408 | Nature 研究、新闻和外表，多部件和源数据已有回归，SpringerLink 仅 3 篇，补 BMC 和跨刊模板 | 10.1186/s12859-018-2079-4、10.1186/s12889-023-15757-x |
| elsevier | xml_api | 15 | CE 浮动锚与附录，另核列表和 CALS | 10.1016/j.heliyon.2024.e28106 |
| elsevier | browser_html | 15 | ScienceDirect 的附录包装、图表和段落顺序，按 HTML 自身核对 | 10.1016/j.rse.2024.114511 |
| science | browser_html | 30 | 14+16，结构摘要、跨行冲突与折叠行 | 10.1126/sciadv.aax1396 |
| pnas | browser_html | 29 | 13+16，表头显式空格、单位及视频入口 | 10.1073/pnas.2120309119 |
| plos | xml | 8 | JATS 双表示表、浮动对象与附件 | 10.1371/journal.pone.0166895 |
| copernicus | xml | 8 | JATS/OASIS 多表体、后置正文和标签 | 10.5194/gmd-9-1937-2016 |
| frontiers | xml | 2 | NLM 2.3，补跨刊、年代、接口附件与浮动结构 | 10.3389/fclim.2022.933091、10.3389/fimmu.2022.829525 |
| oxfordacademic | direct_html | 7 | Silverchair 的 chapter-para、作者卡、表注 | 10.1093/nar/gkae1110 |
| aip | browser_html | 3 | 主题、卡片、弹窗与摘要边界 | 10.1063/5.0143190 |
| acs | browser_html | 4 | 成组书目、共用贡献、弹窗表注 | 10.1021/acsomega.2c06856 |
| royalsocietypublishing | browser_html | 7 | 同图源不同对象、作者脚注与书目 | 10.1098/rsos.211166 |
| rsc | browser_html | 4 | 历史元数据与现行卡片、弹窗 | 10.1039/d3sc06904d |
| annualreviews | browser_html | 5 | articleSection、共同贡献与关联媒体 | 10.1146/annurev-control-042920-020211 |
| wiley | browser_html | 13 | 多标签、作者卡副本与引文 | 10.1002/ece3.3995 |
| mdpi | browser_html | 9 | 两种正文、延迟公式和折叠机构 | 10.3390/math10071048 |
| tandf | browser_html | 6 | 图表子页、列表布局、合并标题 | 10.1080/15481603.2024.2407389 |
| arxiv | browser_html | 13 | LaTeXML 布局表、公式与真实表 | 10.48550/arXiv.2107.07511 |
| ieee | rest_html | 8 | 正文、分页面书目、多媒体响应 | 10.1109/ACCESS.2023.3314513 |
| ieee | browser_html | 1 | 同篇 DOM 与 REST 的输入边界，缺另一篇 DOM | 10.1109/ACCESS.2021.3078550 |
| ams | browser_html | 11 | 附录伪码缩进、图页与 SICI | 10.1175/JCLI-D-23-0126.1 |
| iop | browser_html | 4 | 两类正文、署名与书目空槽 | 10.1088/1748-9326/ab2cae |
| cambridge | browser_html | 2 | Core 同次导航的公式子文档，补跨年模板 | 10.1017/jfm.2025.248、10.1017/jfm.2019.557 |
| innovation | official_html | 2 | 落地页与正文响应，跨刊摘要、作者和引用 | 10.59717/j.xinn-geo.2026.100207 |

### 首批原件复核与共享边界

- 从上述独立备份解出未改副本。副本并行 unit 全部 4505 项通过，另有 445 个子测试。该副本的 integration 与实际受管浏览器采集重叠，测试保护检测到真实 profile 目录变化。该次 integration 及同时段的 Golden 均不作验收。保留原日志，当前工作区另行跑完三套。离线测试不关闭保护。
- Springer 在存量主文之外先取得三篇 SpringerLink。BMC 的 `s12859-018-2079-4`、`1471-2105-10-311` 与 `s10546-020-00541-w` 共带回 16 个独立表页。无正文的附件节、`#abbreviations`、`#Ack1` 和评论区分别有外层结构可辨认。区分来源的附件入口与实际含段落的小节，保留来源标题及拼写。主文 `nature12915`、`s13158-025-00473-x`、`s41586-020-1941-5` 的 `.c-article-references__text` 含条目文字和内联链接，旁边另有站点导航。正文链接和条目属于论文，导航由 Springer 自己识别。可迁移该边界与专属章节分类。新留出组预选 `s12889-023-15757-x` 和 `s41467-018-04526-9`。
- Elsevier 复查 15 对原件，章节、直属段落、浮动与内嵌对象与 §5 的 271、617、125、9 相符。按 ID 和上下文区分图形摘要 `ga1`、Highlights 与正文，列表内外的对象不可按全篇次序互换。新 XML `j.heliyon.2024.e28106` 的 `sec1/p0060` 内两处 enunciation 标签与问题正文相邻，旧提取丢失 RQ 编号。此范围可按原结构保留标签。另采 ScienceDirect `j.rse.2024.114511`，分开核对实际 DOM。API 与浏览器预留不同 DOI `j.envint.2025.109659`、`j.envint.2024.108950`，同篇各版本不跨组。
- 共享来源追踪保留各响应的摘要、稳定路径和顺序、请求与响应边、对象入口、脱敏和快照读回。生产不再逐节点保存混合文本哈希和控件角色。测试独立解析原始字节，比较节点、文本与尾文、镜像等价和角色，含路径不变但修改混排文字的反例。Springer 引文导航选择回到专属模块。交付沿用统一附件关系，旧 Springer 专有键仅供读回。源页片段链接按该页 URL 解析，生成的文内锚由入口明确标出。
- 稀少路线先按原入口做独立安全采集。Frontiers 新取得四篇设计候选与两篇预留 XML。Innovation `j.xinn-geo.2026.100207` 落地页与官方正文响应预留。Cambridge `jfm.2025.248` 有就绪 DOM 和同次导航响应，`jfm.2019.557` 于 03:48 UTC 受管浏览器超时，未取得原件。

### Springer 首批结论 · direct_html

- 存量 411 份、408 DOI，主文 398 份章节、7 份混排、4 份内容块、2 份新闻。按已知 DOI 从官方入口增加 6 篇、25 个表页及 1 个正文引用的原附件，现有 417 份、414 DOI，Nature 系 406、SpringerLink 8。6 篇均经过 `SpringerClient._prepare_html_attempt`、`_springer_html._extract_attempt`、专属 Markdown、章节、表格和资产组装。正式回放和保留快照离线重提取均核对章节及父子、角色、段落与对象次序、模型 JSON 往返和最终索引模式正文逐字节一致。
- BMC 2018 `10.1186/s12859-018-2079-4` 的 `#Sec13` 和 2009 `10.1186/1471-2105-10-311` 的 `#Sec35` 只有附件入口，材料仍归本节。2018 的 `#Ack1` 与 `#FPar1` 两处同文字资助说明都保留，`#FPar2` 依标题和父节识别数据声明。`#abbreviations-content` 的 6 对术语和定义、`10.1007/s10546-020-00541-w` 的单数致谢保留为文后内容。首份预留 `10.1186/s12889-023-15757-x` 的 Data 声明角色原误归正文，转开发回归，按直属 section 的结构补齐。Nature `s41559-021-01436-w` 同一位置多一层 div，保留标题原拼写。7 份 Desk 在外置 `#article-comments-section` 结合提交时间和控件排除 9 条读者评论，正文同词及相邻更正保留。
- **独立核对**　新留出 `10.1186/s12889-022-14931-x` 逐项核实 8 标题、32 段、6 式、61 文献、5 图、3 表页 264 格、1 附件、13 对缩略语和文后的 Data 声明。`10.1038/s41467-018-04526-9` 核实 15 标题、68 段、42 式、46 文献、5 图、2 表页 200 格和 1 附件，另排同行评审文件，核对 Methods 下 `#Sec15` 的父节。
- **回归及缺口**　架构 §5 的 `s41586-020-1941-5` 前四个内容容器中四段正文、两段图注原序可核。Desk #28 表 1 四部件各 4 格，#240 表 2 两部件 66、91 格，逐项查表题、上下标、链接、脚注及落盘字节。#94 的 18 个入口逐一对应对象，历史归档只有 14 份可复用，其余 4 份和 #28 的历史扩展表缺件仍按各自记录，不用后采替代。扩展表未请求、失败和成功的身份另由受控测试验证。2009 只有公式 GIF 且无替代文字，保留 `formula_degraded`。来源数据标题、引文控件交回本家，删除公用层两处专有标签别名。
- **Golden 与专项**　新增 BMC 2018 主文、4 表页和 MOESM1 原文件，核实 6 图未请求、173 格、术语、同文字段与附件归属。附件只核二进制。运行 `PYTHONPATH=src PYTEST_XDIST_AUTO_NUM_WORKERS=5 .venv/bin/python -m pytest tests/unit/test_springer*.py tests/golden/test_{springer*,nature*}.py tests/integration/test_{nature*,springer*}.py tests/golden/test_{reviewed_atypon_springer_content,science_springer_source_boundaries}.py tests/integration/test_fixture_provenance.py -q`，257 项及 2457 个子测试通过。全库终验另记。

### 第二批设计前核查与共享契约

- Science 与 PNAS 各自查看 30 和 29 份存量。Science 七张表中四张 `figure.table > figcaption > .caption > span.heading` 后有独立句点。逐张回查发现 `abj3309` T1–T3 的 `span.heading` 直接位于 `figcaption` 下，原先三张编号未独立登记，需补此分支并逐项比对题注和表注 `.notes`。PNAS 十一张表则由 `figure-wrap > header > .label` 自带标点。两家版权面板共有定位，各自声明模板和保留反例不同。`abj3309`、`aax6869` 额外 CC 声明及 PNAS `1915921117` 旧声明仍需保留。仅在各家接入有据的排除条件。PNAS `2629360123` 两个播放器与附件 viewer 有相同 ID，同块下载锚的 `aria-describedby` 指向独立影片题注，可在本家补齐文件名、标签与说明。
- 已发布 v10.0.0 用 manifest v6、验收 v4 和提取修订 52。工作区原型新增必需绑定和验收 v5，沿用旧编号会把不兼容的记录混在一起。保留发布版 v6 schema，当前记录 v7、提取修订 53、回执 v3，软件版本不变。历史结果不补造绑定、不自动复用。原生片段链接保持来源语义，仅显式生成的 `document_link` 依赖最终选中的文内锚。表注无基址与未知目标要保留原链接，旧模型无该角色时按来源链接读取。
- 安全复核发现一篇新 XML 印刷书目包含带访问参数的外部链接。未访问该链接。在快照、缓存和报告中按敏感参数处理 `view_only`，重验当次新原件、临时交付和 Golden。保留相似普通字段，新增 HTML、XML、编码键及敏感值回插反例。

### Elsevier 首批结论 · xml_api 与 browser_html

- 15 对原件的 271 节、617 直属段和 134 个正文及附录图表按原始层级、ID 和关系核对。125 个 XML 浮动锚与 9 个直接内嵌对象分别对照。按列表内外归属区分 `j.rse.2024.114346` 的两图。摘要内 `158109` 的 f0050、`158499` 的 f0045 连同 ga1 各自核对，`2012.04.006` 仅有文字 Highlights。SD 的 `.body-area` 中 `#body` 和摘要、关键词、导航并列，镜像副本和附录依原始位置核对。新增 9 份 API 和 2 份浏览器就绪 DOM，合计 XML 24、HTML 17、26 个 DOI。两条 `ElsevierClient.fetch_result` 路径仅用各自来源，经 `_article_markdown_elsevier_document.build_article_structure`、`read_elsevier_sections` 或 `_elsevier_html.extract_markdown`，沿用原有富文本、CALS、对象和索引。新增 11 份单源回放均经组装、JSON 往返、独立来源比对、实际写盘和交付核对，未下载媒体。
- 依据 `j.heliyon.2024.e28106` 的 `sec1/p0060` 和 `j.ssci.2025.106899` 的 `p0165/n0005` 保留问题及假设的嵌套标签，不重复直属节和列表标号。XML 的浮动锚在正文段落之后、下一个块之前发出，显式由本家指定。`106899` 的节前 p0025–p0050 六段不作九个一级节的父节。p0155、p0180、附录 p0440 和 `106428` 的 p0140 内注释独立保留，续段、尾文和图锚继承原段的作用域和父节。`106899` 的 gr4、gr4a、gr4b 及 gr5、gr5a、gr5b、gr5c 均有各自 ce:link 和三种表示，现只在同一标识内选优。核对十图标识、原生地址和顺序。
- `105854` 的 b0060 书目宿主题名仅 Safety 为斜体，后接普通文字 Science。保留原生内联片段，核对 `106899` 的 44 个带强调的期刊或书名。独立测试侧区分 `106899` 的 t0020 编号文本与 t0025 显式列表、`106602` 表内带字符标签的列表，保留删项、掉号反例。`114511` 的 fo0010 为 ∝，`2017.05.011` 的 b0115 原生 `doi:` 链接与 DOI 字段同标识。修正独立检查对这两处的误报，仍检出错符号、错 DOI、其他协议和带 authority 的反例。
- **独立留出**　ScienceDirect `10.1016/j.envint.2024.108950` 按原件核实 17 节、39 直属段、7 作者、10 图、5 表、9 处 MathML、76 条书目和交付切片。XML `10.1016/j.hrmr.2023.100998` 有 30 节、109 直属段、2 作者、2 图、5 表、2 处 MathML、211 条书目，bb0380 仅逗号为斜体，地名页码原序保留。早期另核 `j.envint.2025.109659`、`j.socscimed.2022.114987`，未用于后续设计，不重复计作最终留出。
- **回归及边界**　`106899`、`106602`、`106428`、`105854`、`2017.05.011` 在提取或独立验证中揭示问题，转开发回归。字母图版、六个节前段、注释续段、问题标签、列表中倒序图、图形摘要和附录多表只有真实回归及最小反例。新增 `10.1016/j.ssci.2025.106899` CC BY 4.0 Golden，来源、修改说明及摘要在该篇 acquisition 的 provenance 中。无旧基线刷新。
- **专项**　以下两场分别通过 348 项、2458 子项和 158 项、5980 子项。此前 Elsevier 加 JATS 一场通过 197 项，末次调整 DOI 离线校验后单跑 Elsevier 复验。

```bash
PYTHONPATH=src PYTEST_XDIST_AUTO_NUM_WORKERS=5 .venv/bin/python -m pytest tests/unit/test_elsevier*.py tests/unit/test_supplementary_elsevier_auth.py tests/unit/test*jats*.py tests/unit/test_table_fidelity.py tests/unit/test_source_fidelity.py tests/integration/test_elsevier*.py tests/integration/test_fixture_provenance.py -q
PYTHONPATH=src PYTEST_XDIST_AUTO_NUM_WORKERS=5 .venv/bin/python -m pytest tests/golden/test_elsevier*.py -q
```

### Science · browser_html

- **来源及边界**　30 份存量（24 篇 Science、6 篇 Science Advances）均有 article 内的 `[data-core-wrapper=content]`。另按原始记录检视 35 份同篇历史 HTML，31 份可定位主体，4 份无主体，均不加计。按节点核对 related 区、可选摘要、正文和文后区。`adz3492` 与 `aeg3511` 无摘要。`abp8622` 三个结构化摘要子项，`ady3136`、`adl5889` 各四个，Fa 归末子节。独立短摘要、编辑导语和更正说明分别保留。
- **调用与规则**　`ScienceClient.fetch_result` 经 `science.py` 显式绑定的 `_science_sections.extract_source_markdown` 与 `_science_html`。Atypon 共用表格角色、镜像比较及来源登记。各家分别传入版权条件，Science 识别自己的编号和相邻句点，不改 PNAS 自带标点。两家镜像别名显式绑定，不再重复从主文登记材料。18 份 Science 中 1,490 个书目侧栏副本与对应主栏逐条相同。5 份的 10 封来信及 35 处编号独立落入 `eletters.md`。
- **真实 Golden 回归**　核对 1,063 个模型节、2,123 项主栏书目、135 图、7 表、1 个 Box、31 项附件及 1,125 个对象区间。按原始顺序和跨度核实 7 表 93 行 570 个物理格。`abj3309` 现行 T1–T3 的编号和说明分别交付，T2 保留二氧化碳下标，T4 题注和表注分开。仅此篇 `extracted.md` 三处编号和 token_estimate 14650 → 14654 变化，逐段对照来源、章节、模型和切片，未改 `expected.json`。早期件 T3 仅 4 行，末行 2 格，无题注，不补号或补造 T4。`adf5041` 原样保留 10 行 85 格，继续报告 `ragged_grid` 和 `table_column_mapping_unresolved`。
- **独立留出**　补得就绪 DOM `10.1126/sciadv.aax1396`，合计 31 DOI。25 位署名、8 个正文节（含 4 个下属节）、1 段摘要、38 段正文、20 段补充说明均与原文位置相符。核对 6 图、27 处图引用、25 式的标识和关键符号、64 条书目及 58 个显式 DOI、1 个附件。模型往返、实际写盘与离线重建一致。未作一般数学等价证明。表格、结构摘要和来信只在存量原件回归。`10.1126/sciadv.1601469` 在浏览器预算内未取得就绪文档，播放器和媒体交付缺原件；无核心包装的回退仅有构造证据。
- **专项**　下列命令依次通过 58 项、221 项及 2794 子项、6 项。

```bash
export PYTHONPATH=src PYTEST_XDIST_AUTO_NUM_WORKERS=4
.venv/bin/python -m pytest tests/unit/test_science_{provider,reference_loading,source_sections}.py tests/golden/test_science_source_sections.py tests/golden/test_atypon_browser_workflow_markdown.py::AtyponBrowserWorkflowMarkdownTests::test_science_real_tables_preserve_headers_cells_and_scripts -q
.venv/bin/python -m pytest tests/golden/test_{frozen_artifacts,golden_corpus,table_evidence,retained_object_links,retained_publisher_notes,science_springer_source_boundaries,source_object_contract,atypon_browser_workflow_provider_html,atypon_browser_workflow_postprocess,problem_source_regressions}.py -k '((science and not springer) or 10.1126 or test_science_table_three or test_science_baseline) and not pdf' -q
.venv/bin/python -m pytest tests/integration/test_abstract_delivery.py -k f03 -q
```

### 共享入口与验收复核

- Atypon 正式入口由各家 `BrowserPagePolicy` 显式指定原文链接处理。Science 的 `science.abp8622#R1`、PNAS 的 `pnas.2317456120#r1` 均由同页 `data-xml-rid` 对应已有主栏 ID。ACS 四份原件共 151 处 `.ref-list [data-content-id] .mixed-citation[id]`，如 `acsomega.2c02828` 的 ref1 对应 cit1。IOP `1681-7575/ae1dfc` 和 Wiley `gcb.17141` 有原始引用链接但页面没有对应动态书目，保留源地址。受 `aria-controls` 控制的原图地址复用逻辑只作既有受控反例验证。入口、来源所有权、离线快照和定点补件的 72 项并行测试通过。
- F15 补回测试侧的漏跑、父子模板、名称、路线、资源、版本不符及 G1–G4 各自缺比较反例。未运行的独立验证不可能计通过，生产报告不据模板名单判级。冻结交付与 manifest 专项 192 项通过。F14 的普通链接改字构造反例暴露按 `](` 字符串推断媒体的误判，改由已有模型的嵌入归属识别，仍核对错误媒体路径、绝对路径和字段缺失。交付、表格、镜像和来源专项 263 项通过。
- 首轮完整 Golden 诊断为 7 项失败、5112 项通过、11 项跳过。Copernicus 5 份附件原件及 ESSD 双版本是 XML 处理指令解析模式不同，保留 `retain_instructions` 重读，ESSD 第 24 条原有 DOI 前缀与外部尾文的 G4 冲突断言不变。Wiley `10.1111/gcb.15322` 原件 9 个行内包裹图和另 2 幅公式图，未取得本地文件时原生 11、本地 0。构造变体另加 4 个独立实例及正式文件验收，原生 15、本地 2、转换回退和缺式 0。独立内容核对无误，生产精确报告 `formula_degraded` 与 `media_evidence_missing`。7 个原失败项已全部重验通过，仍按计划另跑完整三套。

### PNAS、Frontiers 与 PLOS 新结构及实施范围

- PNAS 的新版单个和嵌套下载控件以同卡 `aria-describedby` 绑定说明；旧页有 `.core-link > ul > li > a[download]` 与唯一同卡说明，无此属性。只在对应关系唯一时取用，受限原件只核附件。13 份 Golden 和 16 份 Desk 中合计 80 个同条引用的外链控件有公开 `scholar_lookup` 的 `doi`，如 `1915921117` 的 r19、`2520978123` 的 r10。可按条目读取，不能借助被脱敏的授权字段、顺序或主文 DOI 猜测。跨刊 `2620906123` 的 r23 和 `1915921117` 的 r48（实际标号 49）作为边界。
- Frontiers 原 2 篇以外，设计组跨 2011 至 2026 年，含无 DTD、NLM 和 JATS 1.3。核对 `fclim.2022.933091` 的同级文后声明及 `feart.2026.1804039` 真正的正文子节。核验 `fevo.2025.1611874` 的空 role URI、`feart` 的带文字 role 标识、图形替代文字、相邻 DOI 与 PMID、资助机构及 fundref-id 的边界。旁证 PLOS 的带正文标签 role 和其他 JATS 空白、标点不可改写。
- `fmicb.2011.00094` 的 Fs1 是材料入口，TS1–3 每个只有一张带标号和题注、无表体的 table-wrap。实际对象列表要保留三张表、父锚与缺表体损失，不能作为三个可下载文件。官方相对文件名未能由正式 API 空列表确认，保留未解析状态。`fclim.2022.933091` 与 `feart.2026.1804039` 均有唯一 API 文件；索引请求下临时模型未反映后取得的地址。按 object_id 更新同一批资产并沿既有组装重建。两篇的随文索引、模型及离线目标已相同，相关专项 41 项通过。
- PLOS 8 份原件的 24 张表均为一个 tbody 与一个图形并存。新增设计稿 `pone.0166895` 的 ref 28 题名含两个历史年份；`pclm.0000138` 文献 1、6、14、18、25、28 的出版槽为机构和年份，文献 15 只有链接。只在 PLOS 本家按印刷出版字段判年。另三篇中有受资助人 ORCID 可与同文作者唯一相连，禁止按姓名补关系。实测 `pone.0166895` 的 14 项贡献列表和无分数线、成对括号的 MathML 需在测试侧分别检验内容与次序。未取得该刊多表体及 floats-group 真件，原有变体只证明触发条件。

### PNAS 正式入口、原件回归与缺口

- `PnasClient.fetch_result` 经 `BrowserPagePolicy.extract_source_markdown` 到 `_pnas_html`，按 `article > #bodymatter > .core-container` 核对正文。沿用 Atypon 共同的表头、折叠行、图表与附件入口逻辑。PNAS 自行判别 `#tab-information` 下 28 份 CC BY 或 BY-NC-ND 标准许可公告，保留 1915921117 的旧许可、正文同文和自定义链接。本家 `material_fields` 据同卡说明和实际下载控件取字段。跨卡或同卡多件无对应关系都不猜配。
- 29 篇逐件核对来源摘要、组装与 JSON 往返、全文 Markdown 和实际落盘的章节与对象索引。51 段摘要、1008 个正文段落、121 个陈列式、117 个图及视频按原位核对。2208095119 的同段文字分处 eqn1 两侧。11 张表含 116 行、687 个物理格、15 个显式空格和 21 行折叠内容。2611696123 的 t01 表头保留 Biome area 原跨度 6，显示在表头组内为 2；2623677123 的 t02 对 Case 原跨度 2 显示为 1。上述两篇及 2322622121 的表格均沿用行组算法。
- 随文与独立索引共核对 33 个入口。2629360123 的 Movie S1、S2 在主文和附件按播放器 ID 对应，各自保留题注、上标和原链接。原来只剩 Download 与大小的附件现有文件名与说明。正文引用仍指向附件整节。另核旧版 10 份全文的 11 件和 4 份受限或摘要原件的 10 件，后四份状态仍为 `abstract_only`。视频未下载。2611696123、2629360123、2322622121 另以离线入口复核。
- 1775 条书目中按同一 `.citation` 的唯一公开 DOI 补齐 80 条，79 条为 10.1073，另含前述跨刊一条。已有直接证据优先，177 条无明示字段的仍留空。未访问外链。逐条对照原始位置、标签、文字及文件字节，只有这些链接和相应区间改变，共增加 3762 字节，对象索引不变。缺 DOI 和错用邻条 DOI 的变体均由独立预期检出。2317456120 的 9 月 17 日版本末条无实文，保留 21 条的旧结论，11 月 29 日版本则有 22 条。增强已有真实 Golden 断言，未批量更新基线。
- **独立验证缺口**　受管浏览器对设计候选 1319030111、2306182121 和事前预留的 2120309119、2122178120 在浏览器预算内均未取得就绪文档，没有可核查的响应或就绪 DOM。29 篇存量均只作回归。专项并行通过 279 项及 3345 子项。

```bash
PYTHONPATH=src PYTEST_XDIST_AUTO_NUM_WORKERS=4 .venv/bin/python -m pytest \
 tests/unit/test_pnas_source_sections.py tests/unit/test_attachment_fidelity.py \
 tests/unit/test_atypon_browser_workflow_candidates.py tests/integration/test_pnas_document_navigation.py \
 tests/golden/test_pnas_source_sections.py tests/golden/test_atypon_browser_workflow_{markdown,postprocess,provider_html,provider_fallbacks}.py \
 tests/golden/test_html_shared_helpers.py tests/golden/test_attached_supplementary.py \
 tests/golden/test_supplement_click_identity.py tests/golden/test_reacquired_source_inputs.py \
 tests/golden/test_golden_corpus.py \
 -k 'pnas or attachment_fidelity or atypon_browser_workflow_candidates' -q
```

### XML 链接与 Copernicus 实施范围

- Frontiers `fclim.2022.933091` 的 s5 内第六个外链在 XML 解析后，文字和目标各为 116 个字符，含两处字面 `&amp;`。原样渲染后阅读器解析目标只剩 108 个字符。链接目标沿用实体保护，普通查询分隔符仍可解析。重读原件的模型、实际 Markdown 可见文字和阅读器目标四处均为 116 个字符，G2、G4、G5、G6 测试侧核对无异常。混合普通分隔符及字面实体、故意破坏链接的专项所在组共 156 项通过。
- Copernicus 在定向补采的 `acp-26-16047-2026` 中发现 paren.31 和 paren.38 只有 post 类型后注，旧输出分别漏掉一条、两条作者年份。另有 11 个空节引用指向明确节标。仅在同一原文目标有确切 label 时恢复对应空节号。以同文和 `hess-28-1-2024` 的 pre、text、altparen 与已有可见文字为对照。natbib 标签语义由 Copernicus 显式提供。另核 `gmd-9-1937-2016` 的换行尾文和脚注、`essd-14-4811-2022` 附录 A、B 的 10 表 6 图。尚无多 tgroup 与浮动图表的本家真件。

### Silverchair 附件共性边界

逐锚对照 25 份原件中的控件位置、回链及文件。ACS 四篇各一个 `.dataSuppLink` 主件，指向同件的行内入口分别有 5、5、12、29 个，`acsomega.2c02828` 的两个普通 Figshare 链接不能另计下载。AIP 的 `5.0129134` 有一主件和一个行内入口，另两篇无同类控件。Oxford Academic 六篇各一主件，另有 93 处对应的 backfile 路径，`pq/pqaf022` 无。Royal Society 七篇中 `rsif.2019.0334`、`rsos.150470`、`rsos.201200`、`rspb.2020.0097` 各一件，其余三篇无。RSC 四篇分别有 3、1、1、1 件。旧分支与现有 Silverchair 回调对各锚的分类一致，明确绑定后可去掉共享入口里的站点清单与重复判断。署名、图表弹窗及各家独有控件须另行逐家核对。

### JATS 原件中新增的边界

- PLOS 留出 `pmed.1003660` 转开发。主文 sec021 的 13 件与后接 8 个有独立 DOI 的同级子文不同。五封决定信和三份回复的 `front-stub/article-id` 及 `related-object` 可回指主文或对应的决定信，其中回复各带一件。旧主文、独立与离线均把三件并入主文。以完整 XML 保留全部 16 个控件，仅识别有明确独立身份的回复等子文，三条路径均实得 13 件。审稿材料未单独确认留存许可，仅本机回归。另留 `pmed.1002306` 作核对。
- PLOS `pcbi.1011437` 也转开发。文献 85 的 DOI 以 `/FIGURES/2` 结尾，属引文链接，按书目实际 Link 和位置核对。文献 105 印刷页码有短横线，原 DOI 路径保留了 `778%26%23x2013%3B809`。原来 `rendered_target` 在井号处产生了无依据的 URL 片段。保留原始标识和一次解码的规范值，构造解析器链接时将路径中的井号编码。测试独立比较已解码字段，并对重复解码和截断各有反例。正常入口、序列化往返和离线重提取均核对，正文原有链接与文字各一次，全文 Markdown SHA-256 修复前后均为 `297884fc0e5eab6129919c55cb011f3612d53163a4f09b4d9c3cf7ca1ff95d28`。另留 `pcbi.1009997`。书目、镜像、CLI 回执和 Science 来信等专项通过 363 项、9 个子项。
- Frontiers `fgene.2022.843579` 和 `fphys.2010.00134` 转开发。前者无类型声明节通过 s11 指向同文末节的四个文件，后者的书目题名含七个 MathML 上下标。新留出 `fpls.2013.00266` 和 `fmars.2021.584445`。另查存量 `fpls.2020.01216` 的 `./back/sec[1]`，六个材料原为直属子项，旧 `sections.json` 父节在说明末尾 57797 字节提前结束，材料却无父 ID。其他 JATS 的同类父子和无父关系须一并核实。
- Copernicus 八篇存量另有同 DOI 的 HTML 落地原件。ACP、BG、HESS、NHESS、TC 五篇 `ul.additional_info > li > a.triangle` 有同目录文件，移动和桌面有同址控件及导航副本，原独立索引却返回零件。另三篇未见同类入口。补采前述 ACP 设计和 HESS 留出论文的官方落地页做关联资源，全文仍按 XML 入口。ESSD TA9b 第 8、13 行内四个 MathML 反斜杠和 ACP M1 的 ⪆ 均已正确交付，仅补测试侧独立符号核对。

### HTML 许可字段的归属依据

共享元数据入口原有十个跨站选择器。核对存量表中 584 份 HTML 的原树、页头和相邻内容，选区改由各家的 HTML 规则显式声明。下表为原始锚点数，同址许可仍按原序去重，不能据此推算获准再分发的论文数。

| 来源 | 许可位置与数量 | 保留边界 |
|---|---|---|
| Springer | `#rightslink-content p` 243 处 | 其余 15 处含 `s41561-025-01754-9` 数据段、`s41561-026-01981-8` 图注和补充图说明，原位保留，不能充作论文许可 |
| Science、PNAS | `#tab-information .core-copyright` 各 11、28 处 | Science 文内明确许可仍由 Science 自行读取。论文来信也由 Science 自行判别，通用组装传递已确认字段 |
| ACS、AIP | ACS 的 metadata-copyright 内合并版权 3 处、许可图标 6 处。AIP 的 permissionstatement 内版权 1 处 | ACS 同址副本不能新增条目。AIP `5.0129134` 的说明明确涵盖文章内容 |
| Oxford Academic、Royal Society、RSC | 前两家 license-p 分别 2、5 处，RSC license-p 和 license-icon-wrap 各 8 处 | `c4sc02365j` 文字与图标指向不同版本，不猜选唯一值。隐藏模板与其他链接需分开核查 |
| AMS、IOP、Wiley | AMS 的 contributor-notes 和 accessIcon 共 3 处，IOP 的 article-content 内 media-body 两处，Wiley 的 article-citation 内 doi-access-wrapper 两处 | 依论文声明及许可图标归属。Annual Reviews 的两处图注署名另留图注 |
| MDPI | 9 篇的 `#html-copyright` 指向 4.0，DC.Rights 指向 3.0 | 沿用本家声明优先及两条来源的冲突记录 |
| Elsevier | 15 个 ScienceDirect 原件中 6 篇 `#article` 内 content-meta 与本篇 H1 及作者同栏，声明有明确许可链接，正式重放均未带入元数据 | `j.rse.2026.115369` 等原件只读本栏许可，另九篇无对应节点。新预留 `10.1016/j.ecolind.2022.108801` 取自 `j.jhydrol.2023.130125` 的书目 |
| Cambridge | 两篇都有 article-tab 下 article-details 内 creative-commons 说明，未纳入旧选择器 | 待 Cambridge 本家核对后处理 |

### PLOS · xml

- 存量 8，加官方新 XML 10 份，最初设计 5、留出转设计 2、最终独立 3，原件与留存摘要相同。按 NLM Publishing 3.0 与 JATS 1.1d3 的 `front/article-meta`、`body/sec`、可选 `back` 读取。`PlosClient.fetch_result` 经原来的 `_fetch_xml_payload`、`_extract_xml_payload`、`parse_plos_xml` 和 `parse_jats_xml`。本家控制主文与审稿子文、附件和混排书目的出版年。独立材料走 `_read_xml_index`，离线读相同 XML，主文范围一致。复用 JATS 的题注、署名和原位置组装，避免再扫描子文材料。
- 47 张表各有图像和网格，核对单一逻辑表下的两种表示、738 行、5475 个物理格和 34 个表注引用。主文材料共 114 件。11 条书目恢复明确出版槽，`pone.0166895` 文献 28 取 1990，题中两处 1880–1989 保留。仅有标题年份或访问日期的 `pmed.1003357` 文献 44 年份字段仍空。唯一 ORCID 对应资助者在设计组有 26 条，留出有 3 条。直接 rid 优先，不按姓名猜配。`pbio.0040314` 的唯一图无 label，保留第 4、5 段之间的独立 DOI、斜体标题和图像，不编造图号。
- **独立核对**　`pcbi.1009997` 含 7 图、3 表、1 附件、34 条书目。核对双区摘要、资助作者和图表互引。`pmed.1002306` 含 2 图、4 表、17 附件和 50 条书目，核对三类摘要、无类型材料节及表内 28 个表注引用。`pone.0293418` 有 14 图、13 表、0 附件、64 条书目。第 12 表 e012 仅有公式图，保留 `formula_fallback_present`、原位置和链接。三份合计 207 行、1114 格、120 个对象互引，均逐项核对 JSON 往返、离线重提取、随文与独立索引、最终文件和字节切片。仅验证材料入口和图像表示，未下载其二进制文件。
- **回归与缺口**　独立留出未再见无标号短评图、独立审稿子文、混排竞争年份和编码实体 DOI。未取得本家独立浮动组、多 tbody、多网格的真实原件。`pmed.1003357` 同篇改挂浮动组、将 101 行拆成 50+51、添加第二网格均只作构造变体。`pmed.1003660` 将 s014 改挂主文后三个入口均给 14 件，破坏已排除的原始控件仍能被测试检出。
- **Golden**　新增 `pbio.0040314`、`pcbi.1011437`、`pmed.1003357`、`pone.0166895` 四份真实 XML 和 provenance，旧预期保留。本家专项通过 224 项，跨 JATS 初次联测发现 HESS 多 rid 序号偏移，修复后 619 项和 3 个子项通过。

```bash
export PYTHONPATH=src PYTEST_XDIST_AUTO_NUM_WORKERS=4
.venv/bin/python -m pytest tests/unit/test_plos*.py tests/golden/test_plos*.py tests/integration/test_table_reference_delivery.py tests/unit/test_v11_xml_tables.py tests/unit/test_xml_attribution.py tests/golden/test_xml_affiliations.py -q
.venv/bin/python -m pytest tests/unit/test_plos*.py tests/unit/test_jats*.py tests/unit/test_frontiers_provider.py tests/unit/test_copernicus_provider.py tests/unit/test_xml_attribution.py tests/unit/test_v11_xml_tables.py tests/unit/test_source_audit.py tests/unit/test_source_fidelity.py tests/unit/test_attachment_fidelity.py tests/unit/test_attribution_fidelity.py tests/unit/test_table_fidelity.py tests/integration/test_table_reference_delivery.py tests/golden/test_plos*.py tests/golden/test_jats*.py tests/golden/test_xml_affiliations.py tests/golden/test_frontiers*.py tests/golden/test_copernicus_provider.py tests/golden/test_reviewed_copernicus_xml_blocks.py -q
```

### HTML 元数据与 JATS 共享交付复核

- `include_citation_fields` 经各家 `ProviderHtmlRules.license_scope` 读取明确许可范围。MDPI 另显式选择声明优先。584 份 HTML 的字段范围重查，同页 URL 去重后 316 个目标和 9 条冲突记录符合原件。ScienceDirect 六篇从未提供许可变为各带原来一个 HTTP 链接，另九篇保持为空。按两路线 Golden 逐项比较，原 15 份 HTML 的 Markdown 字节、章节数、对象数和书目数均不变。以另一处数据许可替代论文许可的最小变体可被独立核验检出。`j.ecolind.2022.108801` 在正式受管浏览器预算内未取得可用就绪页，记录 `browser_connect_timeout`，该字段只有回归证据。
- 浏览器工作流保留 Elsevier 客户端的 `extract_markdown`，删除 Atypon 公共函数里无调用方的重复分派。许可、元数据等专项 173 项及 79 子项，双路线真实回放 15 项及 1030 子项，分派专项 251 项及 5964 子项均通过。
- JATS 直接子材料沿用普通子节的父 ID 与续段关联，`fpls.2020.01216` 父节末字节 57797 修正为 58577。11 份有材料的存量原件逐一核对 36 项，7 项 Frontiers 与 24 项 PLOS 有节父级，Copernicus 5 项无标题 app-group 仍独立。`all`、`body`、`none` 和 500 词元限额下，实际文件只含选中的子项。共享式样回归另见 `fmars.2019.00227` T2 表头第 3 至 5 格，粗体内上标再嵌粗体。表格仅在管道 Markdown 的同类强调嵌套时显式输出外层 HTML，读取三格的 ° 均保留上标和内外两层粗体。表格、渲染、来源清单与证据规则专项通过 272 项和 2450 子项。

### Frontiers · xml

- 原有两份加 15 份正式 XML，另取 11 份文章页与 7 份附件接口响应。首轮 7 篇设计，原拟留出的 `fgene.2022.843579`、`fphys.2010.00134`、`fmars.2021.584445`、`fmars.2019.00227` 涉及声明、标题公式和强调嵌套，改作开发回归。正式 `FrontiersClient.fetch_result` 经 `extract_xml_payload`、`parse_frontiers_xml`、JATS 组装、序列化读回和落盘，与独立附件、快照回放逐项对照。
- 本家 `_frontiers_xml` 识别原始节引用的目标、声明在已标类型的相邻节之间、结论下末子节及 back/ack 等边界。保留 `feart.2026.1804039` 的正文 6.1。早期 NLM citation 中相邻出版页、DOI 和 PMID 仅在无原分隔时补间隔，既有尾文和 mixed-citation 不变。材料中的单个匿名表保留原父锚。去掉另填空标题和覆盖原文件名的逻辑。沿用 JATS 的结构表、脚注和材料登记。角色保留词表标识和实际署名，资助机构保留编号来源及原文。
- 17 篇合计 343 个 body/sec、94 个浮图、29 张表、1446 条书目、40 项角色、14 个 FundRef。26 张有表体的共 290 行，按原格核对 1748 个非公式格，含公式的另核表达。11 个页面的 picture/source 与 69 个原图任务逐个配对，未下载二进制。附件接口 10 个控件中的 7 个唯一指向文件。其余 3 篇 `fmicb.2011.00094`、`fmars.2019.00227` 和 `fmars.2019.00260` 接口为空数组，原入口与 `discovery_incomplete` 保留。三张无表体材料和 `fclim` 9 列与 7 格分组行的不确定性均如实报告。
- **四篇独立核对**　`fenvs.2023.1142071` 有 8 图、18 行表、87 条书目。`fenvs.2025.1524400` 有 8 图、3 表 23 行、32 条书目、25 项角色。`fpls.2013.00266` 无节，7 个直属段落、体内浮图和 38 条书目按序保留。`fmars.2019.00260` 的第 8 节与子节归文后声明，另核 6 图、1 表、122 条书目和 7 个资助编号。四篇共 90 个 body/sec、23 图、5 表、279 条书目及 24 对相邻标识。第四篇附件发现不完整。JATS 1.3、匿名材料表、图形替代文字、标题公式与 API 直链匹配只有设计或回归证据。本家多 tbody 与同表独立图形表示仍缺原件。
- 新 Golden 为 `feart.2026.1804039` 和 `fmicb.2011.00094` 的原始 XML 与安全接口响应。存量 `fmars.2023.1101972` 三处与 `fpls.2020.01216` 一处仅在资助机构和相邻编号之间补空格，原字段、读回与字节区间均已核对。前者词元估算 10655 变为 10656，后者保持 13717。专项通过 380 项、2453 子项。

```bash
PYTHONPATH=src PYTEST_XDIST_AUTO_NUM_WORKERS=4 .venv/bin/python -m pytest \
 tests/unit/test_{frontiers,plos,copernicus,jats}*.py tests/golden/test_{frontiers,plos,copernicus,jats}*.py \
 tests/unit/test_{xml_attribution,v11_xml_tables,table_fidelity,table_grid,extraction_problem_contracts}.py \
 tests/integration/test_fixture_provenance.py -q
```

### F12 写入区间与 Oxford Academic 设计依据

- 构造的写入中损坏与写入后损坏均把末节标题改为 Methods。旧实现从刚写出的 `sections.json` 回读作预期，第一项误判通过。已有区间数据沿用原 UTF-8 和缩进序列化，在写入前冻结摘要，验证时对照实际文件。两类损坏均报告 `occurrence_invalid`，正文改字仍报 `artifact_semantics_mismatch`，lookup 保持原报告，有损记录不复用。`PYTHONPATH=src PYTEST_XDIST_AUTO_NUM_WORKERS=5 .venv/bin/python -m pytest tests/integration/test_{frozen_delivery,cli_receipts,table_reference_delivery}.py tests/golden/test_table_evidence.py -q` 并行通过 299 项。
- Oxford Academic 在现有 6 篇之外按官方 HTTP 增补 5 篇，先看 3 篇。`gkae1110` 的 graphicalAbstract 只含 ga1 图签，区别于前一段文字摘要。`gkl627` 有 11 个 display-math 直接包含 equation 环境。`stad2675` 的 backfootnotegroup-title 管辖 6 个脚注，对照 `btaa823` 的 19 个表注紧邻显式脚注锚。现有 393 处 data-open 书目引用中 388 处单目标对应 ref-content 的 data-id 与真实 id，另 5 处成组，须分别保留。另两篇事前隔离。

### Copernicus · xml

- 既有 8 篇全文加已知 DOI 补得的 8 篇 XML、3 个落地页。另有 4 份摘要页，只核无正文与正常回退，不计全文。`CopernicusClient.fetch_result` 经 `_prepare_landing_attempt`、`_fetch_xml_payload`、`_extract_xml_payload`、`parse_copernicus_xml` 到共享 JATS。旧原件、补采及快照重提均保留 XML 处理指令。本家负责后置正文、脚注和嵌入 HTML。移去共享作者年份开关，以 `jats_mixed_citation_label`、`jats_publication_year` 明确声明本家规则。
- `acp-26-16047-2026` 按原 rid 恢复两处 post 后注前的 3 条引文及 11 个节号。回归 `hess-28-1-2024` 有 91 处引用、111 个目标，paren.42 与 paren.63 都有前注。初留的 `essd-13-4349-2021` 与 `hess-30-6963-2026` 查到复合引用位置和公式、强调层级问题后转开发。前者 162 个链接逐个可读，团体名中的 2018 仍属作者。原生 tail 保留序号 0，生成的引用分隔符按真实位置区分。对照 Copernicus、Frontiers、PLOS 18 份存量的原生来源定位与 Markdown 摘要均不变。
- `gmd-9-1937-2016` 的摘要列表有 3 项，正文 sec[3]/p[6] 列表 8 项，均保留两侧段落。Ch1.Footn1 在正文留上标及尾文，Notes 仅有一份脚注。5 张表的 94 处换行含 92 处非空尾文，均查过交付字节。全组 16 篇共 2087 处处理指令、342 处非空尾文，1602 条书目、159 图、85 表、1132 行、6122 个物理格与 9 份随文附件。原 `essd-16-1-2024` 第 24 条 DOI 链接仅有前缀，后方文本仍留在外面，保留测试 G4 冲突诊断。
- `fetch_supplementary` 在下载栏按同栏目录、文章 DOI 匹配文件。旧 8 页中有 5 页原先漏列。合计 11 页中 8 页各一份，3 页无附件，逐项核实 supplementary.md 与对象索引。移动、单列和桌面控件仅在地址与说明均一致时合为同一对象，异说明同址反例保留两个。普通 DOI、主文、书目下载等对照项排除。只验证入口及已存文件，不推断实际下载成功。
- **独立核对**　`essd-13-4175-2021` 的 34 节、48 条数字书目、5 图、1 表 12 行和 87 处处理指令。`hess-30-7177-2026` 的 38 节、109 条书目、9 图、联合代码与数据声明及 3 个页面控件对应的 1 份附件。`essd-18-8865-2026` 的 37 节、141 条书目、正文 6 图 2 表、附录 11 图 1 表。三篇的模型读回、交付及离线重建均相符。作者年份式只有 1 份存量和 2 份设计证据。未获同表多 tgroup、多 tbody 或 floats-group 真实原件。
- 新 Golden 为 ACP-26 与 GMD-9 的 XML 和 ACP 同文安全落地页。旧 8 篇出版日断言保留。交叉验证中，HESS-30-6963 的 7 处 em 外层与 PLOS `pcbi.1011437` t001 的 6 处 strong 外层由实际阅读器逐一核实。后者 4 处单一嵌套的管道表格位改为显式外层 strong，含乘号的复合项、Frontiers 复合强调和普通正文不改。专项分别通过 733 项及 66 子项、134 项及 3984 子项、62 项及 3 子项，组间有重叠。

```bash
export PYTHONPATH=src PYTEST_XDIST_AUTO_NUM_WORKERS=4
.venv/bin/python -m pytest tests/unit/test_{copernicus,frontiers,plos}_provider.py tests/unit/test_jats*.py tests/unit/test_provider_catalog{,_copernicus}.py tests/unit/test_{attachment_fidelity,xml_attribution,source_fidelity,source_audit,table_fidelity,table_grid,supplementary,attribution_fidelity,v11_xml_tables,extraction_problem_contracts,full_read_2026_10_22}.py tests/golden/test_copernicus_provider.py tests/golden/test_reviewed_copernicus_xml_blocks.py tests/golden/test_jats*.py tests/golden/test_{frontiers,plos}_provider.py tests/golden/test_xml_affiliations.py -q
.venv/bin/python -m pytest tests/golden/test_{attached_supplementary,audit_quality_regressions,frozen_artifacts,source_snapshots,targeted_source_routes,table_evidence,golden_corpus,reacquired_source_inputs,replay_source_titles}.py -k 'copernicus or 10.5194' -q
.venv/bin/python -m pytest tests/unit/test_copernicus_provider.py tests/golden/test_copernicus_provider.py tests/golden/test_jats_problem_fixes.py tests/golden/test_reviewed_copernicus_xml_blocks.py -q
```

### 共享来源、附件与已知损失

- **F01**　在 584 份历史 HTML 主文中，2142 个 `data-test=supp-info-link` 全来自 Springer 的 h3。1101 个为带 `data-supp-info-image` 的图页，320 个有明确下载或通用文件信号，其余为 PDF 698、PPT 7、GIF 6、TXT 4、TIF 4、DOC 1、R 1。原始登记仅记录 URL、位置、次序与技术类型，移除出版商标记推断。由 `_springer_assets.springer_attachment_role` 区分材料、源数据、扩展图表与评审。构造例把正文与补件指向同址，登记须分两处，漏掉后者仍触发测试侧 G1。专项 319 项和 15 子项通过。Desk #94、#28、#240 按相同输入和请求再核，三份回放结果均相符。
- **ScienceDirect**　历史主文按资源逐个盘点得到 2550 个控件或别名，不等同于下载文件数。15 份既有与 2 份新增 HTML 中，265 个图件下载和 8 个 `.e-component .article-attachment > a[download]` 分属不同容器。`_elsevier_html.attachment_role` 显式区分，去掉扩展名的最小例只验证触发条件。17 篇按实际 `none` 档运行、模型往返和交付，改前改后正文 SHA-256、索引、对象及检查结果逐篇一致，8 处材料各一次。`j.uclim.2019.100528` 两张公式图未下载，保留 `formula_degraded`。前两次探查分别混用了不同资产档和遇到已知降级中止，均不算通过。并行运行 `tests/unit/test_{elsevier_html,attachment_fidelity}.py tests/golden/test_elsevier_html.py` 通过 182 项、5890 子项。
- **F15–F16**　`source_audit._viewer_edges` 按 URL 建一次索引，保留各位置。`fmicb.2011.00094` 的 TS1–3 各有一个无表体的定义，旧 `_definitions` 重复报 6 次。互斥条件合并后按对象各报一次，仍为有损。专项 411 项通过。四条正式 XML 入口均显式指定 `xml_attachments`，通用 JATS 解析入口保留格式声明。撤掉原默认分支后通用入口漏两件，第一次专项 1 项失败，修复后 398 项和 172 子项通过。
- **F17–F18 与视频**　AIP `5.0251375` 的原生播放器含访问属性 `data-videoaccess`。新采集即移除该属性，未输出或使用其中值，重新核对当时 7 份安全副本摘要及正式投影字节。旧 Golden 的同名 25 处原本均为空容器，原件不变。快照排除此属性并登记脱敏，审计拒绝重新插入。专项 107 项通过。v1/v2 各保留两处来源，以 `video` 和首个来源角色 `video_placeholder` 明确登记无可取表示的对象，不生成图形替代或请求，`representation_missing` 继续传至报告。此行为按单个对象决定，无新持久化字段。缺该角色的旧对象仍校验表示。对象、JSON 往返与交付专项 440 项通过。
- **MathML**　`10.1021/acsomega.2c06856` 的 `#jumplink-eq35` 有两处 `msup > mrow > mo`。度号本身是整个上标，后端旧输出 `H^{{^\circ}}` 多一层。AIP `5.0188905` 与 PNAS `2208095119`、`2314265121`、`2621377123` 的 13 处度号直接在上标位置。转换前同样保护单子项分组的度号，区分带数字的度数与下标，原始 MathML 不变。构造检查先失败 3 项，修正后公式与附件专项 95 项、19 子项通过。原 ACS 全文重放的独立来源检查无问题，AIP、PNAS Golden 和附件回归合计 54 项通过。

### Oxford Academic · direct_html

- **采集**　按 DOI 复核 7 篇存量及其 24 种历史字节，后者只查结构。正式 `OxfordAcademicClient` HTTP 另获 5 篇。首次核对的 3 篇为 `gkae1110`、`gkl627`、`stad2675`，另 2 篇在规则冻结后开封。在线和快照重建共用 `_fetch_article_html_payload → _oxfordacademic_html.extract_markdown → _extract → to_article_model`。按 `.article-body`、`.widget-ArticleFulltext`、`article` 和原生摘要读取。首节前 `pqaf022` 有一段无题正文，`gkl627` 和 `stad2675` 的 2、8 段分别留在有序列表中。
- **结构与实现**　资金和贡献从 Silverchair 通用作者逻辑移回 `_author_statements`。`btaa161` 的资金为 h3，另两篇为 h2。`gkae1110` 在第一段资金后保留第二段利益声明，FN1、FN2 与首部镜像只计一次，无个人锚的共同第一作者不推断个人。ga1 含图签和图片，归摘要一次，另四图归正文。`gkl627` 的 11 个显示公式沿用 equation 环境。`stad2675` 两表在正文与弹窗分别有 9、31 对只差 TeX 外框的表示。核对原格值、顺序、跨度、样式及等宽文本，仅在明确标记的公式位置按内容比较，真实不同的副本仍诊断。表注定位限于表尾相邻原锚，6 条文末脚注单列一节。
- **独立核对**　`gkae1184` 的 51 节、46 段、16 位作者、16 单位、5 个 ORCID、1 张图形摘要和 6 张正文图、36 条书目、57 单项和 2 组成组引用、1 份附件与 17 个别名均相符。`msae048` 的 38 节、82 段、3 位作者、7 单位、2 个 ORCID、5 图、100 行内和 14 显示公式、72 条书目、125 处引用、1 份附件与 64 个别名均相符。编辑卡未计作者，联合代码和数据声明为一节。两篇均无表，14 表 124 行 794 格与 24 条表注仅有真实设计及回归依据。无作者卡和纯摘要回退仅有构造证据。
- **Golden**　新增 `gkae1110` 安全 HTML。按 `.ref-content` 的 id、data-id 和 `a.xref-bibr` 原始目标逐处绑定。`arag047`、`btaa153`、`btaa161`、`btaa823`、`gaaf013`、`nwae442` 依次新增 103、42、70、91、48、34 处单条跳转，末篇 5 组成组引用保留各目标和文字。去掉链接包装后只有 token 估计变化，旧 `pqaf022` 字节不变。12 篇共核对 396 节、677 个段落节点、75 人、86 单位、22 个 ORCID、608 条书目、900 单项和 11 组引用、59 图、611 行内和 88 显示公式、9 份附件与 224 个别名。下列六组分别通过 165、5、38、95、68、47 项，合计另有 939 子项。

```bash
export PYTHONPATH=src PYTEST_XDIST_AUTO_NUM_WORKERS=4
.venv/bin/python -m pytest tests/unit/test_oxford*.py tests/unit/test_{publisher_attribution,v11_publisher_regions,provider_bundle_registration,provider_catalog}.py -q
.venv/bin/python -m pytest tests/integration/test_mirror_delivery.py -q
.venv/bin/python -m pytest tests/golden/test_oxford*.py -q
.venv/bin/python -m pytest tests/golden/test_{golden_corpus,november_extraction_audit,frozen_artifacts}.py -k 'oxfordacademic or 10.1093 or oxford' -q
.venv/bin/python -m pytest tests/unit/test_acs*.py tests/unit/test_{aip,royalsocietypublishing,rsc}_provider.py -q
.venv/bin/python -m pytest tests/golden/test_{acs,aip,royalsocietypublishing,rsc}_provider.py -q
```

### 原树核对与附录、混排对象

- **测试侧来源独立性**　暂时令生产侧 `source_ledger.child_elements` 返回空，HTML、XML 的测试定位均漏掉题名。改由验证侧 `_inspect` 在原树上按同名同级顺序定位元数据、段落和作者卡，停用生产遍历及定位。同名作者卡、工作副本虚假标记、两类原树遍历故障均有反例。两场定向验证分别通过 527 项、45 子项和 296 项、35 子项。
- **浏览器附录**　AIP `5.0297006` 附录 79 图和 8 表、Royal Society `rspa.2021.0180` 附录 4 图均属文章，其中一幅为仅有图片的段落。由两家入口给出作用域，Silverchair 组件传递，公用登记将作用域配对写入对象及原始位置，未标注的正文照旧。下载计划在 `BrowserWorkflowClient.inventory_for_profile` 复用请求拆分，正文档排除附录媒体，全量档保留原序，文内附录仍输出。AIP 正文与全量分别选 4、83 图，Royal 分别 15、19 图并另计附件。未改候选发现与低层去重契约。两条 Royal 声明边界的初轮失败已修复，复验 392 项、28 子项通过。
- **JATS 附录**　按原件 DOI 和树路径核查 PLOS 18、Frontiers 17、Copernicus 16 篇。只有 Copernicus 四篇具备 `article/back/app-group/app`，原代码将其 17 图、14 表误作正文。按该明确层级让子节、图表继承附录角色。`essd-13-4349-2021` 的真实补充文件仍是附件，`gmd-9-1937-2016` 的 App1.Ch1.T1 仍在子节内。`essd-14-4811-2022` 正文图请求 21→15，全量 21，其中附录 FB1–FB6。`essd-18-8865-2026` 正文 17→6，全量 17，其中附录 FA1–FA11。后一篇从上节留出转开发回归。未据此扩展到直接 `back/app` 或仅有相似属性的其他模板。构造例依次暴露章节、请求拆分、测试未检出错误区域三项，修后并行验证 366 项、24 子项及 78 项通过。另由本家复核真实原件并重新留出。
- **同表图片与网格**　ACS `8b00108` 两张反应图属于各自表内的 `.fig-graphic`，图题、图片、网格及附注有原生次序。同平台另有仅图的表和仅网格的表，另查 Cambridge 三篇的七张纯图表。公用 `prepare_table` 只处理已获本家确认的同一容器，保留图和网格两种表示与同一对象 ID。仅图、仅网格、图先、网格先的构造片段用于检查次序，修前图先的片段产生两个 ID。首轮 ACS 接入尚未完成时一项失败，接通后原专项复验 276 项、4 子项通过。媒体实际交付按 ACS 本家记录。


### AIP · browser_html

- **原件**　原有 3 个 DOI 共 7 个版本，`1.39658` 仅摘要，另一个无正文的 DOM 不计。按已知引文及本刊链接用受管浏览器取得 10 篇就绪 DOM。4 篇设计，3 篇转回归，`5.0358207`、`5.0143809` 为阶段检查。各篇主响应及安全留存分别校验，未为回放取媒体。访问判定沿用正式就绪和授权事实，`5.0143809` 及既有 `5.0260731` 的外层类名与可读正文并存。
- **正常入口**　`AipClient.fetch_result` 经页面策略到 `_aip_html.extract_source_markdown`。保留旧版图容器直属子项、`ref-content` 中的引用和新版 figure、figcaption、ref-body。移除仅重复转发的 `_remove_viewer_copies`，在 Silverchair 组件显式调用本家镜像比较。`5.0143190` 五个镜像的隐藏 MathJax 字号不同，相应辅助 MathML 相同，9 图 80 式各归原图。不同公式、缺辅助公式、混合样式或弹窗独有文字均保留。`5.0299305` 表 4 的 meV/Å 在镜像 th 中仅外加无属性纯文本 roman，比较工作副本时展开。核实 10 表 337 格、表 4 的 28 格、表 1 的 c25、c34、c35 顺序。单位、属性、斜体上下文、嵌套及重复编号另有反例。
- **正文和附件**　`5.0143190` 的 84378562 说明与正文、致谢和相邻附件面板的层级关系可核，ZIP 只登记一件，保留普通同名节。`5.0299305` 附录 92991624 的 11 个容器、50 式、31 个片段在三档均保留。`5.0297006` 用 4 个 h3.appendix-title 与 h4、h5 层级识别附录，157 处图引用和 8 个表体不随请求变化。下载计划用空执行端核对，正文、全量、无请求分别如实报 4、83、0 个未交付媒体。书目 43、206、239、321 仅在 link-doi 指向解析站根且文字为完整 Zenodo DOI URL 时按可见地址保留 DOI 和链接。核对贡献段的 52 个标题别名。许可按版权段地址、图标和正文分别核实，独家授权不补 CC。
- **独立验证与损失**　`10.1063/5.0260203` 由原树逐一核对 5 作者、14 单位、6 贡献、2 作者注、4 主题、11 标题、20 段、8 图及对应弹窗、47 书目，含上标、下标、强调、16 引文锚与 24 图锚。核到模型、JSON、离线重提取、阅读文件、对象与章节字节、下载计划。复杂表、附录和视频仅有回归证据。服务层用已有公式工具配置回放 10 篇，9 篇满足请求，`5.0251375` 两个 Cadmore 播放器无媒体地址，按锚和弹窗保留两件 video 及两项 `representation_missing`，判为有损。安全快照去掉授权属性。测试辅助环境清空 Node 设置会令 `5.0143809` 的 340 式退化，两种环境分别核实，未修改生产公式流程。
- **Golden 与专项**　新增 CC BY 4.0 的 `5.0143190`、`5.0299305`，`5.0188905` 增加裸许可地址断言。测试侧比较公式字形与对应运算符，并用操作数、次序和上下标反例核对。下列两场通过 101 项、648 子项和 128 项、11 子项。第二场首次遇到 Royal 闭合积分反例，修正测试映射后重跑。

```bash
PYTHONPATH=src PYTEST_XDIST_AUTO_NUM_WORKERS=4 .venv/bin/python -m pytest tests/unit/test_aip_provider.py tests/golden/test_{aip_provider,frozen_artifacts,golden_corpus}.py -k 'aip or 10.1063' -q
PYTHONPATH=src PYTEST_XDIST_AUTO_NUM_WORKERS=4 .venv/bin/python -m pytest tests/{unit,golden}/test_{acs,oxfordacademic,royalsocietypublishing,rsc}_provider.py -q
```


### 附件范围的交叉核查

- 由 584 份历史 HTML 在解析前独立查容器、锚及下载关系。Science、PNAS 的 `.core-supplementary-material` 各 31、33 个，下载也各 31、33 个。外层复数容器分别 28、26 个，还有站外参考链接。Silverchair 五站的 `.dataSuppLink` 分别为 ACS 4、AIP 1、OUP 6、Royal 4、RSC 6 个。ScienceDirect 存量 7 个 `.e-component` 均有下载锚。其他站点没有这几类容器。
- 将原容器和文件锚置于无标题片段，原先四例均被 Springer 按其他站点类名误登记。共用层去掉这些标记，Atypon 的单复数容器归还 `atypon_attachment_role`，保留 Silverchair 和 ScienceDirect 显式入口。原先指定不存在的测试文件通配符没有运行测试。更正后以下命令通过 451 项和 5905 个子测试。

```bash
PYTHONPATH=src PYTEST_XDIST_AUTO_NUM_WORKERS=6 .venv/bin/python -m pytest tests/unit/test_attachment_fidelity.py tests/unit/test_{springer*,source_object_ownership,resource_evidence,pnas_source_sections,science_source_sections,elsevier_html}.py tests/golden/test_{science*,pnas*,elsevier_html,reviewed_atypon_springer_content}.py -q
```


### ACS · browser_html

- **存量与采集**　4 个 DOI 的 9 份全文按原始 citation_doi 核对，其中 7 份有 provenance，两份早期资料仅以归档摘要验字节，均直接看原树。4 份摘要、预览或 PDF 提示均判 `insufficient_body`。受管浏览器新采 7 篇，3 篇设计、2 篇转回归、2 篇独立。首次 `acsomega.2c06856` 因附加检查识别孤立到期字段拒存，保留输入摘要。复核正式安全投影后同路线再取，留存摘要与全文来源分别登记。`acscentsci.8b00108` 另有一次媒体所需的就绪 DOM 和两张真实 PNG，按父子关系记录。17 份页面去重 11 篇。
- **入口与结构**　`AcsClient.fetch_result` 经页面策略、`_acs_html.extract_source_markdown`，核对 .article-body 内 #ContentTab、.widget-ArticleFulltext、h2–h5 和段落包装，外部作者卡与脚注依链接归属。`prepare_citation_links` 由 .ref-list 中 data-content-id 和 mixed-citation[id] 建立别名。核对 592 条书目与别名、651 个引文，其中 94 个多目标。保留 `7b00572` 的普通 Notes 及仓库链接，正式 SI 另列。`1c00546` 的 #notes2 仅在本家明确短句和 3 张作者卡指向同注时确定共同贡献，同首字母、普通单位、监督和通讯不推断。表 1 两个各 7 行的网格共 141 格，镜像不重复。
- **表格与公式**　`2c06856` 表 8 的 2 行表头、15 行表体、163 个物理格逐一核对。8 组引文在弹窗少外层括号，仅在镜像比较时对应，继续检查网格、样式和目标顺序。5 组源文显示编号与目标不符，如 49−51 实指向 49、50、91、92，保留可见值和原生目标。`#jumplink-eq35` 中两个 H 各有一个 msup，度号已在上标内。共享 MathML 保留两个单层上标及编号 (35)。`8b00108` 的 tbl1、tbl2 由本家 `bind_table_graphic` 关联图与网格，模型、实际切片及媒体索引各归原表。fx1 为 520×149、13466 字节，fx2 为 520×186、21748 字节，均验证摘要及绑定。其他 5 张未采，保留 `media_evidence_missing`。早期混用索引和下载档的探查不作通过依据。
- **独立留出**　`10.1021/acsomega.0c01974` 核 12 作者、13 单位、10 标题、86 书目、69 引文、9 正图、1 图文摘要、18 表格物理格、2 式、无 SI。`10.1021/acscentsci.8b00718` 核 3 作者、3 单位、17 标题、56 书目、82 引文、4 正图、1 图文摘要、2 式。3 附件有 19、1、1 个原始提及，第一件含一处等价图注镜像，正文可见 18、1、1 次提及，各一定义。保留第 32 条软件版本且无年份。17 页在隔离与既有公式工具两种环境的回放一致，核模型、JSON、离线、含或不含书目的 Markdown 及章节和对象字节。
- **Golden 与专项**　新增有 CC BY-NC-ND 4.0 原生声明的 `2c06856`、`1c00546` 安全原件及 provenance。混排两图仅作本机原件和构造反例，含删除图片表示的测试。四份原有 Golden 加强署名、引文和附件核对。以下两场分别通过 46 项、4 子项和 290 项、7 子项。

```bash
PYTHONPATH=src PYTEST_XDIST_AUTO_NUM_WORKERS=4 .venv/bin/python -m pytest tests/unit/test_acs_provider.py tests/unit/test_acs_table_graphic_assets.py tests/golden/test_acs_provider.py tests/golden/test_publisher_source_fidelity.py::test_group_citations_keep_all_popup_targets_and_visible_labels tests/golden/test_publisher_source_fidelity.py::test_silverchair_in_page_grid_owns_its_caption tests/golden/test_publisher_source_fidelity.py::test_silverchair_table_title_preserves_sibling_paragraphs tests/golden/test_publisher_source_fidelity.py::test_acs_inventory_is_shared_across_article_download_and_image_index -q --tb=short
PYTHONPATH=src PYTEST_XDIST_AUTO_NUM_WORKERS=4 .venv/bin/python -m pytest tests/unit/test_v11_publisher_regions.py tests/unit/test_publisher_attribution.py tests/unit/test_source_audit.py tests/unit/test_table_grid.py tests/unit/test_table_fidelity.py tests/unit/test_v11_xml_tables.py tests/unit/test_retained_object_links.py tests/integration/test_mirror_delivery.py tests/golden/test_aip_provider.py tests/golden/test_oxfordacademic_provider.py tests/golden/test_royalsocietypublishing_provider.py tests/golden/test_rsc_provider.py -q --tb=short
```

### Royal Society Publishing · browser_html

- **存量与补采**　7 篇各有一份刷新主件，另有 6 份早期 original 和 19 份 provenance 关联全文版本。同 DOI 合组。受管浏览器分别按已知 DOI 取得 8 篇就绪 DOM，4 设计、1 转回归、3 独立。15 个 DOI 的 40 份不同全文均经过 `RoyalsocietypublishingClient.fetch_result`、本家 `extract_markdown`、JSON 往返、`extract_source_payload` 和实际字节交付。图表弹窗、书目和附件在主件内。新件未另外下载媒体或附件文件。
- **辨别边界**　正文在 .article-body 的 #ContentTab、.widget-ArticleFulltext 下，旧 .ref-content 直属书目与新 .ref-body 分别核对。`rspa.2024.0753` 有 86 条实际书目、85 条元标签，保留 86 条原书目。旧 .fig-caption 与新 figcaption、.fig-modal、同表弹窗由 Silverchair 组件复用。`rsos.150470` 的旧图 1、3 有指向图 2、4 的下载项，刷新件方向相反，`rspa.2021.0180` 另有 5 个邻图入口。交叉核对本图查看入口和预览。材料由本家显式启用平台角色和别名，空 Figshare 容器不产生附件。
- **声明和附录**　`rspa.2024.0753` 与 `rstb.2022.0029` 的 h2.dataavailabilitystatement-title 各带两个直属段，修正为 data_availability，保留旧 h2.backsection-title 和正文同词反例。前者 h2 #19445537 下 A、B 两个 h3 同级，B 的三道公式及编号原序保留，Supplementary data 另起。`rspa.2021.0180` 的附录 A 先有独立图片后有 F16，B 有 F17、F18。四图与来源均在 appendix，正文档 15 图，全量 19 图加 1 附件。
- **续段**　`rsos.201188` 的 3 份原件均有 20 个 h4.formalstatement-title，按匹配 ID 的 .statement 与同组父级边界，4 个普通段依次归还 h3 #17449267、#17449282、#17449296、#17449302。刷新原件对应字节 [24018,24518)、[37767,38628)、[50583,50670)、[52177,52290)。核实 50 标题、55 个命题内容块、15 个命题内陈列式及各续段两侧。故意错挂父节及续段均能检出。无关系标记和普通 h4 保留原层级。该篇仅修订既有预期 sections 54→58、body_sections 43→47。正文仍为 89171 字节，SHA-256 为 `0a34c07d6a186b92d8757e90f2710cee30a85d833342292cf8834b4a06165d11`。
- **独立验证**　`10.1098/rsbl.2016.0936` 一幅正文图与单元内 GIF 分别登记，四条表注归原表。`10.1098/rsos.170641` 的 Box 1 和 3 张表共 43 行 248 格。`10.1098/rspa.2019.0051` 核实 18 图、6 表、3 附件，附录 A 中六个内容块含 5 式。此前 `rspa.2020.0582` 的 9 式共 10 个闭合积分被测试侧误报，已转回归。模型与字节原本正确，测试补 ∮ 对应关系后重核 112 式，另验普通积分、字母和下标丢失反例。真实附录表、仅工具条书目、同图复用和仅弹窗独有表注仍无本家真实例。
- **Golden 与专项**　新增 CC BY 4.0 的 `rspa.2021.0180`、`rspa.2024.0753`。下列五组分别通过 87 项和 7 子项、99 项和 1543 子项、12 项、7 项、10 项和 2460 子项。

```bash
PYTHONPATH=src PYTEST_XDIST_AUTO_NUM_WORKERS=4 .venv/bin/python -m pytest tests/unit/test_royalsocietypublishing_provider.py tests/golden/test_royalsocietypublishing_provider.py tests/unit/test_attachment_fidelity.py tests/unit/test_publisher_attribution.py -q
PYTHONPATH=src PYTEST_XDIST_AUTO_NUM_WORKERS=4 .venv/bin/python -m pytest tests/golden/test_golden_corpus.py tests/golden/test_publisher_source_fidelity.py tests/golden/test_requested_template_evidence.py tests/golden/test_audit_quality_regressions.py -k "royalsocietypublishing or 10.1098 or royal_ or test_original_silverchair_article_requires_downloadimage_unwrapping" -q
PYTHONPATH=src PYTEST_XDIST_AUTO_NUM_WORKERS=4 .venv/bin/python -m pytest tests/unit/test_v11_publisher_regions.py tests/unit/test_audit_quality_regressions.py tests/golden/test_reviewed_html_publisher_content.py -k "royalsocietypublishing or 10.1098 or royal_ or test_silverchair_modal_equivalence" -q
PYTHONPATH=src PYTEST_XDIST_AUTO_NUM_WORKERS=4 .venv/bin/python -m pytest tests/unit/test_royalsocietypublishing_provider.py tests/unit/test_aip_provider.py -k "contour_integral or math_verification" -q
PYTHONPATH=src PYTEST_XDIST_AUTO_NUM_WORKERS=4 .venv/bin/python -m pytest tests/integration/test_fixture_provenance.py -q
```

### RSC 设计前核对

4 个 DOI 各两个版本共 8 份原件。刷新版本中 16 张作者卡和 4 处作者脚注，历史版本按 16 个 citation_author 及其相邻的 19 项单位核对。`.widget-ArticleFulltext` 内按 .jumplink-heading、data-section-parent-id 和图表镜像确认归属。`c4sc02365j` 有三张带弹窗的表和 26 个书目组。两版的许可声明段 `.permissionstatement-section-wrapper .license .license-p` 均明示 CC BY 3.0，另有无文字的 4.0 隐藏模板图标，按本文实际声明取值。四篇的官方 .widget-ArticleDataSupplements 内 dataSuppLink 各为 3、1、1、1 个，无别名。CCDC 和参考文献内的链接另行保留。可接入平台附件控件与别名并核实许可。其他跨刊作者、书目及图表差异待新原件确认。


### PNAS 留出缺口复核与 Silverchair 附件迁移

- 早先四个 PNAS 候选均已记录超时，未重新请求。后续其他站点已能就绪，另从 `2611696123` 推荐卡确认一个未见过的正式全文网址，预留 `10.1073/pnas.1700295114`。沿用受管浏览器一次导航，2026-12-31 06:07:04 至 06:11:05 UTC。连接 0.887 秒、导航 137.667 秒、正文等待 60.004 秒仍未就绪，整次耗尽预算。结果 `browser_connect_timeout`，未留存可核实的 HTTP 状态，不能推断拒绝访问。五次均无独立主件。后续不为补数继续重取。
- 迁回 Atypon 容器后，3 份 Golden 和 3 份 Desk 重新按源定位核实 10 段摘要、220 段正文、26 个陈列式、22 图或影片、2 表 44 行 305 格、384 条书目和 10 个附件。计两个影片播放器、两套各自原生题注。六篇的 `body.md`、`sections.json` 和 `objects.json` 共 18 份与旧回放逐字节相符。另核 10 份旧全文的 11 个控件，4 份有 10 个控件的摘要仍只算摘要页。以上均为回归。`PYTHONPATH=src PYTEST_XDIST_AUTO_NUM_WORKERS=4 .venv/bin/python -m pytest tests/golden/test_pnas_source_sections.py tests/unit/test_pnas_source_sections.py -q` 通过 44 项。
- RSC 确认原件后，Silverchair 五站均由本家显式传入平台组件或本家扩展。无面板落地页的文件控件由平台确认，去掉公用 `_html_role` 中的五站判断和重复的 OUP 查询字段处理，清理未使用的 `attachment_widget`。删前删后对 ACS 11、AIP 13、OUP 12、Royal 15、RSC 4 份主件逐条对照。398 个来源位置含 358 个别名，角色、规则、目标序列摘要和别名所指位置均一致。跨五站的无控件落地页与文章页同链接为构造边界例。

### Frontiers 空响应与 XML 输入的区分

- Silverchair 与附件专项首轮有 3 项失败。RSC 为许可预期仍读到隐藏图标，两项 Frontiers 失败均来自 `fmars.2023.1101972` 的重复附件发现。原 XML 的 SM1 只有 `Table_1.docx`，原 API 有一条真实下载项。先用两件原始输入，第二次将接口替换为空数组。第一次解析出的地址覆盖了独立 XML，导致第二次未调用接口而沿用成功结果。空数组属于受控变体。
- `_attached_index` 仅在已有文章注册表时同步更新其文件表示与原序。未绑定响应的独立 XML 保留原始控件。复核空数组时，随文和独立两路都重新查询，保留 SM1，均报 `supplementary_url_unresolved` 且发现不完整。首次成功清单不受影响。另以 7 篇有真实 API 响应的原件核对模型、随文、独立与离线，4 篇的 7 个目标均与接口相符。`fmicb.2011.00094`、`fmars.2019.00260`、`fmars.2019.00227` 各一个明确控件，真实接口均为空，均保持发现不完整。请求清单和原始链接在各次核验中分别检查。


### Annual Reviews 原树与补采前提

- 原有 5 篇主件和同 DOI 10 份历史 HTML。正文依次位于 #html_fulltext、#itemFullTextId、#html-body。核对 articleSection 的分隔和嵌套、作者卡、声明、带媒体的图注。图注中的许可只属于原图。`annurev-neuro-062111-150343` 在 #supplementary_data_contents 下第 2、7、9、13、15 段以同篇 itemId 关联 1 PDF 和 4 MPG，摘要区的媒体落地页另行处理。
- `annurev-med-120811-171056` 的第二段也有一件同篇 PDF。早先跨站盘点只在原件同目录查 provenance，缺少 canonical 时用了旧样本的 PDF 地址，该轮少算了这个控件。两版 HTML 的 provenance.final_url、og:url、baseline_input.source_url 都指向同一正式文章路径。两版按正式地址均已发现一件，无需改 PDF 行为或放宽身份检查。全库重新按 SHA-256、采集路径和路线关联地址。
- 新采设计原件 `annurev-control-042920-020211` 七人各有 1、2、3 上标，作者注中的星号无实名指针，保留说明。`annurev-neuro-112723-024516` 前两位署名各有 1、2、*，第三位只有 1、2，#afn1 的声明句式不同。`annurev.med.53.082901.103929` 的预览 h2 后有独立 .tl-main-part，与正文的 Abstract 核对后方可确认等价。由本家处理前后置区、署名和附件，独立校验按实际多机构与明确指针核对。


### 附件扫描的地址校正和联合复验

- 复查 584 份 HTML 原件。Desk 按同份快照，ScienceDirect 按本页的记录，Golden 按相对路径、SHA-256 及必要的路线核对 final_url。IEEE REST 同一文件有两个来源记录，使用路线明确的记录。第一轮地址歧义时中止，核实后重跑。以 05:21 UTC 的已校验本地代码备份重放，得到 2551 个入口与别名。相对前述初查 2550 个，唯一增加的是 `annurev-med-120811-171056` 的附件。06:20 UTC 的实现也有 2551 个，按原路径、角色、目标序列摘要和是否别名核对无差异。仅 7 个旧 ScienceDirect 控件由通用 `publisher.material_section` 改记为本家 `elsevier.component`。
- 追加 Frontiers 专项后第二场 305 项通过，仍有 RSC 许可测试一项失败。按本家同区明确许可文字及空文字模板图标的原生关系修正独立校验，以下整场复跑 306 项、11 子项通过。IEEE 测试中的 XML 外形 HTML 片段产生两条 BeautifulSoup 警告。

```bash
PYTHONPATH=src PYTEST_XDIST_AUTO_NUM_WORKERS=6 .venv/bin/python -m pytest tests/unit/test_{attachment_fidelity,source_object_ownership,acs_provider,aip_provider,royalsocietypublishing_provider,rsc_provider,oxfordacademic_provider}.py tests/golden/test_{acs_provider,aip_provider,royalsocietypublishing_provider,rsc_provider,oxfordacademic_provider,attached_supplementary}.py tests/golden/test_frontiers*.py tests/unit/test_frontiers*.py -q
```


### Copernicus · 附录及相邻公式再验证

- 本轮共增加 11 份 XML、3 个落地页。合并 8 篇存量，共 19 个 DOI。按首次分组追溯，3 篇直接设计，`essd-13-4349-2021`、`hess-30-6963-2026` 在第一轮转开发，`essd-18-8865-2026`、`essd-14-1917-2022` 在附录核查中转开发，四篇均列 regression。最终独立留出 4 篇。19 篇含 2323 条文献、212 图、132 表、1986 个物理行、11256 格及 9 份材料。6 篇附录共 28 图、39 表。
- 先前 4 篇 45 个附录节逐项复核。GMD 9 在 `App1.Ch1.S1.SS2` 第 3 段与第 4 段之间有一张 8 行 4 列的表，表体区间 [91776,96963)。文末另有空的 float app，无实物。ESSD 13 的 supplementary-material 在附录 A 内与两张表同级，内含 inline-supplementary-material，独立补件节仍有该附录为父节。ESSD 14 的 TA9a、TA9b 及 ESSD 18 的 TA1、FA1–FA11 逐项核实。增强 GMD 9 真实 Golden，新增 ESSD 18 的 CC BY 4.0 原件、来源记录和请求范围验证。
- **新回归**　`essd-14-1917-2022` 的 ref[320] 在 DOI 后有 `, 2021..`，按末年字段取 2021 并保留两个句点，只有 DOI 内数字不补年。4 张表中 14 对行内公式直接相邻，Ch1.T5、Ch1.T10 各一对在语义 HTML，T15、T16 的 12 对在 10 个 Markdown 单元格。原先公用表格按单个公式输出，界符连成双美元号。两个最小反例分别复现，`table_parts._inline` 现将紧邻公式的闭开界符分隔，已有文字和空格不重复。原件初次 32 项交付问题消除，另核 242 节、332 书目和 118 个对象出现区间。
- **旧基线**　原 16 篇回放中 15 篇正文逐字节不变。GMD 17 原 XML 的 Ch1.T1 tbody 第 17 行第 3 格中，M44 为双撇等于 0.5，随后 M45 为度符号，两者直接相连。仅在 `extracted.md` 第 245 行界符间加 1 个空格。表体 [36191,40090)→[36191,40091)，其后偏移同步加一。核实 114 个区间、35 对原有窄空格与正文同文表达。旧 `essd-16-1-2024` 的 ref[24] 外链在原始来源截断，保留 `reference_target_mismatch` 记录。
- **新独立留出**　`10.5194/essd-14-5573-2022` 的 53 节、115 书目、19 图、2 表、366 格无附录，正文与全量均请求 19 图。`10.5194/essd-12-3269-2020` 共 206 节、274 书目。附录 A 的 12 表含 240 行 1583 格，A2 三张、A9 两张同号表分别登记。B 有五幅图，C 有七个下级节。正文请求 9 图，全量 14 图。与 Global Carbon Budget 2021、2022 同系列，不同研究期和 DOI。两篇均核原树、模型 JSON、断网重建以及实际正文与双索引，二进制只验请求计划。前两篇独立留出仍为 `essd-13-4175-2021`、`hess-30-7177-2026`。
- 下列专项依次通过 115 项，152 项和 66 子项，146 项和 3984 子项，4 项和 2442 子项。

```bash
PYTHONPATH=src PYTEST_XDIST_AUTO_NUM_WORKERS=5 .venv/bin/python -m pytest tests/unit/test_{table_grid,table_fidelity,markdown_render_ir,v11_xml_tables,jats_problem_fixes}.py -q
PYTHONPATH=src PYTEST_XDIST_AUTO_NUM_WORKERS=4 .venv/bin/python -m pytest tests/unit/test_copernicus_provider.py tests/unit/test_provider_catalog{,_copernicus}.py tests/unit/test_jats*.py tests/golden/test_{copernicus_provider,reviewed_copernicus_xml_blocks,jats_problem_fixes,jats_object_contents}.py -q
PYTHONPATH=src PYTEST_XDIST_AUTO_NUM_WORKERS=4 .venv/bin/python -m pytest tests/golden/test_{attached_supplementary,audit_quality_regressions,frozen_artifacts,source_snapshots,targeted_source_routes,table_evidence,golden_corpus,reacquired_source_inputs,replay_source_titles,full_read_2026_10_22}.py -k 'copernicus or 10.5194' -q
PYTHONPATH=src PYTEST_XDIST_AUTO_NUM_WORKERS=4 .venv/bin/python -m pytest tests/integration/test_fixture_provenance.py -k 'acquisition_bytes or golden_manifest or manifest_sample_assets or primary_replay_binding' -q
```


### Wiley 与 Cambridge 的元数据来源

- Wiley 13 篇刷新主件均为未展开的详情占位，同 DOI 旧原件中 11 篇有 `#pane-pcw-details > section.info-tab-wrapper`，含 publication-history、keywords 及 10 篇 research-funding。`gcb.16011`、`gcb.16414` 有六个日期，`gcb.16758` 四个，另外八篇各五个。2004GB002273 的关键词中 CO 的 2 有原生下标。可由 Wiley 显式接入已有 `include_details`，不让共用组装层按站名读取面板。九篇的补充材料面板中，文件锚与同一行的说明、Data S1 或 Appendix S1 有别于正文图片、引文和数据可用性链接。
- Cambridge 三份已用于设计的主文各只有一个复数 `citation_keywords`，内含多项分号分隔的词组。两篇 JFM 分别包含 internal waves 等三项和 ocean circulation 等三项。单数 `citation_keyword` 内分号只作边界反例，不能据此给全体站点拆分关键词。后续由本家复核元数据合并和两种入口。


- 追加对照两站的 `/action/downloadSupplement` 原始锚。Wiley 的 9 个在 `.article-section__supporting .support-info__table`，Taylor & Francis 的 6 个在 `.supplemental-material-container .supplement-box`，均有且仅有一个带扩展名的 `file` 项。文件名读取可在 Atypon 现有附件模块共用，另三种参数名仅有原契约用例，不折算实证。Wiley 的 gcb.15322 同行 `td[headers=article-description]` 是直接文本，gcb.16758 是 Figure S1–S7 七段，gcb.16998 是单段 Data S1。各自归文件说明。Taylor & Francis 的 `.captionText` 和标题应按原盒子归属。
- Annual Reviews 的 control-030123-013355 三版和新 neuro-112723-024516 的 `.item-meta-data__article > li > .article-licence-description` 直接写明 CC BY 4.0，无超链接，另述第三方图注。图注中的 CC BY 4.0 或 CC BY-SA 3.0 只适用于相应图，不写成文章级许可链接，也不补写推测的 URL。旧模板 med 与 control-042920 声明保留全部权利，限本地原件核读。


### Annual Reviews 的新版标题

- 预留的 `10.1146/annurev-control-030624-011240` 转开发。2026 模板的 `.tl-main-part.title` 下有原生 `h2.section-title`，也出现编号 `span.label` 紧邻 h3 或 h5。标题级别、编号、行内结构应从对应原节点读取，不再将整组 div 或 span 另造一层标题。独立核读首轮见 21 个行内差异、2 个段落缺失和 2 处来源未认领，需分别核对正式入口与测试侧标题枚举。相邻正文和标题内真实 span 保持原位。
- 另有 2002 的 med.53.082901.104018 及 neuro-112723-035356 按原预留继续独立核对。新版备选为原件链接 `10.1146/annurev-resource-120524-040849`、`10.1146/annurev-control-060523-010720`，按实际模板缺口决定是否采第二篇。

### RSC 的留出转回归

- `10.1039/D6SC06662C` 公开文章返回 HTTP 200，页面已就绪，主栏却停在 3.3 节 `#55582878-content > p > em` 后的句中。目录 21 个数字锚中前 6 个命中，后 15 个连续缺失，涉及 12 个正文节和数据、致谢、书目。头部 228 条 citation_reference、文中 346 个 xref-bibr，无书目列表，尾部区域和站点页脚也不在 DOM 内。头部许可为独立来源。无原生付费墙或预览标记，成因未定。此份只登记局部原件。另核 D1RA03446D、D3DD00117B、D6SC06524D 的 11、27、19 个数值锚逐个命中。可用已命中的前缀与缺少正文尾段、引用与目录书目矛盾共同判明该次输入不全，按已有 `INSUFFICIENT_BODY` 处理并保留所得章节。不按长度、孤立坏链或无目录降级。
- `10.1039/D2GC02161G` 的 tab2 有两份各 63 格的表示。原位 27 个 `.fig-graphic > a.jumplink-placeholder[data-filename] > img.content-image[path-from-xml]` 分别与相邻弹窗 `graphic[position=anchor][id][href] > alt-text` 的标识、原文件名、替代文本一致，四处脚注对应 data-open 与 rid。原先只检查 inline-graphic，造成另计图和脚注冲突。本家可在同表同格比较 ID、目标和替代文本，仍要保留不同 ID、图源、文本、样式或脚注的真实差异。两篇均不再作独立证据。


### Wiley 的结构化书目字段

- 在 13 份刷新原件中，1010 个 `li[data-bib-id]` 各有一个直接 `span.pubYear`，gcb.16011 第 19、21、51、53 条含 2015b、2015a、2019b、2019a。通用括号年份规则未覆盖这类来源，如 gcb.16455 的前三条。对应原生年字符串可以完整填入 `Reference.year`。现有 `Reference.title` 同样可取明确的文章或章节题名。922 条为 articleTitle，23 条 chapterTitle 与 bookTitle 并存，30 条仅 bookTitle、30 条仅 otherTitle，另 4 条 otherTitle 与 bookTitle 共存、1 条多个 otherTitle。歧义不猜，保留原书目文本、标号、链接和样式。仅在本家处理。
- Wiley 同一行的说明、`support-info__table`、`article-section__supporting` 和 aria/data-suppl 范围已交给本家，通用层移除对应分支。Wiley、Annual Reviews、Taylor & Francis 的 24 个存量输入共 21 个材料控件，按原位置、角色、URL 序列摘要和别名核对与此前结果相同。文件名参数和点击交付等专项并行 416 项及 68 子项通过。本批较早的详情专项为 264 项和 68 子项，生产类型检查当时 422 文件通过。

- Wiley 历史详情区有 10 篇共 28 条 `section.research-funding > ul > li`。机构在条目开头，18 条一个编号，5 条两个，5 条无号。gcb.15322 第一个编号的逗号分隔第二个编号，gcb.16455 只有 NASA Postdoctoral Program。cas.16395、gcb.16745 在正文另有 FUNDING INFORMATION 段，两个来源按原序分别保留。现行公式入口 `prepare_source_images → _formula_pairs` 在工作副本将同位的数学图片与后随 MathML 或单个 MathJax 表示按路径核对并绑定，和通用转换函数中反查前一个 Wiley 兄弟节点重复。应由本家先确认唯一匹配，保留不等路径、不相邻及缺图的区别。


### 署名入口的共同部分和站点选区

- **源树**　417 份 Springer 输入中 415 份有 `.c-article-header [data-test=authors-list] > li > [data-test=author-name]` 共 4289 个署名位置，含同 DOI 历史版本。414 份含 3285 项机构，413 份有对应作者列表。s10584-011-0143-4 同时有五个姓名位置与五个机构，不能按下标配对。s41467-022-32108-3 的两个机构作者另有成员。408 个存量 DOI 涉及的 411 个版本有 531 处 `data-corresp-id`，与 corresp- 锚对应。同文中同名者、组作者以及机构和说明的实际列表层级与 Atypon 卡片不同。
- **原文对照**　PNAS 29 篇的 `#tab-contributors [property=author]` 有 193 个作者位置，页面整树同属性出现 386 次。卡片内 280 个机构和 37 处邮件。pnas.2305050120 中 `#acknowledgments` 嵌套节按 Author contributions 标题归属，另有直接致谢段和其他同级节。Science 的 31 份有 335 个卡片作者、461 个机构、40 处邮件。sciadv.abf8021 的按人 `.core-credits` 与文末全文贡献为不同声明。science.ady3136 另有 `data-type` 分节。sciadv.aax6869 的同段多项粗体标签先后出现，段中同词不充当开头标记，普通致谢和利益冲突不并入资助或贡献。
- **迁移边界**　此前共享函数同时搜 Springer 和 Atypon 的选择器，将两种格式的卡片、联系方式、声明区域读法归回既有 Springer 作者模块和 Atypon 入口，Science 的同段粗体边界由本家提供。留在公共层的是已确认署名位置、来源锚、ORCID、署名与机构、注释及资助声明的双向绑定。迁移前先按真实原件、同一文章根和地址冻结 477 份实际字段及关联的有序摘要，另用来源独立预期验证。此轮为跨家共用代码复核，不计新的独立留出。
- 删掉 Wiley 的公共公式兄弟查找和资助面板分支后，公式、详情、声明及 Atypon 等专项 304 项、24 子项通过。584 份历史 HTML 中，仅 Wiley 有 `.fallback__mathEquation[data-altimg]`，4 份刷新稿共 81 个，其中 70 个紧邻 MathML，11 个为 MathJax 包裹。历史枚举中另查到 9 份含 188 对，包括同篇版本。每个均唯一配对，不作去重篇数。


- **结果**　同一构造页放入两组不同姓名和机构，分拆前 3 个用例均误取两人。现在由 `_springer_authors.springer_attribution` 和 Atypon 的 `contributor_attribution` 分别提供已选卡片与字段，`_science_sections` 指定同段声明，`_attribution.linked_attribution` 绑定已选来源。477 份原件与此前各自全字段摘要一致，Springer 按输入累计 4289 个署名、3285 项机构、481 条说明、408 条贡献和 58 项资助。PNAS 193、280、77、27、0，Science 335、461、80、295、207。新构造例和全部原有 F04 错序、错人、缺边反例及相关回归共同通过。类型检查发现 Wiley 新面板节点与计数器变量同名，交本家修正，修正前不计通过。

```bash
PYTHONPATH=src PYTEST_XDIST_AUTO_NUM_WORKERS=6 .venv/bin/python -m pytest tests/unit/test_wiley*.py tests/unit/test_{annualreviews_provider,attachment_fidelity,cambridge_provider,html_shared_helpers,provider_catalog}.py tests/golden/test_{wiley*,annualreviews_provider,cambridge_provider}.py tests/unit/test_{tandf_provider,source_object_ownership}.py tests/golden/test_tandf_provider.py tests/integration/test_supplement_click.py -q
PYTHONPATH=src PYTEST_XDIST_AUTO_NUM_WORKERS=6 .venv/bin/python -m pytest tests/unit/test_{wiley*,html_shared_helpers,atypon_browser_workflow_markdown,attribution_fidelity,formula*,mathml*}.py tests/golden/test_{wiley*,html_shared_helpers,annualreviews_complete_formula_assets,tandf_formula_sources}.py -q
PYTHONPATH=src PYTEST_XDIST_AUTO_NUM_WORKERS=7 .venv/bin/python -m pytest tests/unit/test_{attribution_fidelity,science*,pnas*,springer*,wiley*}.py tests/golden/test_{pnas*,science*,springer*,wiley*}.py -q
```

三场分别为 416 项和 68 子项、304 项和 24 子项、342 项和 15 子项。

### 后续浏览器原件差异

- RSC 同入口再取 D6SC06662C 后，目录 21/21、书目 228/228。先前部分件与此次完整件分开保留，按一个 DOI 计回归，未获得证据说明上次截断发生的环节。C4GC01628A 有 26 处定位的单元格图，不必再取 C7GC02892J。预留 D2DD00146B 的 8 个空槽紧邻 `mjx-container.MathJax > mjx-assistive-mml > math`，前 4 个为实数符号、后 4 个为带帽的 σ，现出现 6 个内容缺失诊断和拆段。转回归，按紧邻且完整、同位的数学表示区分空控件与内容。保留孤立及不同内容的反例。备选留出 D2DD00133K。
- Annual Reviews 的 environ-111523-102238 以 h3 为 `.title` 的节标题，下接编号与 h4、h5。med-043024-012626 的 100 条中 97 条有 DOI，其中 61 条紧随末页、29 条紧随首页字段。署名与页码仍按各字段原值，正式模型有空格，独立验证将这 90 处读为连号。按相邻的原生字段验证分隔、值和 DOI 目标，缺空格或错 DOI 仍应失败。两篇转回归。


- RSC 的完整 D6SC06662C 在致谢标题 55582952 后只有首段引用该 parent-id。此后五组父标识 55582954、57、60、63、66 各自关联一项图及姓名说明和一项紧邻简介，接着是书目。未给节标题。应按父标识、独立面板、图注及相邻简介识别为独立尾文，保留原位置，不给图或节造标题。D6SC06524D 使用同类图控件的无编号公式没有该图注与成对面板。
- Wiley 历史 gcb.16011 的 `#pane-pcw-details .info-tab-wrapper section.details > ul.cross-mark > li > div.manuscript` 内有无 alt 的 CHORUS 徽章，紧邻本稿 `/doi/am-pdf/` 链接。10 个正文 figure 另被加了一个徽章对象。应保留可见的 Author manuscript 及其原链接，排除只为该链接展示的界面标记。其他 10 份展开面板无此组合。原件位置和反例与公式配对无关。Wiley 节点变量修正后，422 份生产文件的类型检查通过。


### Annual Reviews · browser_html

- **样本**　存量 5 篇 15 份完整版本，另有 11 份同篇 JSON 未计为主文。受管浏览器按既有文章链接定向补得 9 篇就绪 DOM，无另行子件。3 篇设计、3 篇独立发现新结构后转开发、3 篇保留独立。合并 14 篇 24 份。走 `AnnualreviewsClient.fetch_result → extract_markdown → _article_dom → _take_references → render_source_sections` 后组装文章。全部按原始 `#html_fulltext > #itemFullTextId > #html-body` 对照，覆盖前体和尾部 .articleSection、图注公式、术语弹窗和同级浮动框。
- **署名与层级**　control-042920 的 7 人各有 3 个机构，恢复 21 条映射。只有声明有星，无姓名指针，声明不推断所属。neuro-112723-024516 恢复 6 条映射，3 人中仅前 2 人有星。旧式双题签保留印刷标记和粗体，仅在语言、题签、完整富文本一致时合并同一摘要。control-030624 的 2.1 节有跨浮动框的两个内容区间，35 节、150 条书目及层级均核。environ-111523 的 h3、h4、h5 标题和 13 处相邻编号逐项核实。只有同锚、同题的导航和实际书目相符时消除重复标题，正文同名节仍在原位。med-043024 的 90 个 DOI 紧邻页码的来源核对已恢复，正文摘要未变。
- **附件**　由本家 `attachment_role` 和 `material_fields` 检查 `#supplementary_data_contents` 中本站 /deliver/fulltext/ 的唯一 itemId、同篇 /content/suppdata/ 和序号。正文同址、别篇、重复参数、跨站与多媒体落地卡片均不冒充附件。neuro-062111 的第 2、7、9、13、15 个 p 分别是 1 份 PDF 与 4 个 MPG，med-120811 的第 2 个 p 是一份 PDF。两篇新增原件回归按随文和独立附件核同一对象 ID、标题、说明、URL 及 UTF-8 区间。没有改动下载、PDF 或回退策略。
- **独立核对**　`10.1146/annurev.med.53.082901.104018` 旧式摘要、Key Words、PPAR 层级，30 节、183 条书目、3 图 1 表。 `10.1146/annurev-neuro-112723-035356` 4 人同机构，仅前 3 人有共同贡献指针，36 节、165 条书目、3 图。 `10.1146/annurev-resource-120524-040849` 有主题和 JEL 两组关键词，3 人 5 机构 7 条映射，19 节、108 条书目、2 图、32 个公式图片。三篇分别核 32、38、21 个章节区间及 16、10、78 个对象出现或交叉引用。h3/h4/h5 组合、页码紧贴 DOI 和附件仍只计开发或回归证据。
- **Golden 与边界**　新增 neuro-112723-024516 的 CC BY 4.0 文章安全原件和来源记录。图 2 另有署名和 CC BY-SA 3.0，未附第三方图片。对一个广告框额外去掉 query，三阶段摘要分别记录，正文和两份索引去参数前后逐字节一致。24 份均核模型 JSON、正式交付和安全快照离线重提取。旧编号标题在影子字段折叠空白，富文本、可见内容和最终 Markdown 一致。4 篇 6 份原件的原生 GIF 仍 `formula_degraded`，新增样本未下载外部二进制。正式专项 81 项通过。

```bash
PYTHONPATH=src PYTEST_XDIST_AUTO_NUM_WORKERS=4 .venv/bin/python -m pytest tests/{unit,golden}/test_annualreviews*.py tests/unit/test_publisher_attribution.py tests/unit/test_v11_publisher_regions.py tests/unit/test_provider_catalog.py tests/golden/test_publisher_source_fidelity.py tests/golden/test_attached_supplementary.py tests/golden/test_supplement_click_identity.py -k 'annual or annurev or 10.1146' -q
```

### 阶段复查与 IEEE F01 的来源证据

- 共享署名和公式调整后，中间 unit 有 4659 项通过、445 子项通过、1 个新构造用例失败。Wiley 的 `Manuscript diagram` 是图片原生替代文本。按[短标签契约](extraction-rules.md#rule-short-markdown-image-alt-labels)核对，`objects.json` 存 source_alt 与唯一定位，`body.md` 的一处字节对应 `![Figure](原始地址)`。误删相邻手稿链接或文字的独立反例仍失败。两项专项复跑通过，不替代全量复跑。
- 中间 integration 有 974 项通过、6 项跳过、2530 子项通过、2 项失败。IEEE 的 `skip_item` 和 `skip_response` 均判请求未满足，但 `fidelity.issue_codes` 缺明确原因。原件 `10.1109/RITA.2026.3668995` 的 acquisition/source-completion-2026-09-18 中 003、004 书目响应分别 30 项和 12 项，006 是同文多媒体响应，含一项 `/multimedia/0`。该原件与简化稿在文件名、文件路径、大小、类型、题名、DOI 相同，但说明有差异且原件另有 author；简化稿不能当成原始接口。应核对实际已取得响应和入账去向，不能靠额外请求或深验重建修复。
- RSC D2DD00146B 的 4 个隐藏字形 σ 与 MathML 的对应字形相同。消除同一表示的重读后 8 组均保留，保留异字反例及原来的 12 个原生位图回退。C4GC01628A 在 Visual Abstract 后 17 个平铺正文容器按同一个父 ID 组成无标题节，13 段、3 图、1 表、6 个编号公式，下一同级为 Conclusions。因原归属错位转开发，另补 C7GC02892J。D2DD00133K 首次只获得前 33 项书目，头部和文内链接均有 66 项，后 33 个引用目标连续缺失且末项截断，脚注目标、许可和站点页尾同缺。局部原件不计独立，现有正文保留，单独未声明书目数或一处坏链均不足以据此判定截断。

### MDPI 与 Taylor & Francis 的设计前实证

- **MDPI**　9 份刷新稿是 `#article-contents.prose-article`。同 DOI 的另 17 个历史文件中 16 个走 `.html-article-content` 下的 .html-body 与 .html-back，另一个 foods 是早期新版。s23010001 的 `section#app1-sensors-23-00001 > .html-p > a` 以 /article/本篇 DOI/s1 指向补充表，同行有完整说明。旧件的 `#supplementaryModal` 内同一 li 的 `supplementary_file1` 指向相同编号的 /1424-8220/23/1/1/s1，实际 href 带版本参数，应保留点击原址和两处来源。rs16010010 及该文书目都有 /s数字 结尾的 DOI，不能凭后缀归补件。可将已配对的原始 href 保存在构建期 AttachmentEntry 内，本家决定取舍，公共层不识别模态框模板。
- **离线差异**　9 份刷新稿有唯一 canonical，`script#__NUXT_DATA__[type=application/json]` 通过页面路径对应 article contents 和 guest，guest.reference.doi 与 citation_doi 相同。en、foods、ijerph、math、membranes、rs、s、su、w 的 `mjx-lazy` 与 contents 数学节点分别为 8/8、0/3、251/294、26/28、29/54、165/176、5/7、50/50、0/0。仅 w 有展开按钮，页面 4 行与 10 条原生机构的前 4 条逐一相符。隐藏 6 条为 722、724、726、728、730、733 的 identifier、name，不能猜缺失编号。
- 9 份按 `MdpiClient.fetch_result`、模型往返、安全快照和断网 `extract_source_payload` 查得 8 份差异。7 篇正文及对象共少 438 个 MathInline，w15040758 的机构 9→4、通讯 1→0。未产生缺式标记。需以本篇公开字段保存延迟公式所必需的结构与折叠机构来源，拒绝未授权的页面状态，保留现有脚本过滤。新取的 3 份设计 DOM 仍各有 235、81、382 个延迟节点，其首次安全副本没有脚本，不把它们当作可还原原公式的证据。
- **Taylor & Francis**　6 份主栏均为 `article > .hlFld-Fulltext`，其中 5 份 tfviewerdata 按事件类型和 ID 关联 36 个图、14 张表。tableView 中的 downloadTable 是表格入口。2375110 的 5 个补件使用 `.supplemental-material-container > .supplement-box` 的 h3 与 a，2667034 另有 p.captionText。两篇都须和同名普通正文区分。列表布局和数据表亦应分开。已知候选包括 15481603.2024.2407389、21505594.2024.2435391，预留 17538947.2024.2407941、23311916.2024.2335363。

- **公式定位补证**　ijerph18094484 的同一 #sec1 第 3、4 个段块中，已排版的 mjx-math 和脚本中的六个 MathML 依次表示 R、带 eff 下标的 R、X(t)、R(t)、Reff(t)、S(t)。s23010001 的 #sec1 第一个段块有两处 CO₂。先前旧版和刷新稿可读行内公式分别有 220 和 214、7 和 5。应按原位同一表达式保留，不能由计数差补写。s23010001 的 2026-09-15 旧件中同一公式对应 MathJax_Preview、同号 Frame、同号 math/mml 脚本，去脚本后会重读预览。三份新设计页中有两份还见 22 和 5 个同类槽位。
- **表格定位补证**　Taylor & Francis 原件中的 14 张表有 12 个 CSV 入口，ut0001 无题，ut0001 与 t0003 只有 viewer 表示，1597882 的 t0004 有独有表注。2407389 的受管会话按既有流程两次导航均 403，正文就绪和指纹均未通过，240 秒窗口内返回 publisher_access_denied，无主文字节。停止对本站的补采，不将候选计入留出。

### Wiley / browser_html

- 13 个 DOI 共 42 个全文版本，13 个刷新稿和 29 个历史版本。后者中 17 份有浏览器来源，1 份有本地复用记录，11 份旧 original.html 只按 manifest 的 real_replay 证明来源。另 4 份 HTTP 输入不混作浏览器 DOM。补采 10.1002/ece3.3995、10.1002/advs.202301673、10.1002/ecs2.2233 各一次均在受管浏览器 240 秒窗口内返回 browser_connect_timeout，无新 DOM。**本家只有回归证据**。
- 通过 `WileyClient.fetch_result` 让本家控制详情、署名卡、书目、公式同位配对及附件发现。共享 Atypon 只提供通用署名遍历与补件文件名解析。删去共享层再次推断 Wiley 面板、公式与说明的分支。gcb.16011 的历史 Details 在同一 div.manuscript 放置无说明 CHORUS 徽章和同篇 /doi/am-pdf/ 链接。原件可复现多计 1 图，现保留正文 10 图、手稿链接一次。异稿链接及带原生替代说明的图仍保留。gcb.16561 第 4 至 6 图分别包含 9、5、5 处题注公式。gcb.16386 同时有 en 和 pt 摘要。gcb.16758 有七段带加粗图号的补件说明，gcb.16998 的数据可用性普通链接未列为附件。AGU 五处多题名书目保留原文，gcb.16011 四个年份后缀逐项保留。
- 逐件核对原树、组装往返、正文与索引字节、随文和独立附件以及安全副本断网重提取。刷新稿有 69 人、103 个单位、1010 项书目、83 图、4 表、9 补件、109 个公式。历史稿对应 151、222、2220、203、8、20、246。原生图或未知图片公式使 3 份刷新稿与 13 份历史稿仍降级。另以原预览 DOM、构造 PDF 获取失败核对 gcb.16758 两版和 gcb.16998 一版，均保留 abstract_only 和各自 63、63、70 条书目及各 1 个附件，第二版保留 4 条面板日期和 4 行资助。
- 加强原件 Golden 和正反例，无预期重刷。以 `PYTHONPATH=src .venv/bin/python -m pytest tests/unit/test_wiley*.py tests/golden/test_wiley*.py tests/unit/test_attachment_fidelity.py -q` 通过 103 项；共享 helper、附带补件、表格与出版社回放以 `-k 'wiley or gcb or cas_16395'` 通过 23 项。

### 动态页面公开字段的快照边界

- 15 个主 DOM 的证据中，8 个 MDPI 需要公开公式或折叠单位字段，5 个 Taylor & Francis 需要 viewer 图表片段。foods10081757 和 2547671 没有上述派生资源。保留来源与角色由本家决定，主件继续剔除原始脚本，公开片段先按 HTML 再按 JSON 执行现有安全处理。离线在本家按主件标识、位置或事件类型匹配。
- 对这 13 个原件的**构造反例**，在 capture 生成与 bind_snapshot 绑定两步之间单独移除该文件或用空 JSON 对象替换，原有来源核验均未报错，因原始 inputs.resources 不包含此主件派生的文件。已绑定后的改动另有 bundle.digest、manifest 成员摘要与读回检查，不受此前构造位置影响。应在本次构建期比对已选的安全字段，避免重复解读脚本或向外保存页面状态，保持旧快照和持久模型格式。

- 运行期只保留本次已过滤的字节引用。移除与改写的最小测试先复现原问题，修正后 13 个原件未动时均可回放，逐一删除均报 requested_snapshot_unavailable，改成空对象均报 snapshot_redaction_mismatch，状态均为 partial。两个本无派生字段的原件维持原状。原件、文章 IR 与盘上 schema 不变。

### RSC / browser_html

- 存量 4 个 DOI 各 2 版。受管入口按 12 个新 DOI 定向尝试 15 次，10 个 DOI 取得完整稿，4 份 DOM 缺尾，另 1 次采集脚本误读就绪标识未留件。完整稿共 14 个 DOI、18 版。新增设计 D1RA03446D、D3DD00117B、D3SC06904D、D6SC06524D。D6SC06662C、D2GC02161G、D2DD00146B、C4GC01628A 和 C7GC02892J 因新结构、遗漏或测试端取证不全转回归。
- `RscClient.fetch_result` → 本家 `_rsc_html._extract` 识别 ArticleFulltext 面板、附注、署名、声明边界、图表及原生公式；复用 Silverchair 控件、别名与弹窗核对。C4SC02365J 两版明文许可均为 BY 3.0，D1RA03446D 为 BY-NC 3.0，邻接的隐藏通用徽章不能替代明文。D3DD00117B 两处脚注同属 Footnotes，标题中各有两个目标相同的图也保留不同原位，Fig. 6 的 t59 属图注。C7GC02892J 表中 46 个数据格图与 3 个表头图分别核对，保留标题、跨度、错列与错图反例。D6SC06662C 文尾 5 组作者头像与简介逐组绑定。
- D6SC06662C 第一次 6/21 个目录目标和 0/228 条书目，按原入口一次复核得到 21/21 和 228/228。D2DD00133K 两次得到 33/66 和 29/66，D2DD00025C 有目录 9/16、引文 0/25。四份残稿都保留已得内容，服务 limited、has_fulltext 为假，3 份 DD 残稿仍分别有标题注目标缺失。判定使用连续缺失的目录或书目段及相应尾部证据。文章长度、孤立断链或仅缺目录不能触发。
- **独立留出 D2SC01878K**。3 位作者、3 条机构、1 项贡献、1 项资助、15 节、26 段、1 注、6 组图、5 个公式位图、66 条书目、1 附件、44 处交付定位与 65323 字节正文核对通过，仍保留原生图公式降级。未把无题开篇、头像、表头图或特殊数学结构计作已独立验证。
- 18 版共 493 节、224 组主图与弹窗、31 张表和 2025 个物理单元、1624 条书目、26 个附件控件、1842 处定位。原件、组装往返、离线重提取、交付与深验相符。服务 7 份 complete，11 份因公式位图缺文件而 degraded。新增 CC BY 4.0 的 D3DD00117B Golden 用已有公式工具核对 48 个 `\mathcal{l}` 和 95 个位图回退。另行禁用工具的构造环境保留原 48 个 𝓁，但深验有 141 项差异，未计通过。
- `PYTHONPATH=src .venv/bin/python -m pytest tests/unit/test_rsc_provider.py tests/golden/test_rsc_provider.py -q` 通过 56 项。原件、卡片、对象和随文附件 Golden 以 `-k '10.1039 or rsc'` 通过 10 项，快照、注册表、区域、署名及镜像交付专项 198 项和 63 个子项通过。

### 相关接口的来源边界

- IEEE RITA 的 006 原始响应中 multimedia 是列表，首项含 author、description、doi、fileName、filePath、fileSize、mediaType 和 title。Innovation 两份已使用的官方 JSON 中只有 htmlContent，不能按 IEEE 的文件路径规则发现附件。对不同入口注入同一最小 JSON 的**构造边界测试**在迁移前把 Innovation 的两条也登记成 ieee.multimedia。明确按本家声明分发，保留原始 JSON 指针、未给地址的条目与旧目标顺序。已知 F01 仍须核实响应和控件是否各自入账。

### 新版 MDPI 状态入口与 arXiv 的原件身份

- 新受管 DOM math10173154 有 217 个未解决的延迟槽和折叠面板。采集时既有定位没有匹配到公开字段，正常与离线均报公式缺失和署名关联不足，转入回归。s22052015 的公开结构记录表明唯一 canonical、同一 JSON 脚本位置、guest.reference.doi 仍相符，首元素现在直接是字典；旧件第一项经索引指向字典。两者的 data 仍经 list 和相应页面键关联 contents。新件有 24 个章节，无公式或折叠。只增加已确认的字典入口，不保存任意页面状态。另以 math9111296 核对公式定位，预留 math9182231。
- arXiv 存量 13 个 DOI 的 11 月和 9 月／10 月两版共 26 份均可核为正式 HTML 响应，LaTeXML 0.7.6。另有 5 份 0.8.8 本地复用，3 个旧 original.html 的同级 provenance 待核实。历史 HTTP 不充作新受管就绪 DOM。2605.06659v1 的刷新与 9 月原件第二位作者的 .ltx_contact.ltx_role_email 原样含 Email 和不换行空白、空锚点。工作区开工前 extracted.md 第 30 行已有尾空白，不据 diff 警告单改基线。候选 2107.07511、2505.09100、2412.19437、2403.07816，留出 2507.08771、2504.06792。

### arXiv 的布局与载体归属

- 0811.2625v2 的 S4.EGx1 是多列 ltx_td 和 ltx_eqn_cell，2006.11239v2 的 A1.EGx15 在附录，2605.06556v1 的 S5.Ex65 位于列表项。均用 LaTeXML 的表状排版表达数学。2605.06598v1 的 S4.T1.5 则为没有 th 的数学数据网格，按数据表保留。分组、同号换行、对齐空位、式号由本家识别，已确认的数学仍交给共享富文本读取。
- 1406.2661v1 的 S3.F1.1 有 4 个 object[data] 子图及标签。2006.11239v2 的 S4.F5、A4.F10 共 5 个内嵌 SVG。2605.06663v1 附录等处有 21 个 figure 外的内嵌 SVG。按来源区分这些对象和已确认为标签、链接前缀的图标，2606.00587v2 正文 S2.F1.g1 同样为方形仍须保留。工作副本上由本家声明原位置、顺序、载体、已有地址及嵌入图，共享层不从站点标记决定归属。无 src 的图仍只有原有构造契约。
- MDPI 第二类页面入口已由 math9111296 的 131 个槽逐项确认，未参加设计的 math9182231 有 21 个同位 MathML，正式入口、独立核对、交付和断网回放均相符。最后一项按原有引文 9 人的 en17092139 检查折叠机构。

### 排版表从来源入口到语义片段

- 按 584 份历史 HTML 的原树核对，共享层原有五个排版条件分别只出现于 arXiv 549 张数学排版表、MDPI 8 个声明区域、Taylor & Francis 5 个列表、AMS 1 个框内定义表、Wiley 1 个术语表。BAMS-D-24-0270.1 有 3 行、每行 2 格、3 个 def-item，`_normalize_ams_dom` 已将其转为框内定义。cas.16395 有 21 对 th/li 与 td/li，同篇 3 版按正常入口和离线回放，只有 24 个 figure 命中共享对象读取，术语表无重入。MDPI 34 个版本 31 个标准两格声明在本家移除，保留其他脚注与正文表。Taylor & Francis 2667034 的 3 表、2137254 的 2 表共 13 个列表项，同两篇 8 版均未将这些表送入共享表格提取，14 个真正的数据网格单独核对。
- **构造反例**在另一本家来源内，给带题名、列头和观测值的 2×2 真实网格结构分别添加前述排版类，原共享条件会把它们改判为普通段。通用对象层应只读已归一的结构和本家显式排版标记。arXiv 新设计稿 2107.07511v6 的 S1.E2 在列表中，A1.EGx1 为多式，2403.07816v1 的 S4.T6.2.1 含多层包装，2412.19437v2 的 S4.T3.2 是多行数据；2505.09100v4 的 S5.EGx1 无编号。未见表中直接嵌另一表。
- arXiv 2606.00587v2 和 2505.09100v4 的摘要页 `.full-text > .abs-license > a` 分别是 CC BY 4.0 和 CC BY-NC-ND 4.0，0811.2625v2、0905.2326v2 与另外三篇设计稿同区为 nonexclusive-distrib/1.0。仅摘要的此文章级区域提供许可，站点页脚不能算该文许可。2605.06659v1 的两处邮件链接最终模型与各自原 href 一致，第二处为空 mailto，渲染保留了标签后的空白，无外显地址遗漏。

- 跨站构造测试先按题注和表体分别指向同一对象校正断言，在 arXiv 判断归家、其他四项仍在时为 1 过 4 失败。完全移除共享类名条件后核对两片段次序、题注、表头和四格原值。以 `PYTHONPATH=src PYTEST_XDIST_AUTO_NUM_WORKERS=7 .venv/bin/python -m pytest tests/unit/test_{source_object_ownership,extraction_problem_contracts,source_fidelity,provider_catalog,provider_html_rules_shape}.py tests/integration/test_{arxiv_layout_delivery,tandf_lst_replay}.py tests/golden/test_{arxiv*,ams*,mdpi*,wiley*,tandf*,table_evidence,publisher_source_fidelity}.py -q` 通过 551 项和 180 个子项。公式与对象交接的前一专项 90 项通过。生产 mypy 423 文件通过。
- 注册表的 `json_attachments` 接 IEEE 多媒体原控件与未给地址的条目。不同来源同字段的最小反例修前产生两个错误对象，修后不再跨站登记；附件、catalog、IEEE 单元与 Golden 专项 147 项和 113 个子项通过。现有 F01 两个集成故障另查。
- 快照的共享、附件、受管浏览器与 Taylor & Francis 专项为 483 项和 68 个子项通过。增加投影字节比对、MDPI 和反例后以 `PYTHONPATH=src PYTEST_XDIST_AUTO_NUM_WORKERS=6 .venv/bin/python -m pytest tests/unit/test_{source_snapshot,tandf*,attachment_fidelity,html_shared_helpers,provider_catalog,browser_workflow*}.py tests/golden/test_{tandf*,source_snapshots,attached_supplementary}.py tests/integration/test_supplement_click.py tests/unit/test_mdpi*.py tests/golden/test_mdpi*.py -q` 通过 553 项和 120 个子项。
- 07:14 UTC 进度另存于仓外 `progress.QHkSNXbD`，8 项校验通过。此时 11 家 20 份新增 Golden 共 28 条来源记录已复核 fixture 登记、来源 ID、文件长度、摘要、采集对应与安全过滤。其中 Springer 含另登记的 MOESM1 原件，Annual Reviews 的额外 iframe 参数清理以初始、页面安全副本、fixture 三阶段摘要对应。

### arXiv 的混排公式、图组和来源别名

- 定向取得的 2107.07511v6 在 A1.EGx1 的两行均为居中空边、右对齐格、左对齐格、居中空边和式号。右格单一 .ltx_markedasmath 的前导文字依次为 “Rejecting the null hypothesis ” 和 “Accepting the null hypothesis ”，后接数学节点。左格是另一独立表达式。原稿 (61) 和 (62) 跟随本行。原有阅读稿的文字、公式与号分散为普通段，未保持同格或式号。由本家按单格的原结构读取文字，保留 Text 原值和同格 MathInline 各自来源，显示时转义前缀后按原格排版，旧式无前缀的行不变。
- 该文 S2.SS2.fig1 下只有公式排版表 S2.E8 和图 S2.SS2.g1。原有共用图识别将任意 table 子节点视为数据表，打散了图。已明确排版的公式不触发此分支，真实网格另算。另有 8 处图号与 listing 同属 figure，下载控件中的纯文本和可见行仅空格缩进、单双引号的排版有别。按实文一一核对相同程序，保留图号、题注和程序原始文本，不执行或另行请求。带表的普通面板、结构不同的可见 listing 与显式图组需分别保留。
- 0811.2625v2、0905.2326v2、2606.00587v2 摘要页分别可见 2、103、1 个直接文件控件，均另有同篇详情入口。只有正文时出现同数 source_entry_missing 或 object_missing。需核实摘要页与详情页是否对应同一已固定版本和全路径，区分已见控件和未请求的下载。
- MDPI en17092139 的 4 条展开单位和 1 条折叠通讯备注核对通过，图 10、11 的第二个按钮对应各自图廊和弹窗的第 2 张。四处阅读稿字节起点 45154、45272、49406、49524，原生顺序相符。父 figure 与子 figure_panel 按 parent_role 关联。独立比较只看子图自身锚，漏认两组父边对应的 8 个来源标记，转回归。修正测试时核对错父、错序及错 URL，另独立按公开 JSON 字段检查脱敏后无脚本的快照。

### Taylor & Francis / browser_html

- 6 篇主记录与 9 份另有 provenance 的历史浏览器版本均回放。另 5 个顶层 original.html 只能证实为衍生件或来源不全，不另计论文。2407389 在正式受管会话遭拒后停止补采，**只有回归证据**。15 份原树均无明确 CC 链接，13 份只有空许可容器，不推断许可。
- `TandfClient.fetch_result` 在本家按入口、原 ID 和对象类型解析 viewer，登记 CSV 控件，快照仅保存安全图表片段及已取响应。去掉公式图源的重复准备、附件二次 URL 扫描和无调用方的选区处理。补件与随文复用本家单一控件和 Atypon 文件名解析。2375110 的 5 份、2667034 的 1 份逐一核对。原生说明空缺时，独立索引沿用空串，对象字段沿用 None。
- 1597882 的 t0004 真实入口为同 ID 的弹窗链接，含 3 段独有表注。将其改为错 ID、移除链接、换成正文引用按钮的**同篇构造反例**均曾使未绑定的网格覆盖预览。表格、引用、对象三处统一使用 `_table_viewer_link` 后，错配均保留原来的预览，正确入口保留原注、子件和两个目标 ID。原件有 12 个 CSV 控件，未取得原始 CSV 响应。从同篇浏览器预览构造 5 篇的 CSV 与 1 篇无表对照，仅验证这一分支。
- 主记录中 153 节、322 条书目、36 图、14 表（95 行、411 个物理格）、5 张布局表的 13 条列表项、6 个附件和 330 组公式均核对原位置、模型、JSON、脱敏快照断网重提取及交付字节。历史 2375110 无原生 MathML 时仍保留 232 个原始图地址、一次 formula_degraded，未当作已下载。2547671 无 viewer，五语摘要、四个译题与 87 条 Notes 均保留。
- 加强本家 Golden，无基线改写。以 `PYTHONPATH=src PYTEST_XDIST_AUTO_NUM_WORKERS=4 .venv/bin/python -m pytest tests/unit/test_tandf*.py tests/integration/test_tandf*.py tests/golden/test_tandf*.py -q` 通过 107 项。相邻控件、原件、落盘和快照以 `-k 'tandf or 10.1080 or footnote_controls or public_article_fields'` 通过 41 项。

### IEEE 的两路输入

- 8 篇 REST 原件、TBME 1 份受管正文 DOM 同为 #BodyWrapper 内 #article。另一份 TBME 有浏览器宿主而无全文。TBME 尾部有直属 h3 和 p，RITA 与 TE 含附录，RITA 还需按分页合并参考文献并核实多媒体。未见许可锚点。设计候选 10.1109/ACCESS.2023.3314513 和 10.1109/ACCESS.2021.3078550 分走 REST 和受管 DOM，10.1109/JSTARS.2023.3285229 与 10.1109/ACCESS.2019.2898214 分别预留。

- RITA 的真实 003 为 ref1–ref30，004 为 ref30–ref41，交集仅第 30 条且字段完全相同，合计 41 条。图标 icon.support.gif 在上述 REST 共 50 处、TBME DOM 2 处，均为公式中 span 内的图片。直接链接只按已有契约核查。多媒体响应和逐项源路径现在与登记结果一并核对，缺失仍保留 discovery_incomplete 等诊断，F01／F10 专项 22 项通过。ACCESS.2023.3314513 的 DOI 解析成功，落地返回 202，受管入口为 aws_waf_challenge，无主文。停止同站补采，两个预留候选未访问。
- **盘点补记**　再核 acquisition 的 .bin 时查到 10.1109/ACCESS.2024.3352924 的 2026-09-16 受管 DOM，摘要 e3dadaf0bbfb4e00b62d6f6073e522cb9d2989142dc6a30462d659314a369cc4。该篇已有 REST，同一论文归回归。浏览器由最初 1 篇增为 2 篇，本家 8 个 DOI 不变。6 个节、11 个子节、23 个图表 ID、4 处已排版数学均可核，新增 21 个无内容 p。文章头自身的 .ccby-indicator 另明确为 CC BY 4.0，区别于站点页脚或无许可控件的输入。

### 跨家复核与 Cambridge 附件

- 60 个直接使用正文、公式或原件审计的模块并行首跑，1815 项和 6094 个子项通过、2 项失败。MDPI 新构造片段在隔离环境保留 ÷，正式工具输出 `\div`，二者同为原表的除号。核对操作数及运算符，增加缺符号、乘号、数字变化反例。引言第 6 段、5 个 dd、第 7 段在原模型有序，旧检查将平铺的第 19 项与顶层第 7 项混比。现统一按同节遍历位置核，保留整列移位和条目倒序的反例。
- 清理共享附件时漏迁 Cambridge 的同项标题和说明，致 s030500092400045x 返回缺省 Supplementary Material。以原始 .materials-table__item 为界，h3 标题和 div 说明均是 Montanari et al. supplementary material，真实下载 a 自身没有文本。JFM.2024.1175 没有此面板控件。应将开工前的条目规则连同静态主机、文章标识与文件路径约束一起迁回本家，原 Golden 保持原断言。

#### arXiv 的行内样式与单元格结构核对

- 对 31 份已登记原件及 4 份本轮设计原件定位图例和结构。2403.07816v1 的 S4.T6 主表为 4 行 2 列，右格内的 `span.ltx_tabular > span.ltx_tr > span.ltx_td` 分别有 7、14、2、2 个单列子行。段内分隔应保留 21 次换行，不能扩成主表的新列。表题明示六色和下划线分别表达专家路由和同领域归属。表题内七层颜色包含黑色重置，表内 184 处颜色中有 148 处带有色上级，69 个下划线内又有 44 次覆色。14 处纯空格、24 个尾空格、9 个首空格及其中 3 个两端空格需留在原样式范围内。节点 S4.T6.2.1.2.2.2.1.1.1.1 的 Janet 中 et 在蓝色下划线内覆洋红色。
- 2412.19437 的 S4.SS4.SSS1.p1 明示单线和双线分别指中文及多语言任务。本节 9 处单线、2 处双线各含一个图例，不能降为纯文字。上述归属仅以本家确认的范围为准，页面其他装饰不作为依据。2403.07816v1 未取得再分发许可，原件仅本机核对。将沿用行内 styled 结点，限定颜色只承载该段明确的六位色值，老结点及其序列化无新增默认值，核对段落、表题、表格、缓存读回和交付。

- 该表 S4.T6.2.1.3.2 的 14 行代码中，第 3–9 和 11–13 行首部有连续 U+2002、U+200A、U+2003，合并为空格会抹掉层级。仅在本家声明的单元格首段保留原缩进。

### MDPI / browser_html

- 9 个存量 DOI 有 26 个可定位 HTML，同一采集链另有 s23010001 的 HTTP 实体 `9d07fcc5`，从 214 个 .html-p 到 121 条书目、9 图、8 表和 7 处原生数学可核，未另计路线或论文。原输入、断网入口及原件核对均通过，补充材料出现在交付区间 [149019,149121)。另有 8 个 Crossref 响应、5 张 PNG、2 份拒绝和一个没有文章的初始页。
- 受管浏览器顺序取得 8 篇新 DOM，5 篇设计、2 篇因在核对时发现问题转回归、1 篇独立留出，另有 3 个公开结构投影。34 个 HTML 分为 18 个 #article-contents.prose-article 和 16 个 .html-article-content。版权栏均明示 CC BY 4.0，DC.Rights 为 3.0，保留原冲突。每篇按本篇 DOI、来源容器、图号、链接与图组次序判定重复控件。旧版弹窗和正文引文指同一个 Table S1。
- 正式 `MdpiClient.fetch_result` 入口按脚本入口、文章键、控件位置和相邻表达式核归属，去脚本后仅保存该篇明确所需的字段。9 个现版原件的 534 个空控件和两篇的 8 个可见字形槽分别核对。此前离线阅读稿有 7 篇合计少 438 个 MathInline，另一篇的 9 个机构和 1 条通讯说明退至 4 个机构。现在 9 份主件逐篇比对在线、离线结果。ijerph18094484 第一节 div[3] 和 div[4] 的花体 R、带 eff 的 R、X(t)、R(t)、带 eff 的 R(t)、S(t) 按原位保留，s23010001 第一节 div[1] 两处 CO 的 2 均为下标。逐式核实后只修改相应 3 行和 2 行 token 估值，分别 10650→10668、30097→30099。旧原件和构造反例分开核对。
- **独立**　math9182231 的 21 个延迟式和 6 个表内式按原树、公开字段、模型、读回和断网稿逐项对应，12 个为陈列式。18 节、38 条书目、4 张表、4 个表体及 20 个对象出现区间吻合，阅读稿 63016 字节，三次摘要相同。math10173154 及 en17092139 属回归，未用作独立证明。多图和附件暂缺同类独立论文。
- **未恢复**　最初留存的 math10071048、membranes14040086、ijerph17249592、math10173154 已去除原始状态，分别有 235、81、382、217 个空槽不可核。最后一篇仅能核 4 个可见单位，另有折叠入口。第三篇图 5 的 7 个链接与原位一致，空槽交错仍有 13 个关联不一致诊断。未重采旧件或据后来的页面填补历史内容。
- 本家并行 unit 及本地 integration 专项 27 项和 7 个子项通过。Golden 初组 195 项和 1513 个子项，补充除号与字体覆盖后同组扩展至 225 项和 3269 个子项通过。跳过 1 条要求外置 LitRoot 的 arXiv 旧档，MDPI 无跳过。Ruff 和 11 个生产模块 mypy 通过。专项入口及逐份证据见本机 `failures/provider-20261231/mdpi/report.md`。

### 真实原件补充与共享行内结构

- 再按 acquisition/provenance.json 逐实体检查已登记的 956 个 .bin。按内含类型与 SHA 去掉已有明文版本后有 558 个候选，需逐个区分正文、局部响应、子件与接口。AMS 的 JPO-D-24-0098.1 在旧档中只有二进制采集实体，2 个 DOM 和 3 个普通响应均有同一 DOI 主记录、18 个 .section、附录和书目，另有一份无论文树。以 1 个历史 DOI 计。既有算法段落用 app 内 p 的 U+2003 表层级，内联附件与控件有同路径不同参数，公式图有多个有序来源，应由 AMS 明示这三类关系。
- Cambridge 同项标题和说明已由本家注册，专测 58 项通过。Cambridge、IEEE、arXiv 24 份来源上的附件判定与已存对照相同。
- 在 arXiv 2403.07816v1 对照原树、JSON 读回及交付，题注 7 处颜色、表内 184 处颜色、69 处下划线、148 处嵌套、14 处纯空格、10 行缩进、21 处格内换行和两处 $2 均对应。2412.19437 的 11 处无色标记亦逐一吻合，两篇断网结果相同。只在本家已声明的 span 增加行内颜色或下划线，有色时才写 color 字段，限定六位十六进制。旧 styled 无颜色、无额外键，普通字面与公式不变。共享独立构造测试修前缺失整组样式，修后检查错色、去下划线、错单双线、移空白、恶意属性以及序列化往返，连同表格、对象等五模块 217 项通过。


### AMS 原件确认和迁回范围

- AIES-D-23-0093、JCLI-D-23-0738、JHM-D-23-0228、WAF-D-24-0019 在对应文章路径下分别有 11、10、3、11 个不带参数的行内引文，每篇另有一条带参数的下载控件。WAF 的 3 条附录内引文同属这份材料。以来源控件和同一文章规范路径配对，保留独立出处和稳定 URL。同目录图表或另一篇链接不得合入。这批未见 Atypon /doi/suppl/.../suppl_file/ 形式，仅保留原有调用。
- JPO-D-23-0234 的 app-group > app#app1 > #s8 下有 12 处段首 U+2003，另一篇 JPO-D-24-0098 的附录无此结构。新采 2009jcli2909.1 的 17 个图像陈列式有全尺寸和预览，另有 1 个单图行内式。由 AMS 确认位置，向共享段落和图像组装传递缩进、有序候选及大小图分工。BAMS-D-24-0223 的三处许可声明亦核对。
- 264 处历史 math/mml 均有 inline-formula 或 div.formula 的原生标识和同 ID 的 MathJax 帧。257 处帧还带 XML 标识，另 7 处可见原生预览。两份最初去脚本的设计件 AIES-D-23-0105、JPO-D-23-0214 分别有 8 和 47 处仅渲染帧的疑点。先验证脚本和帧的真实配对，仅为可证实且缺原生 MathML 的记录保存安全公开字段，原通用过滤不放宽。


### IEEE / rest_html 与 browser_html

- 8 篇 REST、2 篇就绪浏览器主件。两份 DOM 与 REST 分别同篇，合计 8 个历史 DOI。44 个额外实体逐一核验，25 个 JSON 含 13 个书目响应、1 个多媒体、7 个 Crossref 和 4 个其他响应。18 个 HTML 仅 ACCESS 新增 DOM。PGEC 与 MPER 的 REST 返回 200，但 #BodyWrapper > #article 无子项，就绪宿主中亦无主文。一次按原文引文定向补采在官方落地页遭验证后停止，未取得独立样本。更早的完整正文、其他就绪模板及第二份含多媒体响应的论文仍欠缺。
- 复用 `IeeeClient.fetch_raw_fulltext` 的原分流，两路在 `build_ieee_html_payload` 分别读取 REST 或已就绪 DOM。模板常量回本家的 `_ieee_html_rules.py`。以 .disp-formula > span.formula > img.qtooltip.moreInfo 的精确帮助控件定位（REST 50 处、DOM 2 处），保留 .figure-full .img-wrap > a > img 中的论文图。ACCESS 的 .document-main-subheader > .ccby-indicator 经本家声明后，常规和脱敏读回均带 CC BY 4.0，正文同名控件的说明链接保留在原位。
- RITA 的 `/sections/multimedia` 为请求依据，书目 003 和 004 分别 30、12 条，只有交界处 order=30 为同一记录，合为 1–41。原始 006（SHA-256 `66b1338e5f761cd7ae3f02da043e61cf0423e0932eacf9535a555af9ddb7f8c7`）的作者和说明不同于已有简化件。新增回归按原始字节核对 mm1 的标识、说明、文件名、来源路径、链接和登记，沿用旧样本，无基线重写。本家统一索引请求判据与路径，逐个核对响应、原路径和已注册控件，缺失由共享验收报告。构造的 multimedia:true 只能触发索引，修前误当可遍历列表，修后已有 4 项 F01 正反例均保持原断言。随文 5 次请求、独立附件 4 次、离线 0 次。
- 真实回放用 stub 提供原响应。未留分页参数的按现有客户端约定合成请求查询，ACCESS 的页面和接口来自不同记录，TBME 用 9 月 16 日 DOM 与 9 月 15 日书目。证据限于这些原件在现入口的组合行为。两轮 10 组输入各 128 个图表和 385 条书目，核对原锚、标签、source_alt、节归属、许可、链接字节与顺序，常规与断网阅读稿逐篇相同。仅历史回归证据。
- 本机 `PYTHONPATH=src:. .venv/bin/python -u failures/provider-20261231/ieee/probe.py` 核验通过，`bash failures/provider-20261231/ieee/targeted.sh` 并行 154 项和 107 个子项通过。跨家第二轮 1822 项和 6094 个子项通过，1 项为布尔反例在旧加载代码中失败。后续联合 IEEE、AMS 等专项 284 项和 15 个子项通过，含该用例。AMS 11 篇 39 个材料控件与先前备份各自相同。

### 历史范围再核对

- 逐项复读全部未列入初表的 Golden 路径，不能因有 body 或 HTTP 成功即列为全文。4 份早期 Copernicus XML 的 body 均空，Elsevier 2 份 originalText 只有 doc/meta，另 4 份权限响应和 1 个服务错误。ACS 7 个 XML 是 SVG。唯一未记于 acquisition/provenance.json 的二进制文件 f83d73e3 为 Nature 同篇 Crossref 元数据。较早期的 Science 有 denial-block，ACS 明示首页预览，AIP、Oxford、Royal 出现摘要和访问控件，Taylor & Francis 有不可用或仅 PDF 入口，未补作全文。
- AMS 另有 JCLI-D-25-0547.1，勘误稿的已登记就绪 DOM `9ebe3f6013774df4` 与同源早期落地页 `cd4f406c92c9d92e` 都有完整 #articleBody。直属 7 个 p 中 5 个非空，另有一个两项有序列表、图 8、ack 和 5 条书目。后者无独立 provenance，只作结构对照。JPO-D-24-0098.1 的两份 page-sanitized.html 另作派生件。初盘 11 篇据此增列两篇历史 DOI，均不充留出。


### Cambridge 三篇历史与两种公式入口

- 两个存量和 JFM.2025.248 的 #article-tab 下 dl.article-details 内各有唯一 .creative-commons__description a，均为 CC BY 4.0，两 HTTP、一 HTTPS。citation_keywords 的分号复数项依次可核 3、5、3 个关键词。单数 citation_keyword 仍是原词条。同主题多组词或单列关键词不能按任意集合拆除。S000711452000063X 有 19 个关键词、6 段节前引言及说明分别为 1、2、3 的三个同题独立附件，无相同许可声明。本家按词条字段、控件与文章面板归属声明，移除浏览器共享组装里的 Cambridge 合并特判。
- 新设计 JFM.2025.248 就绪件在 .alternatives 中有多一层 .mathjax-tex-wrapper 的 .tex-math。正文及图注 649 个，书目 1 个，图库另有 76 个副本。现有同次响应回填路径只读直属 TeX，应按原位读取已存在的表达式，对应位图和来源，避免图库重复。旧 JFM.2024.1175 页面在动态渲染后已无 TeX 的情况下仍须按旧证据核实回填。


### 同篇早期响应复读

- 汇总后存量 600 个 DOI 和 617 个路线与 DOI 的组合。最初 617 份主件和 4 个后补就绪 DOM 保持不同表，原基线和其中 584 个 HTML 的对照不覆盖。后补四件中 IEEE 与 REST 同 DOI，AMS 两篇有三份新确认 DOM。另核到的前置 HTTP 或同篇历史变体不充新论文。
- 第一批额外实体共 36 个，经离线真实入口、JSON 往返、阅读稿和索引核对。PNAS 2406303121（716ee01a091c）一处、2509692123（bdaa9c8c91fe）两处在检查列表文字时不一致。两篇的原始 #supplementary-materials > .core-supplementary-material > .core-link > ul > li > a[download] 仅显示 Download，download 与原 href 末段依次为 pnas.2406303121.sapp.pdf、pnas.2509692123.sapp.pdf、pnas.2509692123.sd01.xlsx，模型按已有文件名显示契约交付。三条目标均一致。应独立按原控件核实下载标签，不得把研究标签、错文件名、跨卡目标或别处同名链接判成这个入口。
- Springer 两份同篇文章 8015fd3c6867、fcc67d2f6548 都有明确的 /articles/s43247-024-01295-w/tables/1。单独提供主件时，表页缺失在生产和深验中均有诊断。既有独立 table1.html 的文章入口、题名和原表可以证实同一张表，另作组合回放。Wiley 两份 2004GB002273 前置响应保留降级，按原式与预览再核。其他 30 个实体均无文件、索引、深验或轻量验收的异常。


- 另对 PNAS 已有版本逐项核对，31 个旧式列表入口的所属节、控制项的唯一文字以及下载名称与 URL 末段均相符。
- arXiv 原定两篇留出均转回归。2507.08771v2 的同版摘要明列 8 人，HTML 前 5 位有 .ltx_personname，后 3 位在末尾 .ltx_role_affiliation，按原始顺序和同版完整姓名可逐项确认。现有模型仅 5 人，误将后三位及脚注归为单位。#footnotex1/2 为同等贡献，#footnotex3/4 为通讯署名。2504.06792v3 的 #id1 明示贡献、#id4 为通讯作者，单独的 #footnotex1 只有编号。Sx1 致谢中另有资助声明，核对原句所属节与保留位置。明确同版、整行与原锚对应时才补记，名次和缺字段反例分别验证。两个新候选为已有引文 2503.07639 和 2603.05806。


- 上述 PNAS 三个位置改由独立检查同时核 URL、下载名和旧式唯一控件。两份响应核读无误，文件名改字、改目标、替换栏位与有独立标签的最小反例保留。另检查 arXiv 约定的同格换行、层叠颜色在 HTML 与管线表格中一致，错色、危险样式、移空格和拆格均报错。PNAS、表格与行内交付四模块 174 项通过。此前第三次跨家 60 模块 1823 项及 6094 个子项通过，19 条警告，未计为最终全套。
- 两份 Springer 主件均依链接和题注配上同篇 table1.html（6157ee9092f1）。组合后 7 行、57 个格、每个格的数值、跨度、上下标和链接以及独立表注均对应，阅读稿各 75572 字节，摘要相同。此独立表页与早期 HTTP 并非同一次获取，组合回放不改变缺件旧档。Wiley 0455068abe99 和 9ae2d9b60c1b 的公式各一幅原生图，正文区间和源 URL 相符，均 1 个 fallback、0 个 missing，保留 formula_degraded。
- AMS 补验 AIES-D-23-0093 的 49 个 MathML（30 个陈列、19 个行内）此前仅用去脚本快照为 0，现保留 49 个同位投影，正文、对象及离线模型一致。JPO-D-23-0234 的 121 个正文或附录式和 5 个图注式亦逐个对应。JTECH-D-24-0028 有原生预览，8 个无需投影。勘误稿 n102 中的空 alt 图标与 CC BY 4.0 证据对应，保留声明、fig8 和列表。两份初采的 8 与 47 仅为渲染帧数量，不能反证当次脚本内容。
- Cambridge 综述 qrd.2022.16 的原始 13 对相邻作者及 ORCID 和展开前 10 张卡有差异，后三人按原相邻字段核对。三张图注中的引文作者提示在 .xref.bibr > .show-for-sr，年份另在同级，必须核对保留实际年份和目标。JFM.2025.248 附录 B 的 li.list-item > div.disp-formula 内四处使用 .disp-formula-label，式号 B8 至 B11 与其余 123 个 .label 分开核对。#s9 后置 .data-availability 的研究声明有明确归属。2020 营养学稿 #s4 的材料节有同篇 DOI 与对应附件面板，综述的开放同行评议自链无该面板，不属补充材料。


### IOP 附件及旧索引

- 首先核 4 篇已列入的旧稿。aa9f73、ab7d02 的正文 div 有 id=supplDataLink 的 a，路径为本篇 /article/<doi>/data，ae1dfc 与 ac3460 未见此控件。旧 network-repair/supplementary-index.html 含 #supplementarydata > p 下的 a#supp1，链接落到该篇 ERL_15_5_054014_suppdata.pdf 的临时地址。早期 data 或 challenge 文件没有同样的原生文件面板。未获索引不能判定附件为零。
- 已有构造反例用同一 SM0001 的两次签名和另一个 SM0002 校验缓存与重提取，不视为第二篇原件。迁移前核实相同 ID 换签、同址不同 ID、同 ID 但公开查询值不同，保留每个控件的独立原始位置。原始请求仅内存保留，不向验收或公开记录泄露签名。


### 新留出复核与第二批回归

- arXiv 于 08:08 UTC 取得 2503.07639v1 和 2603.05806v1 的同版两对摘要及 DOM，开封后各发现一类新结构，均改作回归。2503 的 head > meta[name=keywords] 与 article > div.ltx_keywords 的标题后分别指出 Machine Learning、ICML，两个关键词均应进入作者关键词字段。#S5.F5、#S5.F9 为两图共题和三图共题，五个子图须在原位置。2603 的 #id1.ltx_thanks_contribution 首句明确共同贡献，br 后另有代码说明链接，两者各保留其归属。两件标题分别为单、双连字符，按同版摘要标题和实际 DOM 分开核验。后续预留来自 2605.06663v1 引文的 2512.13961、2505.09388。
- AMS 的 JAMC-D-23-0225 图 10 每处 fig10-thumb 含两个 image-wrapper 和只对应 b 的 gallery-link，另有两套按 a、b 排列的完整滑块。a 独有 TIFF。真实回放以各自的图像入口、共同图注及对应原图为准。单独移除 a 延迟加载属性时，旧分支把 b 的唯一入口挂给 a。这一触发条件来自最小变体。
- Cambridge 的两篇新增可公开回放已登记 3 份真实输入和两份脱敏回执。首次专属测试有 7 项未声明读取 provenance.json，补充 snapshot 辅助证据后 7 项通过，来源主证据仍为真实 DOM / HTTP 原件。来源与验收等八模块并行 343 项及 2529 个子项通过。08:09 工作树与核读材料检查点 progress.vdCdpvXM 的 8 项摘要均相符。


### 表格中的强调边界

- 2503.07639v1 的 #A4.T5 有 21 个例句，第三列 22 个 `.ltx_text.ltx_font_bold` 指定激活词，#A4.T5.2.7 同一格两个。题注按激活词与上下文解释表格，红色和粗体的标记范围完全重合。#A4.T5.2.21.3.1.1.1 将时刻 12:30 中单独的冒号标为粗体。源树与模型均为 22 处，原交付的 `12**:**30` 在 MarkdownIt 启用表格后解析成字面星号，实际只有 21 处。其他受空格或标点分隔的 evening、$100、well-being、??? 等均有明确原位边界。常规行内段落已有相邻字母数字判断，管线表格此前独立输出星号，需在同类边界复用。


- 构造的加粗、斜体两个最小例均先在 MarkdownIt 取可见字面值时失败。让表格沿用正文的 `emphasis_in_word` 后原文交付为 `12<strong>:</strong>30`。旧深验仍误认原来的星号，改用现有 MarkdownIt 的分隔符开闭规则独立核读。对行内、公式渲染和表格三模块运行并行专项共 156 项通过。再对真实第 5 表核交付区间，例词、前后文及顺序 22 处均对应。#S5.T3 的四个对勾与四个叉保留。没有另改纯 CSS 色彩范围。
- 新增的 22 篇 Golden 共 31 份输入与对应的采集摘要、所存字节、安全字段、回执及全局清单相符。05:21 工作树中 15 份 HTML 的 180 对材料引用与文件控件，逐一核对本轮迁移后的原始位置、链接序列摘要和实指控件路径，均一致。额外三份 AMS、一份 IEEE 主件均无 HTML 文件控件。


### Cambridge · browser_html

- 原 2 个 DOI 的就绪 DOM 加 JFM 一份同次响应。新增设计 3 个 DOI、4 件。5 篇的共同入口是 `#content-container .article.NLM`，4 篇研究论文与 1 篇综述。所见发表时间从 2020 至 2025 年，不能由年代推定对应页面模板。没有 online-only 或 JATS 的整篇新来源。
- 从 `CambridgeClient.fetch_result`、`BrowserPagePolicy.capture_document` 进入本家 `_cambridge_html` 准备和渲染。JFM.2024.1175 的就绪 DOM 已去掉 TeX，以同次主响应中同 DOI 同位图的唯一原式为准，共 557 个，含 83 个陈列、33 个图注式。JFM.2025.248 的 DOM 和主响应均有 .alternatives 内原式，优先原生 DOM。此前遗漏 650 个，现 523 个行内、127 个陈列，含 76 个图注式、B8 至 B11 列表中的四个编号。书目原式在收集诊断之前完成登记。两稿各有 11 组图窗副本，以各图独立锚点、图号和题注判断。语言学、营养学、综述另有 7、10、3 组，逐组比较两种尺寸及题注。只去除同一引文入口中辅助读屏提示，仍保留单独的读屏文字。
- 语言学稿的 7 张原生图像表及 tab3 的 4 段表注、营养学稿的起始 6 段及 4 张原生表的表注均归原位。营养学 12 个图注图片与父图保留关系，三个同名附件按行内控件及各自地址区分。综述的 13 位署名、18 个机构、13 个 ORCID 逐对核实，独立评审区另外 5 人不混入。按折叠控件、作者顺序与相邻标识核对尾三人。图注中的 4 个年份各自保持原链接。资料说明、旧型材料节和开放评审自链以所属区和文件面板确认。
- 关键词、许可、文件入口、行标题和说明由本家声明，删去共享元数据入口特判和本家重复拆词。五篇正式与断网重提取的 `body.md`、`sections.json`、`objects.json` 各自逐字节一致，未下载额外二进制。两个 CC BY 4.0 设计样本与三件可分发原件入 Golden。营养学稿未核得许可，留本机。
- **回归与留出缺口**　专属及共享六模块 `PYTHONPATH=src PYTEST_XDIST_AUTO_NUM_WORKERS=4 .venv/bin/python -m pytest tests/unit/test_cambridge_provider.py tests/unit/test_resource_evidence.py tests/golden/test_cambridge_provider.py tests/golden/test_source_snapshots.py tests/golden/test_attached_supplementary.py tests/golden/test_supplement_click_identity.py -k 'cambridge or 10.1017' -q` 共 34 项，另以相同并行配置执行 `tests/integration/test_supplement_click.py -k cambridge` 2 项通过。6 篇本家预留候选共 5 次超时、1 次就绪未达，无可用主件。早期 jfm.2019.557 另有一次超时。qrd.2022.16 首次因本地脚本识别就绪字段有误未留存，第二次取得，两次同属设计。以上均未计入独立验证。

### Innovation 与 IOP 补采前的分组

- Innovation 的 geo.2023.100034、energy.2025.100120 共 2 篇，两个落地页的 #FullText 均为等待图片，正文以本篇接口响应的 htmlContent 关联。前文 12 个 #Suppl-* 文内引用与 section#ack1-a.rep-href 中本文 DOI 无下载控件。两页 .articleEn > .articleType > .op-color > a.cc-link 的 BY 4.0 和 dc.rights 的 BY 3.0 有差异。先按相邻论文的明确链接核 10.59717/j.xinn-geo.2023.100035、10.59717/j.xinn-energy.2025.100124，已有 geo.2026.100207 两件关联输入留出。
- IOP 4 篇正式主件和 4 份同篇旧版。另查 28 份采集记录均无全文。10.1088/0034-4885/53/3/002 的 2 DOM、5 HTTP 仅见 .article-abstract 和访问面板。ae1dfc 和 ac3460 另有门禁和空壳。设计候选为 10.1088/1748-9326/ab2cae、1367-2630/ab14b5、2515-7620/ab92af、1748-9326/7/3/035701，预留同前缀的 1748-9326/ad5b0a、2515-7620/abe8e3。主件与 /data 索引同组。

### arXiv 嵌套表与附录引言

- 2503.07639v1 的 section#bib 与 section#A1 之间另有 div.ltx_para#p1，含 5 个指往多个附录的原始锚点，不能续接前置关键词标题。核对原处、独立归属及无锚对照。2512.13961v2、2505.09388v1 首次留出回放均在 `prepare_arxiv_floats` 的严格配对处报错，转回归。分别有 2 和 11 个 table 嵌套以及 16 与 26 个顶层 span 网格。按各自原生行列、表号和语义独立核对。另预留已知引文 2507.07024、2505.22323。


- 2505.09388v1 的 #S4.T10 直接格内 4 个 1×1 网格为语言代码，T21/T22 的 7 个 2×1 网格明确拆成两行表头。2512.13961v2 的 #Ax2.T35 两个 2×1 网格只属 Learning Rate 一格，有指向图 4 的链接。13 处均无题注、表头角色或跨度。反例为两篇 26 和 16 个顶层 span.ltx_tabular，直属题注及独立表号由 figure.ltx_table 提供。分别有 587 / 376 行及 3814 / 3789 格，按 ltx_rowspan_N 与 ltx_colspan_N 所示跨度解释后宽度相合。另 113 处内嵌单列 span 只表同格多行。扉页中的图标、链接、自定义宏独立于其他表格判定。
- Innovation 的 100035 为综述，8 图与 100 条书目，#Suppl-TableS1 仍只见文内引文。100124 为评论，1 图与 5 条书目。table#E1.formula 以 p.disp_formula 和 td.order-number 承载原 TeX 与式号。共同第一作者说明未明示具体关联。两稿仍各有 BY 4.0 与 BY 3.0 声明。续核同页明确链接的 100046/100125。
- IOP 四个设计主件均就绪，三份 /data。2515-7620/ab92af 索引在 #supplementarydata > .reveal-content > p 下有 a#ercab92afsupp1，docx 的文件名主干与原控件相同。元数据 DOI 与正文的 ercab92afs1、ercab92aff1 标识一致，原规则误报空索引。ab2cae 与 7/3/035701 的同位置入口仍属 #supp1。主文有 a 内含 h2#supplDataLink 与直接 a#supplDataLink 两型。须同时验证相似的异文标识与面板外链接。


### IOP、Innovation 的署名与材料范围

- IOP 的 2515-7620/ab92af 正文（1d151531c1）的文章 ID 与索引（386592b966）的 ISSN、卷、期、文章号及 docx 路径中的 2515-7620/2/6/061002 一致。旧 ab7d02 和新 7/3/035701、ab2cae 的 #supp1 控件对应三种不同文件名，不能反过来要求它们以 ID 为文件名。正文的 .wd-jnl-art-info-bottom.article-text > p 明示 2021-05-18 图示授权更新。#Acknowledgments 之后 ercab92afapp1–3 分别为数据可用性、代码可用性、作者贡献，均有独立相邻的折叠正文。缩写保持原文，不推断作者 ID。
- Innovation 另两篇 100046、100125 已取得原件。100046 的 .about-author1 > li > p > sup 为 4，所辖正文说明等贡献。前三位作者的关联标记含 4，末位仅 1 和 2，1–3 才是机构。100124 只有无指向的 Co-first authors 注记，未明示与 C 的对应。100046 的 81 行、721 格和原 100034 的 7 行、27 格为真实数据表，对照单行公式包装。六篇均有原生许可和页头 dc.rights 的版本差异，按同一字段冲突约定保留两条声明及来源。
- arXiv 2505 #p2 有三行首格为图标、后格单个明文资源链接。两幅正方形、一幅横向，原生位置与宽高均不足以判定为数据表。37 个有表号的数据表和 2 幅图分别核对。


- 原生 IOP 授权面板中的 3.0 和 4.0 版本各有无末尾斜线的 URL，.webref 内的可见版本号与路径一致，ab14b5 的 3.0 则有末尾斜线。仅版本一致且原文为该面板固定声明时才移交，保留图示变更、异版、额外说明。独立署名、许可与控件反例新增 5 项，先红后绿。
- ab14b5 的 #njpab14b5ft1 前有明确 Algorithm 1 标题，`span.proclaim.italic` 内 iRprop 上标负号、书目 28 及目标相连。原表 13 行各一格，前两行为输入和初始化，随后 11 行的首个文字节点各为不间断空格、序号、冒号与不间断空格，右侧依次为 2、4、8、12、8、12、12、8、12、8、2。原处理压成单空格。只为实际标记的编号前缀保留原值，不扩展其他正文的空白策略。


### AMS · browser_html

- 既有 13 个 DOI、35 份浏览器版本，含 25 份有采集记录、10 份仅能作兼容回放的存档。另有 7 份带完整文章的 HTTP 不作就绪页面。8 篇新 DOM 中 3 篇设计、JCLI-D-23-0589 与 JAMC-D-23-0225 两篇发现问题转回归，另 3 篇独立。未新增二进制请求。
- 正式 `AmsClient.fetch_result` 经本家 `_ams_markdown` 选取全文面板、`_ams_dom` 和 `_ams_assets` 登记图像、附录和附件，再交现有组装器。浏览器规则、许可范围、附件角色和引用配对、公式图片候选、附录算法缩进移回本家。11、10、3、11 个文内材料入口分别属于 AIES 0093、JCLI 0738、JHM 0228、WAF 0019 各自的唯一列表项，只有证实同站同篇的别名才可采用原稳定地址，不能凭会话参数补造。JPO 0234 附录的 12 段算法缩进按节及原始顺序核过。勘误稿仅移除同段已明示的装饰许可图标，原始声明、两条更正、图 8、致谢和文献均保留。
- 35 份旧 HTML 合计 833 个原始 math/mml，519 个有原生预览、314 个由 `article-math.json` 保存同位受限 MathML。只在本篇 DOI、路径、公式容器、原生帧和数学标识符一致时恢复。全部 35 份正式入口、JSON 往返与断网入口的章节、文献、对象及正文输出逐件一致。JAMC 0225 第 10 图依原图和缩略位置分别绑定 a、b，保留完整图各一次、共同说明一次，TIFF 仅归 a。原未归属的 12 个入口均核明。错父、漏项、重复、错地址与改变选择的反例均不能通过。
- **独立**　AIES 0026 的 2 式、JPO 0248 的 11 式逐个核对原始 DOM、保留字段、现场模型与离线结果。2010mwr3404.1 的 90 个行内及 33 个行间原生位图逐件核对位置与 URL，保留 123 个图像回退，未验证下载。多图和材料入口仅有回归证据。三篇未参与设计。
- **降级**　2009jcli2909.1 有 18 个原生位图。四篇早期脱敏快照丢失脚本，各剩 8、47、10、6 个 CHTML 帧，生产均已报告损失。旧件无法独立核原式，测试端仍报公式诊断和语义差异，不能算作公式通过。对 JPO 0214、JCLI 0589 的原始事件逐组核读，混排公式前后出现次序不合，原有非空文内锚链接目标仍能核实。另发现遗留帧中两处虽有文字但被 Markdown 当成链接。JPO 0214 #E2 的方括号后紧跟指数项，JAMC 0225 #UE5 的方括号后紧跟温度项。71 个残帧与模型原字面相符，解析后仅 69 个相符，原位置没有 a 标签。需要在渲染时按普通字符保护这些降级文本，保留已知损失，不反推结构化数学。
- 增强三个历史 Golden。专项 `PYTHONPATH=src PYTEST_XDIST_AUTO_NUM_WORKERS=4 .venv/bin/python -m pytest tests/unit/test_ams*.py tests/golden/test_ams_provider.py tests/unit/test_attachment_fidelity.py -q` 197 项及 15 个子项通过。跨家第四次回放加载了调整前的单父图预期，1 项失败，2034 项通过。补正独立父图/分图预期后连同表格证据再跑，175 项及 15 个子项通过。

### IOP 留出转回归与阶段门槛

- 两个原始与离线核验中 ab92af 的 17 节、47 条书目、4 图、1 表、1 附件均相符。此前独立核验把授权说明误归前面的摘要，现按独立信息栏的位置、相邻全文容器和原始来源地址检查，强行改归正文仍报错。ab14b5 的 11 个步骤缩进和 13 处行内式在表格字节区间 [32900,34827) 一致。
- ad5b0a 索引含真实 SM0001。abe8e3、ab9a21 在致谢后另有 Conflict of interest、Competing interests 与 Author contributions statement，折叠正文与数据声明交错，前两项不能归为贡献。两稿转回归，另预留 ac6e7d 和 ae9138。
- 本机已安装的 LitRoot 引擎与仓库对应文件一致。显式设置 `PAPER_FETCH_REVIEW_READER_ROOT` 后，5 个集成用例和 11 个 Golden 阅读器检查均通过。阶段全量 unit 为 4740 通过、454 个子测试通过，另 1 项在只有正文载荷且未登记原始树时合并摘要元数据触发 KeyError。已限制只有存在 HTML 树时才据其绑定脚注，性能边界和专测复跑 30 项及 26 个子测试通过。均不代替最终全套。


### 最后三家新增结构和对照

- arXiv 2512.13961v2 的 #p1 直接列出两组署名（68、35 人）及星号和核心成员图例，#p2–4 为资源链接。附录 #Ax2.I11 的三个行内图标有语义，不能按工具控件去掉。#S4.F17 有父图明号，#S3.F4 内有分别编号的 Figure 3、4。#Ax2.T39 包含有题名的两表 38 和 39，三处原始锚点结合题名唯一指向 39。逐项按各自题名核脚注、列表与引用。2505 和 2512 两篇分别有 37 张表、4,736 格、5,286 个展开位和 55 张表、6,962 格、7,322 个展开位，均是回归。
- Innovation 的 100035 在第三节第二个 div._figclass.figure 只有指向 #Fig-Figurebox 的控件及 img.figure_img#Figurebox，.figure_caption 为空且没有 .FigText。须关联原交叉引用 Box 1，不能按无图题丢弃。100124 本文的一条行间式与 17 条行内式合计 18 处 TeX。六组设计原件均保留页面 BY 4.0 与 DC BY 3.0 的冲突。
- 预留的 Innovation 100207 发现正文与栏目重复列关键词、#ack1-a 下多层包装及无地址下载控件，转回归。按页面链接补 100199 作设计对照、100215 预留。两篇的 landing .right-sup 均有一个无 href 的 .download_supplementary，.sup-mark 分别为 SI-Extended、SI_Data。正文有多条 #Suppl-*，另有本文 DOI，不足以配对下载文件。保留 unsupported_media 与 source_unclaimed(attachments)。两份原文分别有 4、5 个关键词且各有五项文末说明。100199 的 FE1 仅有一格 p.disp_formula，不能补造式号。每页另有七幅 #miniImgs li 图集及与第一项相同的 .atlas，须按 downloadImg 首参、正文 FigureN 与相同 URL 的预览和原文件关系逐项核验，非绑定图仍独立核查。
- IOP 的 ad5b0a、ae9138 在索引 #supplementarydata > .reveal-content > p > a#SM0001 所在段之后各有一项无属性 div，分别为大小及格式（2.4 MB DOCX）和带说明的（0.1 MB DOCX）。原只读 p 漏掉文件说明，后面独立的 Cite 与 License 也不能并入。两篇转回归。新预留 ad5463、ad90f6 在冻结后取得，说明分别是 8.3 MB PDF、1.3 MB DOCX，均只检查索引。
- IOP ac6e7d 的第 290 条书目（head 第 321 个 meta）题尾为 `models*`。原题、模型 title 与 segments 一致，ref.raw 交付为 `models\*`。先在真实原件和带 publication_date 的最小片段复现核对差异。测试侧改为核对解析出的 Markdown 文字与模型两处，分别删除星号都应失败。未修改生产或参与本家规则设计。正式和断网各 33 节、342 条书目、4 图、2 表，正文和附件索引逐字节一致。
- AMS 四篇缺原式的历史 CHTML 帧，从原始 .MathJax_CHTML 独立读取文字。JPO 0214 的 E2 与 JAMC 0225 的 UE5 中相邻方括号、圆括号导致两处非原文链接。为降级为 Text 的公式沿用普通文字转义，未改数学对象或无式哨兵。改前捕获两处，改后逐项核实 71 份模型文字与 Markdown 阅读器文字相同且无额外链接。原式仍不可恢复，生产降级保留。arXiv 缺主件的元数据路径已修，阶段复测 30 项、26 个子测试通过。


### 交付、入口与新增留出复核

- 08:35 UTC 的 progress.211GxEQN 已校验 8 项摘要。IOP 书目转义复核连同 AIP、Oxford、Royal Society 真实回放及出版社片段共 122 项、7 个子测试通过。AIES 0105 残帧中根号纵向部件为同一个 span.mjx-char 的两个字形及中间一个字面换行，没有 br。原保存字节和阅读器均在原处保留该换行。独立交付检查按单一 Text 中的字面值核，删掉换行或换成空格、硬换行均失败，真实四件的交付及断网各自一致。AMS、表格、TeX、渲染、交付片段 329 项、15 个子测试通过，仍不具备原公式证据。
- 20 条 HTML 路线均由本家明确声明附件识别器。4 条 XML 路线中 Copernicus 和 Frontiers 选用 JATS 通用读取，PLOS 和 Elsevier 各自处理扩展。对照迁移前登记的 584 份主件与 2,551 个 HTML 控件，原始位置、范围、角色、文件目标摘要、别名和次序逐一相符，仅 Elsevier 7 条与 MDPI 1 条更换规则名。后补的 4 份存量 DOM 另核，无多余控件。IOP、Innovation 的 6 份存量主件独立再比一致。
- 统一验收不再传递无人读的 attached 标志。请求采用同一 DeliveryInput，测试不再复制此容器。实际内容、取舍和切片仍由测试侧独立核验。按默认并行执行 unit 的 delivery_evidence、tex_evidence、acceptance_adapter_contract、workflow_acceptance，integration 的 attachment_delivery、frozen_delivery 及 golden 的 attached_supplementary，合计 514 项通过，2 条解析器警告。
- 08:41 UTC 规则冻结后取得的 arXiv 两组均转回归。2505.22323v5 的 #id1 下两个 span.ltx_p 分别嵌套 5 格与 6 格的署名行，与同版摘要的 11 人顺序相同。另有两组单位和联系栏，无锚点的 † 不足以推断作者。2507.07024v4 的 #p1 末行缺首格图标，三行均为粗体说明和链接。#footnotex1 在摘要附近而无明示关联。后续留出按既有 #bib.bib5 与 #bib.bib21 指向的 2401.10165、2402.14813 分组。
- 2505.22323v5 的 #S4.T1 含 165 个带 ± 的值和 33 格显式下划线。2505.09388v1 有 497 个同类标记，分属 span 格 422、原生 td 格 75，#A1.T37 只有图例。2507.08771v2 的 #S4.T5 有单独的粗体加下划线表头 AL+CS。应保留显式格式及其所在格，不根据值大小或图例推断标记。
- Innovation 100215 在 08:46 UTC 设计冻结后核对。落地页有两条同名、不同路径的 SI-Extended，无 href，两项 unsupported_media 和一项聚合 source_unclaimed。首轮核读脚本把无址控件预设为一项，按原始路径分别核实。四个带编号的公式和八处行内 TeX 之外，发现原文第 5、13 章的 h4 下分别有 7 和 1 个 h5，各带 span[level=3]。正文层级和归属有误，须转回归。下一篇依据该页 Previous Article 的 10.59717/j.xinn-geo.2026.100213 预留。


### IOP · browser_html

- 4 篇存量的 8 个全文版本，新增 11 篇就绪 DOM 与 7 个 /data 响应。最初 4 篇设计、4 篇转回归、3 篇未用于生产设计。总表将参与测试校验调试的 ac6e7d 也转入回归，最终设计 4 篇、回归 5 篇、独立 2 篇。主件按进入选区前的 DOM 取摘要，子件取正式 fetcher 的 decode_html 后交给登记器的 UTF-8，未另存传输层副本。旧 ab7d02 两个版本分别配同一历史索引。ac3460 的另一份 /data 是 Page Not Found，不计成功索引。门禁摘要、空宿主和验证页不计全文。
- 正式 `IopClient.fetch_result` 使用既有受管浏览器。文章从 .article-content 内的摘要、许可面板到 .wd-jnl-art-full-text[itemprop=articleBody]，按 h2.header-anchor 与折叠正文、下属 h3–h5 和文末各声明核对。占位参考文献区以 head 的非空 citation_reference 槽为准，保留原编号。ac3460 的 45 个位置中第 31 个为空，44 条记录不重排。授权范围、附件角色与身份回归 `_iop_html`，仅按同一文件控件 ID 与经脱敏的完整地址配对。复用已有登记、文件选择与绑定。删除通用层相同的站点分支。
- 19 份主件经正式、独立附件和快照断网路径，正式及断网各核对 98 个作者位置、306 节、1,162 条引文、128 个图表对象、136 个图像或表格部件和 9 个附件呈现实例。每份正文和附件索引均与相应离线结果逐字节相同。aa9f73 两版缺同次索引，要求附件时继续报 discovery_incomplete，不能据此认定没有附件。仅正文时各 17 节、70 条引文、69,031 字节。
- **独立**　ad5463、ad90f6 各有一份 SM0001，分别为 12 节、41 条引文、9 图和 15 节、52 条引文、6 图、3 表。后者 Code availability 为独立小节。**回归**　ac6e7d 核对 h5 及声明，书目星号核对修订见上。带期刊前缀的文件 ID、单列缩进算法、邻接 Cite 与 License 的完整附件说明均各只见一篇。无地址、异篇与签名轮换只用构造反例。未观察到普通 article/property、显式附录与非占位书目后备模板的新实件。
- 新增 ab14b5、ab92af 和后者 /data 共三件 Golden，逐件保留采集回执与脱敏说明。带本机阅读器并行执行 `PYTHONPATH=src .venv/bin/python -m pytest tests/unit/test_iop_provider.py tests/integration/test_iop_asset_scheduling.py tests/golden/test_iop_provider.py -q` 通过 50 项。对附件、署名、重提取、点击、已取原件及历史交付以 `-k "iop or 10.1088"` 复测 38 项通过，无跳过。

### 统一验收及存档复核

- 注册表测试同时核对每家 HTML、XML 入口显式声明。目录与附件专项 130 项、63 个子测试通过。精简参数后类型检查查出附件任务在未产生 envelope 即失败的分支，恢复其空值处理并补充 index、download 两例。两种模式都保留原错误、未发现状态与不可用资产。前述七模块连同 test_supplementary 复测 554 项通过，两条 IEEE 解析器警告也能在开工副本观察到。类型检查 425 个生产模块通过，`scripts/sync_version.py --check` 为 10.0.0 一致，未更改发布版本。
- 对照开工副本，4,636 个在场路径无新增删除或文件模式变化，原文档前缀、Golden 历史登记项与清单头均未改写。13 件历史预期的变化分属 Oxford 六份引用、Royal Society 一份节数、Science 一份题注、Frontiers 两份文本边界、MDPI 两份原式和 Copernicus 一份相邻界符，逐一有上文来源说明。08:54 UTC 的 progress.nklVP0w4 已通过八项摘要核验。
- Innovation 100215 的两级标题提示分别为 span[level=2] 和 span[level=3]，之后回到 h3 的 level=1，不应继续挂在上一个 h4 下。原件另有 12 个 TeX、84 个数据格、48 条引文和两条不同路径的无址控件。100213 的 16 个关键词锚有重复项与独立斜线，按原三份 meta 的有序全串核同一面板，保留首次出现的 11 个单项和斜线，不新增整串。该稿亦转回归，按其上一篇文章预留 100205。


### Innovation · official_html

- 2 篇存量，新增 9 篇共 11 个 DOI。5 篇设计，100207、100215、100213 三篇转回归，100205 独立。实际请求为同源落地页 GET 与正文 POST，`primary` 来自同次响应的 htmlContent，不能把加载图当作正文。早采 100207 仅保留组合取得时刻。其余八组逐件记录请求结束时刻，移除查询中的文章标识符。
- 正式 `InnovationClient.fetch_raw_fulltext` 及快照入口共用本家 `_landing_metadata`、`_read_landing`、`_extract_body`。按摘要、图文摘要与书目原槽归属，分开作者机构、贡献标记和未绑定说明。节间按同一 section1 与父 ID 恢复层级，保留声明列表及图中无题名的 Box。100035 最初的 8 个正文图连同图文摘要共 9 图。按原式节点和可选式号使用已有行内解析，公式布局表不再重复登记为数据表。复用共用的材料区识别器和现有许可字段，保留冲突说明。
- 两组存量的已保存 GET 和 POST 分别模拟正式响应，走客户端与离线流程。新增原件在正式取件后以安全副本离线重提取，已过滤的隐藏 ID 不重建。11 篇合计 160 个正文和文末章节、24 个前置区、273 个直属正文段、43 个文末列表、61 图、5 个数据表 992 格、34 处 TeX、580 条书目、1,375 条主文链接。100199、100207、100213、100215、100205 共 6 个无址材料入口，各保留所在路径和各篇未决发现报告。未请求二进制内容。
- **独立**　08:53:33 UTC 冻结后首次核对 100205。原临时核读脚本按 HTML 读第一张管道表而失败，保留该次失败记录。按契约分别以 MarkdownIt 的 table 规则和 HTML 读取实际文件。Table 1 为一行表头、16 行表体、119 格。Table 2 有 8 行、41 格、10 处 rowspan。逐格和字节位置均符合。另核 5 幅正文图注及 1 幅图文摘要、2 表标题、25 个直属段、5 组文末列表、56 条引文、165 个链接、78 个上标、9 个下标和 3 个通信关系。未修改生产规则或测试预期。三级小节、编号式、无编号式、等贡献和无题名箱图只有回归证据。
- 100124、100035、100046、100199、100215 五组双件 Golden 和来源回执已登记，连同旧两组逐一核对。通讯地址按关系一致替换，共同署名、归属和交付内容不变。`PYTHONPATH=src .venv/bin/python -m pytest tests/unit/test_innovation_provider.py tests/unit/test_provider_bundle_registration.py tests/unit/test_provider_catalog.py tests/unit/test_attachment_fidelity.py tests/unit/test_source_snapshot.py tests/golden/test_innovation_html_replay.py -q` 通过 131 项、63 个子测试，另有两条既有 IEEE 解析器警告。


### arXiv 两组行内内容和图形公式的原件证据

- 09:00 UTC 冻结后取得 2401.10165v4 与 2402.14813v3 的主件及同版摘要。两篇都发现遗漏，两组转回归。前者 #S2.I1.i2 的 table#S2.Ex2 和 #S2.I2.i2 的 table#S2.Ex4 均在第二格中有一个 span.ltx_markedasmath，直接子项按顺序为 MathML、单个 U+0020、另一 MathML 和尾文 `-form symmetry`。首式分别为带 N 下标的双线体 Z 和双线体 R，次式均为 `(d{-}p{-}1)`。第四格分别为 (b)、(d)，第一和第三格只是空边框。#S2.Ex1、#S2.Ex3 为单一数学节点。原入口进入首格多式时放弃整行，导致式号和内容分段，原始行列与陈列角色检查失败。需保持两个数学片段独立并共同属于原格，普通解释段仍分开。
- 2402.14813v3 的 #S3.E14、E18、E20、E21 共五幅 SVG 在 MathML 的 mtext > object[type="image/svg+xml"] 内。原始 alttext 与 annotation 中有对应的图形指令，E20 内的顺序是 IV、III。检查现有模型与交付发现 E14 在等号处中断。后续按实际资源位置核对可用表示。


### 同格公式、图形和 F12 写入时区间

- 2401.10165v4 的 #S2.Ex2、#S2.Ex4 各按单元格读取式间空格和末尾的 `-form symmetry`，式号仍在各自的方程。用原有 Text 来源角色区分式前、式间及式尾，局限于对应方程。旧片段没有这两个新增角色，沿用之前的布局。序列化往返后仍保留原有字符、真正的分格和式号。构造片段先复现错分格，再检验删空格、改尾文、错转义和吞格。受影响验证 133 项通过。
- 同一式内的图形按来源顺序进入原有对象注册表，保留 `inline_media` 身份和各自表示。图形与公式同段，紧跟在公式下方。带明确 equation 布局标记的格不产生 table_cell 归属，普通数据表格仍保留。构造双图段在改前遗漏两图，改后文章读回、含多字节字符的切片均匹配。调换图址、缺图、改标签或式内文字均可检出。含 arXiv 和 Innovation 的 unit 与 Golden、markdown_evidence 及 delivery_evidence 并行合计 412 项、88 个子测试通过。原件核对另列。
- F12 复用原有表题与 DOI 标签的区间反例，补充写入时原地移动表题起点的受控故障。改前正常写入和写后篡改两例符合预期，写入时改动误通过。原因是原坐标和写出参数共享同一份可变记录。写出前单独保存各条坐标，按最终文件核对，不重解析内容。两种错误均报 `occurrence_invalid`，正常文件仍通过。`PYTHONPATH=src .venv/bin/python -m pytest tests/integration/test_frozen_delivery.py -q` 完成 173 项。


- 09:12 UTC 的 `progress.Viz5Ikih` 工作树与本地核读归档 8 项摘要校验相符。按现有 F10 的 Springer 独立附件 `table_note`，检查 F12 写入中清空含图片的表注。前一次 JATS 随文探针无独立结构表索引的 notes 字段，不能用来验证该契约。改用确有该字段的独立下载入口，改前清空已显示的表注未产生错误。写出前保留实际表注字符串列表的副本，改后报告 `media_evidence_missing`。未改随文表内容、渲染、下载和历史读回。`PYTHONPATH=src .venv/bin/python -m pytest tests/integration/test_{attachment_delivery,frozen_delivery}.py -q` 并行 260 项通过。
- 2402.14813v3 改前无 h1 和原生摘要区。article 下第一个逻辑块的 #p1.1、#p1.2、#p1.3 至 #p1.5 分别是与同版题名相同的首行、署名和单位。下一段 #p2.1 连同三处数学与该版摘要对应，随后才是换页与目录。现有交付将整个前部送入正文，并再次生成题名和摘要。保留行内原值和作者的上标、斜体，只有同版、结构和内容证据均对应时可拆分。已重放确认图形所在 E14/I、E18/II、E20/IV、E20/III、E21/V 的地址、顺序和切片。上述首部调整会移动后续字节坐标，须以修正后的文件复核。


### 同版扉页与第二组方程的实际交付

- 本家只将已解析的可选同版摘要信息通过内部参数传给正文入口，离线入口在已有 `arxiv-abstract.html` 时用同样的参数。原版本、题名、带标号作者、单位行、摘要内容及目录前的换页边界须同时成立。保留上标、斜体和三处原式，原文无同版对照时照原顺序保留。未增加请求，未向元数据写入 DOM，未改摘要与 PDF 原合并优先级。
- 2401.10165v4 的 794 个数学节点和 82 组布局逐项核实，含前置上下标、花体字符及两行混排。2402.14813v3 有 723 个数学节点，其中一幅独立矢量图内有 6 个，另核 114 组布局。前四行署名与单位保留 7 个上标和 6 个斜体。YAML 题名字段和可见题名分开核实，两个显示章节不再各自重复。第一轮核读把 YAML 也当可见标题，改为分别核实两处及正文同名反例。公式中的 `\dots` 以双份原始 TeX 和最终表达式逐项确认为准。五幅图在修正后核得 E14/I [72574,72633)、E18/II [75518,75578)、E20/IV [76264,76324)、E20/III [76325,76386)、E21/V [76901,76960)。每幅一次，4 条原式转换损失和 5 条图形回退均保留，绑定与正式交付、离线稿一致。两篇均为回归，仍分别有 8 条、4 条降级式。
- 09:20:08 UTC 冻结后，从已知参考文献预留的 2405.04434v5 与 2502.10341v3 均首次取得同版摘要和就绪主件。前者 #S3.SS2.SSS1 的图例及 9 个名称有原生单线，已有表格和图注同类标记保留。#S4.T5 的 10 组 2×1 小表在 th 内分两行排中文，无表题、跨度或独立引用。后者 #A3.T6 为同一 minipage 下唯一有题无体的表容器，后续 #A3.p1.1 是唯一无独立引用、无题名的 12×2 表体。#abstract1.2 三枚无字图标各与同一行明示链接和文字配对。两篇均转开发回归。
- 2502.10341v3 的 #S4.T1.pic1–30 为单元格内 SVG。相同圆角路径叠印白色底层和前色，23 个绿底、7 个红底。foreignObject 两个直接子项分别给出有同式证据的箭头与数值，#pic1 为 ↑2.4、#pic6 为 ↓0.6，均无空格。改前原件和构造的单格均在输出数据网址时抛 `Invalid table image reference`。原有 `source_alt` 保存箭头和值，图像表示的 `source_locator.background_color` 只记录本家已核定的六位底色。无本地文件时按原色与转义后的原文字交付，同一图片仍占一个 inline_media 区间。有本地文件时沿用 img 和原替代文字。未改动一般 HTML 图像的 URL 限制。无该可选键的旧表示不触发本处理，未补造数据，也未改变媒体身份或下载状态。
- 构造例核过文本、错色、错方向、数值变化、漏图、标记注入、错误 URL 及有无本地文件两条路径。原核验只比本地图片地址，现已能同时检出本地同址替代文字变化。三项 arXiv 集成反例的旧替身在调用前因不接收 catalogue 失败，转发该参数并断言版本后，原故障均按约被识别。执行 `PYTHONPATH=src .venv/bin/python -m pytest tests/unit/test_{markdown_evidence,table_fidelity,table_grid,document_registry,delivery_evidence}.py tests/integration/test_arxiv*.py tests/unit/test_performance_boundaries.py -q`，370 项通过。
- 2405.04434v5 中 #A7.T24.2.5.1 为两个金额，#A7.T27 第 3、7–10、13、16–17、23、27、35、38、40、42、43、45 行各有字面输入示例。均无原生数学节点。原测试把普通文本格里的美元符号重新当成公式，17 格误报。仅在 IR 全为文字、交付单元格只有一个文字节点时直接核对完整原串。错字、缺界符、改成强调和真实数学节点丢失界符仍失败。三个构造用例改前失败，改后表格、Markdown、交付及 arXiv 集成 275 项通过。真实整篇已重放，保留 4 个转换损失。


#### 同色文字与按行变化的高亮（09:38 UTC）

- 第六组复核，原件 2502.10341v3 的 #A5.T10 题注明确说明各行用于优化的任务由高亮标出。13 列表中有 24 个单元格的唯一文字子项带同一 #FFE6E6 底色。第 4–7、9–12 行分别落在 MMLU 和 HSwag，第 14–17、19–22 行分布到两列。另查 2503、2507、2512 设计原件中的整行底纹、固定列底纹和多层样式，不能据此推断同一用途。#S1.p3.1 的双色词同时有粗体、斜体，#A4.p1.1.1 的斜体带前导空格。#S1.F1.6.1、#A3.F7.6.1 的题注及 #A1.T5.11.18.1.1、#A4.T9.5.3.1.1 的表格也有带强调的双色词。原有颜色片段只表达前景，一旦同节点再带强调就只交付其中一种。
- 无下载时的 30 个 SVG 另核本地文件路径，逐个比对源名字空间、几何、文字、颜色和保存字节。原生视框为 22.02 × 7.59，现有质量检查报告 tiny_dimensions 和 media_evidence_missing，保留这些诊断。其余 13 个远程图未取。外部默认阅读器会过滤颜色样式与 mark，本项目仅能核实原始交付文件、保留下来的文字和强调，不能据此声称所有阅读器均保留颜色。


- 测试先复现原始 DOM 能假冒背景声明、模型不能表达任务高亮两处问题。工作副本剔除外来的声明，在本家核准后才产生所需颜色。沿用 ColoredText 的 color 与 style，mark 只表示当前片段底色，无色的普通 Styled 拒绝 mark。前景色与同处的强调保留原有范围及前导空格。构造的错色、改标签、漏文字、移除强调、注入样式和无色读取均有反例。运行 `PYTHONPATH=src .venv/bin/python -m pytest tests/unit/test_markdown_evidence.py tests/unit/test_table_fidelity.py -q` 141 项通过。

### 跨路线断网核对与按原件纠偏

- 首轮对 arXiv 以外 142 份新增主件按原摘要载入，在断网环境重走提取、材料重发现、校验、组装、序列化和三份阅读文件校对。初跑遗漏 IOP 材料重发现引出 7 条缺条目告警，补齐正式调用后该家 11 篇复核。Copernicus 的临时采集记录没有 landing_url 参数，依本家 XML 父路径和已核地址在内存恢复，未改存档。142 份均能生成交付文件。以下另核断网读回的分节差异和测试侧原件告警，交付成功不计作内容验证。
- Springer 清点 417 份主件摘要，414 个 DOI。只有 BMC 2009、2018、2022、2023 年 4 件在 Abstract 的 #Abs1-content 同层交替出现 h3 和 p，2009 年 Results 下连续两个 p。测试侧只对段落计数，使 14 个小标题、15 个段落错位，产生 19 条 metadata_mismatch。按父 ID 和实际子项顺序核标题及段落，加入换名、删段、错挂反例。正式输出未改。含普通摘要对照的 6 件共核 14 个标题、17 段、1 处斜体及实际字节区间。断网修正前后 18 文件同摘要，正式入口和断网正文也相同，2009 年公式降级保留。Springer/Nature 专项并行 236 项与 15 子项通过。
- Annual Reviews 原入口的节号 span 尾部已带分隔，后继标题 span 被再次插入空格。5 篇新增 80 处、9 份历史 69 处，共 149 处。核 24 份来源的 666 个节范围、1,847 个对象位置。三份既有 Golden 的 control-030123-013355、control-090419-075625、environ-102511-084654 逐行只删除额外空格 5、13、5 处；resource-120524-040849 改列回归。
- 09:34:58 UTC 新留出的 control-062322-100607 31 个编号均一致。另见文首 .article-title-and-authors 下第一个 .author-footnote 的两段分别是文章级许可、空的 capture-id。后一个 #afn1 有星号共同贡献声明，7 人只带单位号 1。旧实现及原核验只考虑首段。此篇转回归，按直接脚注段逐项核许可和贡献，保留原 http 链接，贡献不推断作者。图 2、3、5 的许可留在图注。三方图片未采，安全 DOM 再去除一个正文外广告框的查询，前后三份阅读文件逐字节一致。固化前核 44 节、46 范围、167 条书目、6 图、1 公式、43 次对象位置，保留原公式降级。


### 定理标题、统计量与句间的空白节点

- 对设计件 2107.07511v6 和 2505.09100v4 的断网往返发现，14 个 Section.heading 从两空格变为一个，富文本仍重复。原生 h6.ltx_title_theorem 的标签和说明间仅有一个粗体空格，例如 #Thmtheorem1.3 和 #S5.Thmtheorem7.3。两份阅读稿及两个索引往返时哈希虽相同，仍有重复的空格。
- 对当时的 621 份历史主件和 159 份新增主件查原始树，共 70 份有仅含空白的样式子项。关闭按钮、下载图标等不代表正文问题。原样通过正常入口核对，2605.06556v1 的 7 个定理标题、Oxford btaa153/btaa161/gaaf013 在比较符、给定值和 p 值附近的 2/5/8 处，以及 Science abp8622 第 34 行句点后分别含一个普通、不换行或窄空格，进入共享 _inline 后各产生两次。另见 Desk adf5041 的 FLUXNET 短语、adq6529 的 IPCC 文献、AIP 5.0304975 的会议题名。对照保留有内容的两侧空格，空标签不增加分隔。构造例及原文定理回归先见 4 项失败、2 项通过。改动前已按原始树的相邻文字确定 5 份既有 Golden 的 23 个位置和预期摘要。


- 在原有样式边界只让有正文的样式项另发尾随空格，纯空白读取一次。最小片段和原样定理 6 项全过。重放 5 份 Golden 及 3 份 Desk 后逐一核对每个受影响项的来源路径、前后元素、模型及往返、实际字节区间、章节归属和对象顺序。Oxford btaa161 的一项在 Table 2 注内，gaaf013 的 2 项在摘要、6 项在正文。Science adf5041 位于第 3 个模型节，adk5737 位于 Fig. 4 题注的 b 内嵌 i，adq6529 位于第 8 条书目，按原出现位置各少 1 个多余空格。
- 五份 Golden 的 23 处全部对应预测的字节。另按每四字符向上取整，btaa161 摘要长 2,499 未变、正文 77,640 → 77,635，文件 token_estimate 20,035 → 20,034。gaaf013 摘要 2,357 → 2,355，正文 60,539 → 60,533，合计 15,725 → 15,723。仅写入这 23 处及 2 个派生值。执行 Golden 的 golden_corpus、completed_fulltext_baselines、arxiv_review_regressions、november_extraction_audit 四模块，按上述五篇及原文标题筛选，61 项与 2,058 子项通过。新增两份 arXiv 设计稿及 AIP 设计稿的断网阅读正文分别减少 13、1、1 字节，章节和索引往返一致。

### 正式附件索引与后续真实原件

- 首轮只为有附加材料页的 IOP 运行离线重发现。按 index 请求复核 159 份，150 份进入支持附件的分支。Frontiers #SM1 的两份 fmars（2019.00227、2019.00260）有原始空数组、没有下载目标，原离线状态错误地为 complete。fmicb.2011.00094 中三张只有表名的附表 TS1–3 又作为文件计入，与可下载性不同的 Fs1 混淆。实测出现三个缺表示和一个区间异常。3 条原件测试先失败，复用本家已确认的表体判断与接口失败投影后，同组 9 项全过。三份空数组各保留 1 个未解决的材料、supplementary_url_unresolved 和 discovery_incomplete，4 份非空数组 7 个目标保持。无接口件的旧 fpls 档用 source_entry_missing 标明证据缺口。15 份新件重新按 index 核，正文和分节文件与本次修正前逐字节相同，仅上列三份的 objects.json 变化。表体缺失、行不齐与未能确定列对应仍如实保留。
- 09:42 UTC 的 Annual Reviews 留出 environ-120920-100056 通过 9 个节号、21 人 19 单位、188 条书目、3 表和 5 图比对，另发现 .metaDataBlock__Item 中勘误标题、.consanguinityBlurbContainer 说明和 annurev-eg-47-022423-200001 原链接漏掉。转回归。与多媒体卡分开，在正文前保留这一组。正文增加 [1111,1305) 194 字节，原 28 节和 39 处对象归属及切片不变。原件 og:url 用于独立核查贡献中的 6 个图表内链，旧测试取空的元数据地址，改后仍能检出对调。新件权利说明及图注保留，未取第三方媒体。再脱敏只去掉广告查询，三份交付文件同摘要。
- arXiv 2405.04434v5 原文核 734 行、1,793 格及 69 处下划线，2502.10341v3 核 225 行、1,087 格及 24 处标底、47 处颜色兼强调。模型、索引、本地文件和已知降级逐个核对。09:42:45 UTC 冻结后取得 2401.04088v1、2503.06823v1，两篇均转为回归。前者 #S3.T3 的行表头包含 7 个两行单列的基准名及测法，#S3.F5 保有真实数据格；署名块后 5 行为同版 26 名作者的后 22 人。后者两位作者的星号与页码组件后 #footnotex1 的共同贡献文字相连。只在对应证据范围调整。


#### 辅助页的对象与独立论文

- 从 Frontiers 新采的 11 个 landing.html 原页区分原图、缩图与站点卡片。旧测试将辅助落地页当成另一篇全文，2,467 个未认领标记逐路径对应主图 1,173、目录缩图 1,173、期刊卡 55、公告卡 66。37 个对象告警对应卡片 22 和表 15，另有相同 15 张表的表体告警。沿 XML 的图表身份、正文顺序和落地页明确目标比对。原始 fpls.2020.01216 的 T1/T3 三个空 span 在 XML 有 im7、im8、im12 公式，仍随 XML 交付。对调对象、缺项和不等价镜像有反例。以 15 份真实 XML 前后比，新增索引请求只改已有 10 个对象的附件字段、发现状态和 supplementary.md 的 10 个出现范围。与同样请求的旧逻辑比仅上述三份异常改动。Frontiers、附件、重提取与交付专项并行 285 项通过。
- Annual Reviews 09:49:56 UTC 冻结 52 项，09:50:38 UTC 从既有 control-030123 书目 #B2 取得新的独立论文 control-053018-023834。核 30 个相邻编号、41 节、118 条书目、11 图 1 表、43 个直接区间及 42 处对象出现。3.5 下的三级标题 span 确实为空，段内斜体 3.5.0.1 和 3.5.0.2 与二者之间的表按原顺序交付。临时脚本原先把空元素列为有文字的标题，按真实原树另查内容及归属，生产与仓库核验代码未为此调整。模型、正文和两份索引往返相符，冻结摘要不变。专项并行 177 项和 1,647 子项通过。无作者星号的贡献声明、勘误卡仍只有回归证据。
- arXiv 两份代表件 2512.13961v2 与 2507.07024v4 的同版摘要均明示 CC BY 4.0。按授权公开范围二次脱敏，保留文章、版本、署名、许可和原图形程序，去掉追踪参数和非必要个人字段，邮箱换为 example.invalid。4 件内容与派生 provenance 在清单核总摘要及从属关系。两篇按各自原 DOM 核归属的 Golden 已通过。09:53 UTC 的工作树与本地记录保存到 `progress.8puzI63r`，8 项摘要一致。


### 文后图、程序清单与署名的来源

- 第七组两篇回归走 arXiv 正式 HTML 和同版摘要入口。2401.04088v1 的五行粗体人名与同版作者清单对应。26 人按原序保留，不把余下姓名挂成第四人的单位。#S3.T3 中七个行表头内只为换行排版的子表作格内文字，真正的数据格和图组仍在。该文登记的表由 13 个回到 6 个。书目后的 #A0.F9、#A0.F10 各有原文引用，位置为 #S5.F7.3.1、#S5.p6.1。两图归无题的文后区域，不推造附录标题。对照 09:57 UTC 的文件，改正归属只影响 sections.json 和 objects.json，阅读稿相同。
- 2503.06823v1 的 4 人、2 个单位、两处星号及分页后的 #footnotex1 有明确对应，保留贡献关系。另 3 处原本降级的公式仍有诊断。第七组实件记录在本机 arxiv/verifyseven4.log，专项 39 项通过。
- 第八组 10:02:39 UTC 冻结后开的 2401.06066v1、2507.20534v2 均转回归。前者 #id1 有 17 人及换行后 4 个单位。作者顺序有同版摘要印证，星号没有定义。#p1 的未定义宏之后仍有可见报告号，2405.04434v5、2412.19437v2 也有独立的题前内容。后者 #S4.T3 有 26 个带额外行内包装的粗体下划线格。#LST1、#LST2 各自有题注、标号、可见程序和同控件内的纯文本来源，在 #A2.p4.1 分别被引用。两段 39 行和 14 行的可见字符各有一个反引号被排成左单引号。逐行比对后才可采用对应的原缩进及引号。标题前另有 16 像素方图，与正文图、子图和带题注的程序分开检查。

### 动态公式的独立核验和索引回放

- AMS 按原 DOM 父级、兄弟序号、式号、相邻帧及标题复核两件同次公开投影。AIES 0026 的 2 处与 JPO 0248 的 11 处合计 9 处陈列、4 处行内。两次同值异位也各自保留。13 个旧 DOI 的 35 件有 833 个脚本位置，519 个原生预览，另 6 个 DOI 的 12 版共 314 个位置按原帧逐个核验。直接帧 219、显示框 95。正文 304、图注 10。两种父级均核对所属图或段落。只在测试端补全独立读取，消除 13 条诊断错配、13 条降级错配和 15 条行内错配。4 份早期原件仍有 8、47、10、6 个残帧，原式不可确认，保留降级和核对差异。另两份位图公式仍按位图交付。8 件 24 份输出摘要不变。3 项定向用例先失败后通过，扩大后 54 项、15 个子项通过。
- MDPI 在 4 份早期主件上核实 35 个图注和 1 个表题。主件有 99 个空槽，画廊有 98 个，弹窗提供 99 个实式。附图 f0A1 没有画廊。membranes14040086 的 f009 两组编号分别为 22、23 和 57、58。ijerph17249592 的图 5 有 7 个链接。测试从对象自身控件和唯一弹窗目标核对三处的顺序、链接及原值，消除 45 条诊断错位、81 条行内错位和 13 条链接错位。实际缺失仍按位置记 81、217、235、382 个，共 915 个。math10173154 只取可见机构 1 至 4，第 4、5 人上标 5 和 5、6 未得到定义，仍报告折叠面板及两人共 3 项。旧档与删去投影的构造件分别核实，后者只核对触发条件。8 件 24 份输出摘要不变。专项 78 项和 52 个子项通过。两家均未用后来取得的内容代补历史稿。
- 10:00 UTC 前已归档的 163 件按现有离线入口及 index 请求重发现，走资产核验、实际写入、读回、验收和独立来源比对。身份解析、正文、必要文件各 163 件具备。内容保真通过 120 件、降级 43 件。资产索引 156 件完成、3 件降级、2 件不适用、2 件未知。开发快照缺正式执行的完整来源链，163 件整体均为降级。早期临时脚本遗漏资产核验步骤和无材料路线的请求方式，已按 CLI 调整并重跑。相对 09:57 的文件，9 份 Innovation 的对象索引按所有路线统一的 index 请求记录未完成状态，另有上述文后图的两个索引。阅读稿全部相同。
- 10:05 UTC 合并 unit 有两项失败。AMS 失式保护使显式公式中的美元定界也被转义。对当时 706 份 HTML 的原树核对，1,723 个含美元或圆括号定界的公式容器分布在 IEEE、Cambridge、Oxford、IOP 和 Wiley。仅 Oxford 有 199 个无内嵌表达或图像的此类容器，另有本家规范化。没有发现原生 data-paper-fetch-markdown 属性。两项失败只作为既有契约的构造证据。限定在明确的公式容器和已转换子项内识别完整定界的单式，保留周围文本、标点和金额。普通字面值、链接形失式和外部属性另核。专项 264 项和 15 个子项通过。10:11 UTC 再跑 unit 通过 4,817 项和 454 个子项，44 条告警。10:14 UTC 的中间备份 progress.IlkYYT2f 已核八项摘要。

### 索引零项、旧站内编号和新式程序

- 10:13 UTC 运行的阶段 integration 通过 983 项、2,553 个子项，1 项跳过。另在本机已安装 LitRoot、Ghostscript、libvips 下并行核 19 项，均通过。四份审计的文件需求均为零。AIP 5.0339733 与 MDPI math9182231 内容验收通过且登记完整，结构化表无需二进制，资产为不适用。arXiv 2401.10165v4 与 MDPI math10071048 分别有 8、235 处公式降级，保留资产预期未知。未根据空下载列表认定发现为零。
- Frontiers 2019.00260 曾独立核对正文。由于它后来参与了离线空响应的纠偏，最终清单将整篇改列回归。另从 fmars.2023.1101972 的原始书目 B60 和 B23 预留 2018.00184 和 2020.00450。2018 稿没有材料控件。2020 稿第 8 节指向 SM1，取得落地页，按 DOI 尾号访问本家材料接口发生 RequestFailure，没有状态码或响应正文，未重试。原入口的失败与离线无件分别核对。
- **设计前核查**　12 份已取文章页均有同篇 citation_doi。citation_firstpage 与全部可匹配 XML 图名的站点原图路径中的唯一文章编号一致。6 份新稿和 DOI 尾号相同。6 份旧稿的 XML 仅有 DOI，elocation-id 是省略前导零的尾号。2019.00227 的 8 图均指向 440991，2019.00260 的 6 图指向 436930，2011.00094 的 4 图指向 9775。原按尾号取得的 3 份空数组继续原样保留。2020.00450 的 2 图另指向 530844，仅作结构回归，不以失败重试或改查此稿。其余两篇没有材料控件。
- 10:25:49 UTC 仅按 2019.00227 的已知编号在现有官方接口另取一次 440991 的响应，未取文件。返回一项，XML 的 SM1 为 Data_Sheet_1.docx，接口名 Data Sheet 1.docx，公共文件地址同时有 440991 和原文件名。摘要 `0a6a7eabda6183462f225b0cbfe3706b032df749cbb9b502526f3bcbee31250a`。据此可在已有同篇文章页且身份及原图关联明确时选用站内编号。只有 XML 或旧包不能按新请求解释，禁止增加落地页请求。
- arXiv 第八组复验，2401.06066v1 的 17 人、4 单位、20 条关系、21 个上标、10 表 193 行 995 格和 147 个公式核对相符，原有 2 处降级。2507.20534v2 的 6 表 123 行 743 格、26 处下划线兼粗体、18 处正文图示及两份程序逐项核对。Listing 1、2 分别有原编号、引用和定义，改错标签和删除编号均被检出。专项 43 项通过。
- 10:18:06 UTC 冻结后首次取得 2409.02060v2 与 2401.03065v1，均转回归。前者 #A4 48 处列表各有图和相邻正文，原结果已经同位保留。#abstract1.2 的五行三列有三处 rowspan 和五个链接，首列标记分组。标题图有同位文字及同版全名。第 16 个姓名容器实含两个姓名，完整顺序与同版摘要 24 人对应。
- 后者一个署名区中有六套姓名、联系与单位，旧结果只有 1 个姓名和 11 个单位。86 份程序中，14 份在无编号排版容器、64 份直接在段落内，此前落入控件解析。#A5.SS3.SSS2.p2.2 第 9 行、#A5.SS5.p5.1 第 7–9 行与 #A5.SS5.p6.1 第 18–22 行的红字均有原生 span 和同一清单的程序对照。17 份共 18 组成对排版指令，含 2 处跨行，33 个原生着色片段，其中保留程序内部的空格和空行。需要在代码块内保留这些着色范围及原始位置。普通程序、原有文字强调和数学不受影响。

### 代码块中的字符位置与成品字节

- 将 2401.03065v1 的 17 个有色程序从原控件和样式节点分别读取。18 对标记各自与显示位置对应，共 33 个着色范围、12,573 字节程序、76 处双换行及 8 段三反引号。两条最小测试在改前失败，分别为原模型丢失颜色，以及反引号使核验误读下一段正文。沿现有 CodeBlock 增加仅在本块有效的颜色范围，按原字符计数和来源保存。既有无色块的键和围栏不变。组装和缓存读回按同一段落处理，渲染与表格内嵌均对正文先转义，索引用成品字节。核对器独立读出代码、前色和位置，错色、平移、丢空行、重叠、越界及非法色值均有反例。
- 先用这 17 份程序构造可单独断言的标色节点，再由 2401.03065v1 原样走正常入口、模型读回、index 写入和离线重建。共 86 个代码块。17 个有色块的文本、原节点路径、色值、范围和输出顺序逐项相同。临时记录在 code-reader/controls.log 和 replay1.log。LitRoot 的 ReactMarkdown、GFM、数学和默认清理插件保留全部 17 块原文和 33 个 span，均过滤颜色样式。本项目未改阅读器。此时站点核验仍有程序和署名差异，按本家另核。
- 共享专项 `PYTHONPATH=src .venv/bin/python -m pytest tests/unit/test_{document_registry,delivery_evidence,table_fidelity,source_snapshot,source_tex}.py tests/integration/test_{frozen_delivery,markdown_math_review}.py -q` 使用已安装阅读器并行通过 440 项，2 条已有 XML 解析告警。相关 5 个生产模块 mypy 通过。

### 2026-12-31 10:48 UTC　正式旧包重建与独立表失败的状态

- 从前述 413 份 Desk 全文重新读取实际归档和清单。先以 `load_manifest(source_only=True)`、`reading_owner` 和允许旧版的只读快照入口逐篇比身份、主件和全部 193 个子页摘要。旧清单 6、验收 4，410 篇 complete，3 篇 degraded。以原请求在独立临时目录执行 `run_reextract`，逐篇重新发布、以现行读者读取清单 7、验收 5、诊断和新快照，核原获取时间、源记录、旧提取修订、快照摘要与原件不变。本轮没有回写、补取或覆盖旧档。开发脚本为 `desk-current/inputs.py`、`regression.py all 10`。10:43–10:44 的 full1 共 381 篇 Springer、16 篇 Science、16 篇 PNAS 均能读回，409 次退出 0，4 次退出 1。407 篇整体完整，6 篇降级。此处的可读性、请求满足和整体等级分开计算。
- 逐一核对这 6 篇的旧绑定、重建对象及具体损失。10.1038/s41561-026-01994-3 的可疑占位、10.1038/s41467-024-45286-z 的公式损失仍在。10.1038/s41561-021-00828-8 的 4 个 Source Data 和 10.1073/pnas.2629360123 的 Movie S1/S2 在原文有入口而旧包缺文件。10.1126/science.adf5041 原表保留不规则网格及列映射未决。以上两篇新增缺件和这份表在旧报告均为 complete。已知损失继续影响现行判级。
- 10.1038/s41586-026-10880-2 的主文 `#table-2` 内有指向 `/tables/2` 的 Full size table，题注 Extended Data Table 1，原包只含 table-001.html。该扩展表只能保留题注、入口和失败信息。重建后 12 张扩展图与 2 个文件均已验证，表体和相应快照缺失，表对象的 viewer_entry 失败，附件项却记为 not_archived，带 viewer_unavailable。定位到交付清单按下载 URL 关联失败，这个查看页没有二进制 URL，离线失败记录提供的是对象 ID。先在随文、单独附件及重建构造中检查，目标是让对象与清单一致，保留原缺失和非零退出。

### Frontiers 旧文站内编号与独立稿复核

- 10:38:39 UTC 依据 00227 的已知证据冻结。本家 `_frontiers_assets._landing_article_id` 只在有待解析附件、已经留存或本次会话已取得同篇文章页时核对规范地址、两边 DOI、唯一数字编号及按来源顺序逐一对应的图 ID、原图文件名与同站地址。仅凭页码不足以换址。随文和独立附件复用同一规则。已有两个来源和不同编号的响应时，白名单保存字符串 `frontiers_article_id`。重建对照原 XML 和同次留存页复核，冲突会拒绝。无参数的旧包按原接口解释。不追加页面请求，不影响直达 XML。归属与物理表核对由本家测试读取原文，使用既有统一对象、快照及验收。
- 00260 的 6 幅图指向 436930，冻结后一次正常查询取得唯一相符的 PDF 地址。00227 的 8 幅图和 440991 对应唯一 Data Sheet 1.docx。两个旧空响应和新编号响应都单列，两个 DOI 都算回归。四次回放核对 XML 原 SM1、标题、文件名、原锚点、5 和 2 处正文回指、各一处定义和一处附件索引。地址各增长 24 和 22 字节，body.md 分别增长 144 和 66 字节。正文估算只受回指影响，16744→16774 和 19382→19393。核实全部 58 和 31 处对象区间、168 和 356 处章节区间的归属、次序和字节。原空响应仍为 discovery_incomplete，换用有来源证明的新接口返回后均验明一件，未下载二进制。原批 15 份旧包在改动前后的整条离线记录相同。
- **冻结后独立**　由 00450 的 B59 及 S3 选 2019.00492。10:39:04 取得 XML，10:41:45 取得同篇页，9 图一致指向 472925，10:41:46 正规接口单次命中一件。逐一核 13 正文节、105 引文含 96 DOI、4 项 FundRef、9 图、T1 和表注、SM1 的 5 个回指及定义和独立材料清单。初核误用活动 colspan，按既有未决表契约重新比对原 XML、IR、JSON 往返和交付 HTML。物理行宽 3/7/7/7/7/7/1，两个声明跨度 3 写入 `declared_colspan` 和 `data-source-colspan`，共 33 有值、6 明空、4 覆盖、6 缺失。39 个物理格未增删。另核 fclim.2022.933091 共 117 格，未声明跨度，第 3、10、13 行引起 18 个缺位。两篇保留 ragged_grid 和 table_column_mapping_unresolved，未推断缺列。没有因这次独立核对改生产规则。
- 目录累计 2 篇旧稿、18 篇新增，后者 7 篇设计、6 篇回归、5 篇独立。独立为 fenvs.2023.1142071、fenvs.2025.1524400、fpls.2013.00266、fmars.2018.00184、fmars.2019.00492。00450 参与编号核对转回归，原接口失败未重试。
- Golden 增 00227 四份来源和来源记录。按原 XML 和文章页核对 SM1、5 个回指、8 图与两表 204 格。XML 中 1 处邮箱和 HTML 对应 2 处改为保留示例域，HTML 另去 81 处站外分享等控件的查询，两份 JSON 原样，保留各阶段摘要。脱敏样本分别核正文估算 16747 和 16777。合入第 300 项前后其余 299 项逐项相等。并行 `PYTHONPATH=src .venv/bin/python -m pytest tests/unit/test_{frontiers_provider,supplementary,attachment_fidelity,source_audit}.py tests/golden/test_frontiers_provider.py tests/integration/test_{cli_reextract,attachment_delivery,fixture_provenance}.py -q` 通过 307 项和 2489 子项。全库新增 Golden 的前 34 篇、54 份来源在本轮全部对应到台账中的同篇摘要。

### 2026-12-31 10:59 UTC　Springer 扩展表的随文清单和重建一致性

- 同一缺口在 10.1038/s41561-026-02040-y 的 1 张、s44284-026-00503-2 的 3 张、s41558-025-02486-9 的 1 张、s41558-025-02539-z 和 s41561-022-00911-8 各 5 张成功结构表中也能复现。注册表 viewer_entry 已有对应页面 URL，正常交付的材料项带来源，原先重建仅保留了 figure_page_url。另核 s41561-026-01994-3 的三张位图表，须继续保留原文件绑定。
- 加强随文和独立失败用例，另用三条真实 CLI 构造分别检查传输失败、响应有存档但无可用表体、结构表成功。先确认第二类有原始响应，不应报缺快照。补正构造后 3 项均因状态或地址摘要实质差异失败，原 12 项通过。仅在 `cli/reextract.py` 对重发现的 Springer 无二进制扩展表恢复注册表中的查看页来源，查看失败记录同时携带材料的原来源，以现有清单关联失败。未改验收或重试。逐项核实 ID、题注、是否有表体、状态、URL 摘要及两个实际清单中的 UTF-8 切片，15 项通过。另并行运行 `PYTHONPATH=src .venv/bin/python -m pytest tests/integration/test_{attachment_delivery,cli_reextract,table_reference_delivery,supplementary,targeted_transfers}.py tests/unit/test_{asset_quality,cli_delivery}.py tests/golden/test_{springer_html_tables,nature_source_sections,source_object_contract}.py -q` 通过 311 项。
- 旧包第二次实际重建与读回共 413 篇，正文和章节索引的摘要逐份不变。6 份 supplementary.md 有变化。所有对象索引都带本次运行对应的文件目录及媒体 ID。另从 10:46 备份中只读取得修前 CLI 模块，核差异只在上述两处，使用既有 UUID 依赖在隔离目录按同一标识对照这 6 篇及 01994-3、00828-8。直接按主文入口、表页和旧文件对照新字节，15 处结构表及 1 处失败各增加 65 字节的来源链接。8 篇共 92 处清单切片、105 个媒体文件和 126 个对象，变化精确限于上述链接、来源摘要、随后的区间位移及 1 项 failed。原缺表篇仍报 table_body_missing 和 requested_snapshot_unavailable，退出 1，不再误报 artifact_semantics_mismatch。开发对照见 `desk-current/delta1.log`。
- 逐项对照 194 个原表链接的第二轮尚有 1 项未过。s41561-022-01111-0 的 `#table-1 > figure` 及 `/tables/1` 的 h1 都只有一次 Extended Data Table. 1。清单编号规范化为 Extended Data Table 1，实际正文题注又将源编号输出了一遍。417 份 Springer 主件中共 236 个相应表题，只有这一处含编号前的句点。与正常图片表、结构表和 SpringerLink 同层对照，只有题注去重未沿用编号识别中的标点规则。转回归，按此范围复核。本条不将第二轮的独立核查计作全通过。

### 2026-12-31 11:11 UTC　带点编号、同刊留出及 413 篇旧档终核

- 复核 417 主件、414 个不同 DOI，236 个表题中 Nature 普通表 99、常规扩展表 107、带点扩展表 1，SpringerLink 29。218 份真实子页的 h1 与主件题注相符。先以随文和独立表入口复现 `s41561-022-01111-0` 及 14 张对照表。原标签正则允许编号前加点，题名却只用规范标签字面值切分。现在只在题名首段完整匹配、编号与前缀核对一致时提取一次标签，保留异号、正文中提及的编号和行内内容。图表身份、子页及文件保持不变。3 个最小构造先红后绿。
- 11:02:15 冻结后由 s41561-026-02040-y 的 `#ref-CR10` 选同刊 **10.1038/s41561-018-0125-5**。11:03 UTC 仅按 direct_html 请求主响应和 `/tables/1`，均为 200，未下载媒体，第二候选未用。正常入口和离线重建经 IR 往返交付，26 位作者、11 个主文标题、28 段、9 式、63 引文、4 图、3 项材料均核实。`#Sec5` 表 1 的主件和独立页同题，3 行 12 格含左上显空、两处负号，表注 year 后上标 −1。4 个切片依次为 [29839,29898)、[30466,30570)、[30572,30870)、[30872,30939)。本篇独立验证同刊常规表。带点编号只有 105 的真实回归证据。
- Golden 在已有 nature13376 与 4 份表页的原件回放中核表题。另名 punctuation-variant 的构造只改主件和子页两处题注的点号，二者均由原文确定预期。并行 `PYTHONPATH=src .venv/bin/python -m pytest tests/unit/test_springer*.py tests/golden/test_{springer*,nature*}.py tests/golden/test_{reviewed_atypon_springer_content,science_springer_source_boundaries}.py tests/integration/test_{nature*,springer*}.py -q` 通过 253 项、15 个子项。
- 11:02:41–11:04:42 UTC 全体旧包再次重建并重读，413 篇均可读、旧档来源不变。独立核对 194 个表入口为正文结构表 92、扩展图表 86、扩展结构表 15、来源失败 1。以原文 `#Tab1`、子页 h1 和修前模块对照，105 在正文 52738 字节起去掉重复的 23 字节，完整保留其后 89 个字符。文件从 68166 到 68143 字节。85 处对象及 83 处章节区间的实际切片、偏移、对象表示均核实，其余 412 篇正文与章节索引摘要不变。正式旧档重建结果为身份、全文、文件、来源 413 篇齐备，整体 407 篇 complete、6 篇 degraded，409 次退出 0、4 次退出 1。00828-8 的 18 个材料入口有 14 份可复用文件，另有 4 张正文图，全文 22 个入口、18 份可复用文件。见本机 `desk-current/full3` 和 `punct-delta2.log`。

### 2026-12-31 11:20 UTC　arXiv 的原程序、表中图和署名边界

- 第九组两篇均已转回归。2401.03065v1 的 12 行未解析命令由同版署名和行内结构核为 6 人、6 个机构、6 个邮箱及 1 条明确声明。图内程序无号 14、编号 8，另有 64 个行内块。86 块 1,394 行，源码共 50,003 字节。18 对控制符有对应样式及位置，扣除 72 字节后正文程序为 49,931 字节。逐一核 17 块内的 33 个颜色范围，原控件与可见程序不符时保留可见版本。正常入口、往返、文件和离线重建的遗漏均已复核，见本地 `arxiv/verifynine5.log` 和 `code-reader/replay2.log`。LitRoot 保留文字、过滤颜色的限制仍在。
- 2409.02060v2 的 24 位作者、18 个单位、2 条联系说明按原树与同版署名核对。#abstract1.2 的 12 格、3 处跨行、4 个粗体和 5 个链接含分组图形。前两个 object 的 hf-logo.svg 和 github-logo.svg 由同版地址解析，分别增加 23 字节，均保留对应的请求任务。第三幅 PNG 原地址完整。本格和另外 39 处普通表中图片按原策略保留远程引用。#A4 的三组列表 13、7、28 幅小图及相邻正文逐项核对。未以任务存在证明文件已下载。
- 第十组于 10:46:25 UTC 冻结。10:46:38 由 2605.06665v1 的 #bib.bib49 取 2401.02385v2，发现遗漏转回归。一个姓名容器包含四人。仅在分行和同版名单全序一致时补齐后两名。保留两组机构与未具名联系信息，前两人的星号有明确贡献说明。两个同号注分别来自 #footnotex1、#footnote1，保留原位和关系。#p1 位于有条目的文献表和 #A1 之间，无锚，单列为文后段。另核 2503.07639v1 的实际回指及空书目构造，后者保留正文归属。3 图 7 表 38 行 222 格。#S3.T4 七处白色 0 在源格按字面保留，如 `00.00`、`01.83`，用途未明。见 `arxiv/verifyten9.log`、`checktenpaths2.log`。
- 10:46:41 由 2507.20534v2 的 #bib.bib68 首取 **2506.16395v2**，保留为独立论文，未参与规则设计。正常和离线入口按同版原文核对 12 人 12 单位、4 条作者注中 3 条明示联系及 1 条未能归属的标记、25 处着色、38 节含 5 个附录、48 条文献、3 式、7 图、3 表 53 行 376 格。见 `arxiv/holdout10.log`、`verifyten8.log`。证据只适用于该稿实际出现的结构。

### 2026-12-31 11:20 UTC　内嵌 SVG 的外部依赖与文件读回

- 10:58:41 UTC 冻结，10:58:59 由 2401.02385v2 的 #bib.bib21 取得 2404.06395v3，转回归。25 位作者末两人的星号原为普通文字，元数据、作者记录及选中值保留原字，阅读稿只转义一次，不推定贡献。#S6.T3、#S7.T4、#S7.T5 各有一条共享题注和两个独立网格。生产已正确，修测试中 6 处错误归属报告。另核 2504.06792v3、2512.13961v2 各有题注的网格，构造删除、换序和移归仍检出。全篇 75 节、81 引、173 式、10 表 13 网格 127 行 907 格，25 个图形入口含 4 幅 SVG、16 条路径。见 `arxiv/verifyeleven4.log`。
- 本地 `svg-inner/catalog1.log` 所列 38 篇去重原件含 78 幅 SVG。只有上述 #A6.F22.pic1 两个 foreignObject 中 40 个位置涉及 15 个不同的外部 PNG。修前 40 个位置均存在，脱离页面后地址均未解析且无诊断。仅在转存副本解析可核对的同版相对地址并脱敏，原文未改，新增请求 0。逐个核对 40 个目标、属性、文字、样式与图形几何。未取得图中外件字节，提取时给每幅受影响的图记一条来源，统一报告在 objects 记录 `unsupported_media`，目标为 `embedded_image`。内存事实不写入 IR，旧件不补造，独立附件的空发现结果不变。原样前后对照见 `trace1.log`、`trace2.log`，来源专项并行 247 项通过。
- 只读使用 10:33 与 11:00 已核验备份复现旧结果。分别从原 DOM 和预期落点计算文件字节与索引变化。2409.02060v2 两处相对地址共加 46 字节，后续 86 项的资产次序顺移 2。核对 282 个对象区间、120 个正文区间、116 个子树区间。2404.06395v3 的 SVG 数据地址增加 1,228 字节，作者元数据转义减少 4 字节，净增 1,224 字节。核对 106 个对象区间、77 个正文区间、74 个子树区间。两篇三个文件均无其他偏差。见 `svg-inner/check2.log`。
- 三篇分别只转存来源自带的 5、21 和 4 幅 SVG，未访问外图。修前 2006.11239v2、2605.06663v1、2404.06395v3 的 25、34、25 个入口全报缺。文件有原始数据地址、SHA256 和根 ID，原稿页面及片段位于表示的获取证据。生产交付和索引读回均漏用了该地址。补用既有字段，沿用论文版本与页内 ID 的身份判据。修后各仅报 20、13、21 个未落盘入口，30 幅原生图全部通过。无来源、错片段、另一篇同图号、同篇异版、改字节均失败。未更改文件格式或提供旧档升级通道。见 `arxiv/mediaevidence{1,2}.log`、两份 2006.11239v2 历史原件的 `mediagolden{1,2}.log` 和 `svg-inner/{delivery-red,readback-red,delivery2}.log`。交付、归档读回、图形及真实整篇专项合计 154 项并行通过。

### 2026-12-31 11:25 UTC　交付修正后的旧档复验和第十二组文后声明

- 11:19:18–11:20:37 UTC 再次用正式重建入口读回 381 份 Springer、16 份 Science、16 份 PNAS。与 11:02 启动的第三遍逐项按 Provider、序号和 DOI 对照，413 条均只有耗时和随本次输出目录变化的对象索引摘要不同。其余文件摘要、索引内各链接与文件核查、表页、原获取时刻、身份、报告和退出状态均一致。407 份 complete、6 份 degraded。见 `desk-current/full4.log`、`concordance4.log`。
- arXiv 于 11:19:03 UTC 冻结，依据 2404.06395v3 的 #bib.bib47 取得 **2402.14905v2** 的同版目录与 HTML，11:19:15–16 UTC。首轮留出在 #Sx1 有章节归属偏差，改列回归。该稿 #S5 之后为 Acknowledgment、Impact Statement、#bib、独立附录。2502.10341v3 则为 Impact Statement、Acknowledgments、#bib。2503.07639v1 只有 Impact Statement 在 #bib 之前。相关节均为 article 直属、无号、连续位于书目之前，且每节只有一个声明段。原来 5 节中只有复数的 Acknowledgments 归入文后。为这两种新增标题核对上述原树关系，另保留编号、嵌套、非尾段、无书目及其他标题反例。
- 11:23 UTC 先用本地取得的快照走正式离线入口。用 11:18 备份逐一重现三份模型的正文、对象及章节索引摘要。按每份原树紧邻 #bib 的兄弟、标题与段落独立核对，改后仅 `sections.json` 中 4 节的 kind 和 region 从 body 变为 back_matter，5 节的原文与所有区间、正文、对象和附件文件完全一致。原有两篇公式降级保留。见 `accept-decl1123.jsonl`、`svg-inner/end-origin2.log`、`end-compare1.log`。该对照只核实声明归属。

### 2026-12-31 11:37 UTC　署名块、题图与归档读回

- 2402.14905v2 再核 12 人 12 单位、66 节含 11 个附录、64 条书目、49 式、16 表 227 行 2,247 格和 7 图。12 条脚注来自 7 个原段，#footnote1 与 #footnote12 含同一个网址，后者另有句号。按节点和原段分别查位置及实际出现次数，两处均保留。#A10 的 12 组共 96 段按序核实。2605.06663v1、2507.07024v4 有另一种拼写的致谢。2006.11239v2 的 Broader Impact 仍属正文。见 `arxiv/verifytwelve4.log`、`checktwelvepaths2.log`。第十二组本家专项 219 项和 88 个子测试通过。
- 11:27:47 UTC 冻结，依 2507.08771v2 的 #bib.bib23 取同届 ICML 已知论文 **2401.15077v3**，11:27:58–11:28:00 UTC。#S6 后直达书目，没有上一组的文末声明。正式入口、独立核验器和离线重建起初均未报错。逐项看原件后发现题名无锚图、署名和首图归属缺口，转回归。11:28 的临时汇总 176 篇均取得全文并完成 index 档文件，129 篇内容验收通过、47 篇降级。该批中的留出标签为初始用途，最终表已扣除此稿。
- #g2 是 h1 的首个直属图形，替代文字是无题占位，没有任何锚指回，题名余文与同版目录及 citation_title 一致。旧索引将其登记为无显示区间的独立图。#p1 在摘要和关键词之后，四个姓名与同版名单完整相符，姓名上标 1、1、1、2，下一行 4 个标记各有独立机构。联系人地址与原作者卡中唯一的 mailto 逐字相符，角色无指名。不将该地址猜配给某位作者，保留两处原文、四位姓名与五条明示关系及项目链接。四位作者和四个机构均按原 ID 记录。#p1 自正文分出，归前置内容。
- #id1 仅含 #p2 中的单个 SVG object 和有题注无图的 #S0.F1。后者原编号与正文两处回指相符。图与题注各保留未移动的原始定位，合为一个有 `arxiv_html_object` 表示的图。0811.2625v2 图配普通段，2502.10341v3 是表格。另有无回指、冲突标记、不同名录等受控反例。见 `arxiv/cross13.log`、`thirteenunit{1,3}.log`、`verifythirteen1.log`。25 节含 2 附录、41 引、133 数学节点、8 表 63 行 428 格和 9 幅图，另核算法 13 行的 17 个数学节点和 7 个字面颜色名称。2506.16395v2 独立稿复核见 `verifyten10.log`。
- 用上次备份重现 11:28 三个原文件摘要，直接按正文 DOM、同版摘要及所属链接另查。正文 60,644 → 60,646 字节，唯一差异为图片替代文字从 Figure 变为 Figure 1。章节索引 26 → 27 个区间组。前置署名占 [1861,2275)，首图 [2275,2340)、题注 [2342,3051)、两处回指 [9678,9724) 和 [23910,23956)。核对新节、顺延的节序与父 ID 及独立的文献区。其余 16 个对象各自身份不变，56 个出现位置的实际字节相同，未请求图形文件。见 `svg-inner/origin-thirteen1.log`、`control13-3.log`。
- **共享读回**　首个临时试验只写入暂存文件，缺最终 diagnostics 中的 fidelity，未作通过依据。改用 `published_reading`、正式 manifest 写入、`load_manifest`、`asset_checks`。2006.11239v2、2605.06663v1、2404.06395v3 按原 SVG ID 逐一对应 5、21、4 份物理文件。仅在索引副本中，各改一幅的稿件地址、片段或删去来源共九次，均只判该幅损坏。外图没有取件，前述 embedded_image 如实降级。文件合同试验区分保留旧文件证明而改动来源或字节时的 corrupt，和重新交付后缺可信证明的 unverified。见 `svg-inner/readreal2.log`、`read-contract3.log`，相关集成 10 项通过。另行并行验证 7 个历史资产模块与 `test_frozen_delivery.py`，310 项通过，3 条解析器告警，见 `asset-checks1131.log`。

### 2026-12-31 11:45 UTC　同一论文的取图入口、登记与复用契约

- 27 篇新 arXiv 主件复验。只有 2401.15077v3 的上述章节、对象及相关交付数据改变，另 26 篇各字段一致。生产保留 10 篇公式降级和 1 篇外图依赖，独立核验定位到 75 项公式和 1 项外图依赖。见 `accept-thirteen.jsonl` 和 `compare-thirteen.log`。
- 2401.15077v3 另经独立取图入口以及模拟摘要页故障，均出现 128 字符的题名与无显示位置的图标。2409.02060v2、2507.20534v2 也有同类差异。三篇原件各有文章外的 `#infobox > #watermark-tr`，明确的版本与既有元数据、规范 HTML 地址一致，`head > title` 与去掉占位图后的 h1 完整相符。无目录时仅用上述信息判定题名图标，复用本家的版本校验，不猜署名或覆盖目录冲突。两种非标准路径与正常入口共九次，题名分别稳定为 67、46、34 字符，三篇图形候选分别为 9、137、18，逐项检验无图标残留。2401.15077v3 的 4 份作者及机构结构记录依赖同版摘要，无目录时不能建立。2409.02060v2 的合并署名也需要同版名单才能分开。见 `arxiv/badgeroutes1.log`、`checkbadge2.log`、`thirteenunit{4,6}.log`。有独立指回、错版、无水印、不符题名等变体只核边界。
- 逐项对照 `test_frozen_delivery.py` 中 5 个依赖旧原型的 F15/F16 用例。7 个现用场景区分测试端的模板执行与四类来源比较、生产端的来源证据与交付验证。生产查来源、路由、快照、制品和请求是否相符。独立测试仍核漏跑、漏比较、错名、错版本、错误父子资源及失去来源证据的构造。另核证据写入顺序、不实通过报告、重评、lookup、续跑及历史回退。生产模块没有 G1–G6、deep_scope、模板名单或逐项分数依赖。旧已发布 v6 schema 未改为新契约。
- 对照实际编码器、读取器及 CLI 把当前文档中的对象索引标为 v2，按每个出现位置的 artifact 读正文或附件文件。v10 已发布行为仍单独记录。清单和 Skill 说明专项 38 项、8 个子测试通过。此前 integration 的一项 zsh 环境跳过，用现存 Ubuntu 缓存中两份与 apt 元数据 SHA256 相符的包，在独立目录解包。通过 Linux zsh 5.9 的脚本加载测试，无系统安装或安装器改动，不能替代原生 macOS 证据。

### 2026-12-31 11:49 UTC　LaTeXML 编号与共享公式读取器

- 本家先核 58 个不同 SHA256、40 个 DOI 的正常和离线输入。历史 31 份含 13 份已登记版本、13 份同版另一批 HTTP 实体和 5 份早期复用件。27 个新增 DOI 中 4 篇设计、22 篇回归、1 篇独立。报告中 16 个 DOI 的 24 份原文仍有公式降级，独立核验按节点共 603 项。另有一处 SVG 外部依赖。58 份重建一致，交付与暂存无新增问题，见 `arxiv/full13b.log` 和 `compare13b.log`。本家已删除无调用的类名判断及无消费者的旧清单选择器，保留实际读取路径。
- 重复规则的去留单独查证，排除留出稿。57 份 arXiv 设计及回归原件中，27 个 DOI、42 份原件有 1,248 个 `ltx_tag_equation` 编号。1,247 个在原生表格的编号格，另一个属于 2402.14813v3 的 #footnote1 内 span#S2.E6，原式与 (2.6) 都在脚注区间 [16410,16975) 各一次。其余来源的 1,534 个历史或开发文件路径中未出现这个标记。
- 从真实入口经离线重提取，跟踪 37,338 次共享 `rich_text._math`，无一次以该标记的祖先为输入。本家 `arxiv_equation` 仍处理公式表行、同格混排与编号，脚注仍随原段读取。共享层移除该选择器，保留原来通用的公式标号、已确认节点的字形及公式语法，测试端仍独立查原式号。改前、改后及本家全组回放三方逐件核对 126 份正文、章节与对象文件的摘要，生产、交付和独立核验问题相同。位置及原式均单独复核，见 `ltx-slot/inputs2.log`、`before.jsonl`、`after.jsonl`、`compare.log` 及 `footnote{1,2}.log`。并行 `PYTHONPATH=src .venv/bin/python -m pytest tests/unit/test_arxiv_graphic_nodes.py tests/integration/test_arxiv_layout_delivery.py tests/unit/test_source_fidelity.py tests/unit/test_source_tex.py -q`，160 项通过。

### 2026-12-31 11:52 UTC　按用户要求暂停

- 11:49:34 UTC 冻结后，按 2507.08771v2 的 #bib.bib2 取 2401.10774v3 与同版摘要。浏览器已释放。该稿由留出转回归。#S4 后 #Sx1 致谢含 5 项，#Sx2 影响声明含引言及两个无号小节，各有 3 项。当前四节误属正文，原列表共 11 条文字完整。#id3 在关键词与 #S1 之间，外内同为 †，目前重复呈现标记及控件前缀，原文 Equal contribution 没有明确人员对应。#S3.T1.m2 的公式转换降级需保留。原样回放和定位见本地 `arxiv/holdout14.log`、`arxiv/model14c.log`、`svg-inner/control14-1.log`。上述新边界尚未完成实现和交付复核。
- 暂停时按 22 家 24 路去重，历史 600 篇、新增 177 篇，合计 777 篇。18 条路线有 38 篇独立核对证据。新增 Golden 34 篇、54 份来源文件，未使用留出稿。明细暂存于 `failures/provider-20261231/acquisition-end.tsv`、`report-end.md` 和 `crosstab2.log`。上文各次专项与阶段验证仅适用于对应工作树。最终台账、全量重放和最终完整并行 unit、integration、golden 尚未完成，中断项未计通过。未提交、推送、触发 CI 或发布。

### 2026-12-31 13:45 UTC　接续收尾：arXiv 第十四组回归、全库终验与公开台账

- **arXiv 第十四组回归（`2401.10774v3`）**　在 `_arxiv_html._terminal_declaration` 识别紧邻书目的无编号一级声明章（单段引言，或单段引言加无编号声明小节 `section.ltx_subsection` 的段落/无序列表），有号章节、有号子节、含表浮动体及非文末章节保持 `body`。`#Sx1`（Acknowledgements，5 个无序列表项）、`#Sx2`（Impact Statement）及其下属 `#Sx2.SSx1`、`#Sx2.SSx2`（各 3 个无序列表项）共 4 节均归入 `back_matter`，两个子节 `parent_id` 仍指向 `#Sx2`，11 个列表项文字与顺序不变。在 `_arxiv_authors._normalize_official_html_latexml_notes` 将 `article.ltx_document > .ltx_keywords + span.ltx_note.ltx_role_affiliationnotice` 纳入既有独立前置说明路径，去除内层重复 `†` 与控件前缀 `affiliationnotice:`，原位保留单个 `<sup>†</sup> Equal contribution`（`Notes` 节，`back_matter`，`source_selector="#id3"`），不推断个人归属。原 `#S3.T1.m2` 公式转换降级保留。对照暂停前 `qcOKQC2A` 快照，`body.md` 从 99,873 变为 99,851 字节（精确减少 22 字节），偏移 517 之后的 38 个对象、104 处出现位置均精确平移 −22 字节且切片逐字节一致；正常、模拟摘要 503 与独立取图三条路径输出一致。59 份（历史 31 + 新增 28，共 41 个 DOI）原件与离线重建回放全部通过，前 58 份的 `body.md`、`sections.json`、`objects.json` 摘要与此前 `full13b.log` 完全相等，独立留出稿 `2506.16395v2` 复验无差异。
- **历史 Golden 预期逐项复核**　除上文已记录的 13 份历史预期更新外，首轮完整 `tests/golden` 检出 14 份既有 `extracted.md` 尚未同步前序已验证的原件规则：（1）13 篇 PNAS（`10.1073/pnas.*`）由本家书目同条 `.core-xlink-google-scholar` 明示字段补齐 34 条 `10.1073/pnas.*` 公网 DOI 链接（与 `pnas/citation-verified.tsv` 的原始 DOM 节点路径及字节位置逐条一致），其中 `10.1073/pnas.2309123120` 另含表格内 10 处 `Δ<em>T</em>` 词内斜体边界保持；（2）Oxford Academic `10.1093/bioinformatics/btaa823` 的 Table 3、Table 4 表头末两列 `<th>Δ<em>N</em>(0/1)` 共 4 处词内斜体边界保持为 `Δ<em>N</em>(0)`、`Δ<em>N</em>(1)` 及相应列宽对齐和 `token_estimate`（16,991 → 17,029）。对照开工快照与原始 HTML 独立核验无其他字符差异后同步该 14 份 `extracted.md`。
- **22 家 Provider、24 条 HTML/XML 路线汇总**　公开安全采集台账见 [v11-acquisition.tsv](v11-acquisition.tsv)（319 条记录：新增主件 177、从件 110、公开字段派生 5、未取全记录 27；全部去除本地路径与非公开参数）。全库按路线小计原有 617、新增 177、合计 794；按 DOI 去重原有 600、新增 177、合计 777 个 DOI；18 条路线取得 38 篇未参与规则设计的独立留出核对证据；新增固化 34 篇 Golden（54 份经安全脱敏与 provenance 校验的来源文件），与独立留出集合零重叠。

| Provider | 路线 | 原有 | 新增 | 合计 | 另取 | 派生 | 未取全 | 独立 | 新 Golden | 核对范围与限制 |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|
| springer | direct_html | 408 | 7 | 415 | 27 | 0 | 0 | 3 | 1 | 两套正文、表页与材料。历史 #94 的 18 个材料入口仅 14 份旧文件可复用，缺件不以新件代补。 |
| elsevier | xml_api | 15 | 9 | 24 | 0 | 0 | 0 | 1 | 1 | 按 XML 锚点及内嵌层级核附录、列表、公式和书目。配对关系来自 15 对旧原件。 |
| elsevier | browser_html | 15 | 2 | 17 | 0 | 0 | 1 | 1 | 0 | 按 DOM 核直属段、图表、式与书目。正文许可的同栏判定仅有回归证据。 |
| science | browser_html | 30 | 1 | 31 | 0 | 0 | 1 | 1 | 0 | 署名、摘要、正文、图与补充说明。折叠表行和多层表头由历史稿证明。 |
| pnas | browser_html | 29 | 0 | 29 | 0 | 0 | 5 | 0 | 0 | 仅回归。八列单位、书目、影片及补件。5 次未在受管预算内就绪。 |
| plos | xml | 8 | 10 | 18 | 0 | 0 | 0 | 3 | 4 | 双表示表、摘要层次、作者及材料。独立浮动组与同表多表体无本家实件。 |
| copernicus | xml | 8 | 11 | 19 | 3 | 0 | 0 | 4 | 3 | 章节、引文、同号表、附录与附件。未见多 tgroup 或多 tbody 的真实组合。 |
| frontiers | xml | 2 | 18 | 20 | 23 | 0 | 1 | 5 | 3 | 无节直属段、文后声明、作者及表格。接口缺件、未决关联按实际结果保留。 |
| oxfordacademic | direct_html | 7 | 5 | 12 | 0 | 0 | 0 | 2 | 1 | 署名卡、ORCID、引用别名及材料。两篇留出无表，表体与表注由回归核实。 |
| aip | browser_html | 3 | 10 | 13 | 0 | 0 | 0 | 1 | 2 | 图窗、署名及链接。复杂表、附录和视频仅回归，两个无址播放器保留损失。 |
| acs | browser_html | 4 | 7 | 11 | 3 | 0 | 1 | 2 | 2 | 图文摘要、格内结构、公式与 SI 提及。一次拒存未计主件。 |
| royalsocietypublishing | browser_html | 7 | 8 | 15 | 0 | 0 | 0 | 3 | 2 | 单元格 GIF、表注、Box 与附录。声明后的父节续段有原档定位。 |
| rsc | browser_html | 4 | 10 | 14 | 0 | 0 | 5 | 1 | 1 | 署名、注、图组、书目及材料。位图公式仍降级，未就绪片段不计全文。 |
| annualreviews | browser_html | 5 | 12 | 17 | 0 | 0 | 0 | 3 | 3 | 核对深层编号、空标题、作者与机构、关键词、图表位置。勘误卡、无星号归属的贡献和材料入口仅回归。 |
| wiley | browser_html | 13 | 0 | 13 | 0 | 0 | 3 | 0 | 0 | 仅回归。作者卡、双语摘要、图注公式与补件。3 次受管预算超时。 |
| mdpi | browser_html | 9 | 8 | 17 | 0 | 3 | 0 | 1 | 0 | 核对延迟公式、表内式和交付。4 份历史快照缺少当时的公开状态，未回填。 |
| tandf | browser_html | 6 | 0 | 6 | 0 | 0 | 1 | 0 | 0 | 仅回归。查看器、图表、CSV 控件与补件。无原始 CSV 响应，遇拒绝后停止。 |
| arxiv | browser_html | 13 | 28 | 41 | 28 | 0 | 0 | 1 | 2 | 署名、代码、公式、表格与外图。依赖外图的 SVG 保留缺件诊断。程序颜色在 LitRoot 中被过滤。 |
| ieee | rest_html | 8 | 0 | 8 | 0 | 0 | 1 | 0 | 0 | 仅回归。正文、分页书目及多媒体接口。官方落地页触发验证，已停止。 |
| ieee | browser_html | 2 | 0 | 2 | 0 | 0 | 0 | 0 | 0 | 仅回归。两份就绪 DOM 与已有书目核对，异次响应只证明组合行为。 |
| ams | browser_html | 13 | 8 | 21 | 0 | 2 | 0 | 3 | 0 | 核对 MathML、预览及原生位图。4 篇历史稿 71 个残帧仅保留降级文字。 |
| iop | browser_html | 4 | 11 | 15 | 7 | 0 | 0 | 2 | 2 | 声明、引文、图表与材料。两份旧稿缺材料索引，缩进算法等只有回归证据。 |
| cambridge | browser_html | 2 | 3 | 5 | 1 | 0 | 8 | 0 | 2 | 仅回归。公式与同次主响应、作者卡、图窗和材料。未取得就绪的留出主件。 |
| innovation | official_html | 2 | 9 | 11 | 18 | 0 | 0 | 1 | 5 | 同次落地页与响应、双表、文末列表、通讯关系。无地址的文件说明保留未决。 |
| 路线小计 | 24 | 617 | 177 | 794 | 110 | 5 | 27 | 38 | 34 | 同篇多路分别计入 |

- **全量离线核验与完整并行测试结果**
  - 177 篇新增主件断网重放（`accept-final.jsonl`）：177 篇均解析身份、取得全文并生成完整阅读与索引文件（累计 7,565 节、7,808 个区间组、15,180 条书目、4,751 个对象、13,404 处出现区间），内容保真通过 129 篇、保留已知损失降级 48 篇；相对 `accept-thirteen`（27 篇）零差异，相对 `accept-sub1150` 仅 `2401.10774v3` 为本次预期修正。584 份历史 HTML 的 2,551 个附件控件位置和目标一致。413 篇 Desk 旧档经 `reextract` 离线重建均可读回（407 篇 complete、6 篇保留历史损失 degraded）。
  - 静态与契约检查：`ruff check src tests scripts`、`ruff format --check src tests scripts`、`mypy src/paper_fetch`（425 个生产模块）、`scripts/sync_version.py --check`（10.0.0）与 `scripts/validate_macos_adaptation.py` 全部通过。
  - 默认并行完整测试套件（均未使用 `-n 0`）：
    - `tests/unit`：**4,850 passed, 454 subtests passed**（0 failed, 0 skipped）
    - `tests/integration`（含 LitRoot 阅读器及经 apt SHA-256 核实的本地解包 Linux zsh 5.9）：**993 passed, 2,557 subtests passed**（0 failed, 0 skipped）
    - `tests/golden`（含 LitRoot 阅读器）：**5,211 passed, 50,129 subtests passed**（0 failed, 0 skipped）
  - 未更改发布版本号，未修改 PDF 转换结果，未提交、未推送、未触发 CI、未发布。

## 2027-01-01 提取修订 54

[本次重采、独立验证及离线交付对照](v11-revision54.md)单独记录本轮结论。以上修订 53 的原件、失败记录和验收统计保持不变。

## 2027-01-01 提取修订 55

[路线覆盖、原件重采与逐项核验](v11-revision55.md)分别记录原件回放、实际文件验收和历史快照重建结果。修订 54 的台账保留原值。

## 2027-01-01 提取修订 56

[各正文路线的原件与交付核对](v11-revision56.md)记录原有 264 份输入、新增 536 份输入和 Desk 的 413 份历史记录。各组按原请求分别统计。

## 2027-01-01 提取修订 57

[arXiv 与 Oxford 的定向回放](v11-revision57.md)记录 119 份输入的核对范围、独立验证和未决项。修订 56 的留出稿一旦用于定位本轮问题，就只计作回归证据。

## 2027-01-01 提取修订 58

[本轮原件、交付与留出验证](v11-revision58.md)列出历史输入、补采结果、模型与正文变化以及仍缺证据的范围。各轮历史判定保留原值。

## 2027-01-01 提取修订 59

[列表和来源核对](v11-revision59.md)记录列表交付变化、独立核验修正、专项回放和本机与 Desk 受管浏览器取件情况。

## 2027-01-02 提取修订 60

[最终核验报告](v11-revision60.md)记录三份 ScienceDirect 安全原件、七篇更新关系、XML 多面板图修复、959 份输入的逐路线回放和 413 份 Desk 只读重建。来源和交付提示按原件位置、模型与交付范围逐项登记。
