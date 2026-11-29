# 2026-11-29 主原件提取审阅

本批登记了 20 个出版社的 193 份主原件，包括 148 份 HTML、33 份 XML 和 12 份 PDF。逐篇以 manifest 的 `baseline_input.path` 对照同条样本的 `assets["extracted.md"]`。采集路径、UTC 时间和 SHA-256 可在各篇 `acquisition/provenance.json` 复核。Oxford Academic 的 `10.1093/mind/lxxxix.354.263` 继续使用原有付费墙回放和历史全文。 [样本清单](tests/fixtures/golden_criteria/manifest.json)

## 已修复

- **MDPI 按钮内图件。** 九篇原件在 `#article-contents .html-fig-wrap button.html-media-button img` 下有 102 张独立内联图。通用按钮清理曾整节点删除它们。归一化现在先保留图像节点，再按已有图号去重、图注和原图 URL 规则渲染。 [生产代码](src/paper_fetch/providers/_mdpi_dom.py) · [新旧模板回放](tests/golden/test_mdpi_provider.py)
- **MDPI 外置表。** 六篇原件将 38 张 `.html-table_show` 放在正文容器之外。归一化现在按正文包装器 ID 和其精确片段链接匹配表对象，再交给现有渲染器。外置表分布为 `en16186655` 12 张、`membranes15030093` 4 张、`su12072826` 3 张、`math11030657` 10 张、`w15040758` 1 张、`s23010001` 8 张。图注、单元格和脚注以原件为证据。 [对象断言](tests/golden/test_golden_corpus.py) · [MDPI 回放](tests/golden/test_mdpi_provider.py)
- **Springer 提前预览。** `10.1038/s41467-026-79394-9` 的落地页包含提前预览通知、摘要、致谢、资助和声明。旧判定把这些文末段落当成正文，使客户端以 `direct_html` 返回仅摘要。修正后，落地页进入 `direct_pdf`，交付同 DOI 的 27 页官网预览 PDF。`10.1038/s41586-026-11124-z`、`10.1038/s41419-026-09210-1` 和 `10.1186/s40359-026-04991-8` 的正式 HTML 均通过客户端离线 `direct_html` 全文回放。两篇 Nature 系列样本的题名已按正式 HTML 登记，消除了历史题名串用造成的重复空标题。 [生产代码](src/paper_fetch/providers/_springer_dom.py#L89) · [正式版及预览回放](tests/golden/test_completed_fulltext_baselines.py)

## 本轮修复结果

| 来源 | 已核对的提取结果 |
|---|---|
| arXiv、IOP | `2605.06666v1` 的图 1–4 与无标题正文位于摘要和 Methods 之间。IOP 的 `ae1dfc`、`ab7d02`、`ac3460`、`aa9f73` 分别得到 22、27、44、70 条非空书目；`ac3460` 由 30 跳至 32，`ae1dfc` 保留了 10 的 −8 次方。 |
| MDPI | 七个新模板中的 534 个延迟公式均可按当篇内容和 DOM 位置找到 MathML。式（1）、编号及后续随机误差和非负误差两个行内表达式均已恢复。书目保留 DOI，清除了 Scilit 检索入口。 |
| AIP、IEEE | AIP 的 `1.39658` 进入同篇官方 PDF 回退，`5.0129134` 的 HTML 题名保留 K 的电荷上标。IEEE 保留了 Remark 等显式四级标题，PDF 以完整 DOI 验收。 |
| Springer、Nature、Science、Wiley | 致谢、资助、贡献和利益声明按原章节保留，Springer Classic 保留 NWO 资助。独立表页不可读时，表位保留原题注及官方链接。Science 恢复两则带日期的勘误和当篇作者接受稿许可。Wiley 在式（8）与式（9）之间保留推导段。 |
| Elsevier、PLOS、Frontiers、Copernicus | Elsevier 两条来源均保留题名中的斜体和各自的英、西文摘要。PLOS 简单列表保留手工编号与勾号。JATS 书目按作者节点分隔，Copernicus 按可见引文生成书目。 |
| Annual Reviews、ACS、Oxford、RSC | 两篇综述各保留一个致谢标题，并保留书目中的行内强调。ACS、Oxford 和 RSC 的已知对象链接指向同版原件中可核验的书目、公式、图表或脚注。ACS 新旧题名分别按对应原件验收。 |
| 共享渲染 | Oxford 的 `btaa823` 和 Taylor & Francis 的 `17538947.2022.2137254` 分别补回 40 和 58 个 DOI。完整和限额书目均保留已展示条目的 DOI，识别原文中已有的编码和转义形式。补充附件按来源和本地文件匹配，原说明下的链接可直接打开下载文件。Frontiers 共享入口下仍按文件名列出六项。 |

PNAS 同一篇评论的两份原件分别得到 21 条和 22 条书目。AMS 附录中的伪代码及标题层级、Royal Society 的物种名斜体及 58 条书目用作保真对照。提取修订号已更新至 19。[原件回放断言](tests/golden/test_november_extraction_audit.py) · [新旧书目断言](tests/golden/test_reacquired_source_inputs.py)

## 修复前的复现记录

以下行号和输出描述对应修复前的产物。

### Springer Nature 的正式版遗漏致谢与资助

- `10.1038/s41586-026-11124-z` 原件 `section[data-title="Acknowledgements"]` 和 `section[data-title="Funding"]`。Markdown 在第 222、226 行保留数据和代码声明，第 300 行进入补充材料，省略了两节。 [原件](tests/fixtures/golden_criteria/10.1038_s41586-026-11124-z/acquisition/primary-refresh-2026-11-29/original.html#L1474) · [Markdown](tests/fixtures/golden_criteria/10.1038_s41586-026-11124-z/extracted.md#L222)
- `10.1038/s41419-026-09210-1` 原件同样含两节。Markdown 第 208–212 行从数据声明进入补充材料。 [原件](tests/fixtures/golden_criteria/10.1038_s41419-026-09210-1/acquisition/primary-refresh-2026-11-29/original.html#L1186) · [Markdown](tests/fixtures/golden_criteria/10.1038_s41419-026-09210-1/extracted.md#L208)

另有 14 篇复现同一机制。其原件定位均为 `section[data-title="Acknowledgements"]`：`10.1038/nature12915`、`10.1038/nature13376`、`10.1038/s43247-024-01295-w`、`10.1038/s41467-022-30729-2`、`10.1038/s41558-022-01584-2`、`10.1038/s41561-022-00912-7`、`10.1038/s41561-022-00974-7`、`10.1038/s41612-021-00218-2`、`10.1038/s43247-024-01270-5`、`10.1038/s43247-024-01885-8`、`10.1038/s41467-022-32108-3`、`10.1038/s42003-021-02908-2`、`10.1038/s41522-026-01027-2`、`10.1038/s41467-019-11472-7`。其中 `10.1038/s41612-021-00218-2` 还遗漏 Funding。

Nature 渲染路径调用 `_render_scientific_back_matter_sections(..., availability_only=True)`，因此只从主内容之外补入 availability 类声明。 [触发代码](src/paper_fetch/providers/html_springer_nature.py#L554) · [过滤条件](src/paper_fetch/providers/html_springer_nature.py#L277)

### Science 漏掉出版者勘误

- `10.1126/science.adp0212` 的 `section#backmatter #ppv-message` 记录地图更新。Markdown 第 110–124 行从致谢到补充材料，缺该通知。 [原件](tests/fixtures/golden_criteria/10.1126_science.adp0212/acquisition/primary-refresh-2026-11-29/original.html#L2335) · [Markdown](tests/fixtures/golden_criteria/10.1126_science.adp0212/extracted.md#L110)
- `10.1126/science.abp8622` 的同结构记录资助方补充。Markdown 第 175–189 行从致谢到补充材料，缺该通知。 [原件](tests/fixtures/golden_criteria/10.1126_science.abp8622/acquisition/primary-refresh-2026-11-29/original.html) · [Markdown](tests/fixtures/golden_criteria/10.1126_science.abp8622/extracted.md#L175)

正文候选范围定位到 `#bodymatter`。Science 的全页后处理补入引文与补充材料，勘误所在的兄弟容器没有合并入口。 [正文选择器](src/paper_fetch/extraction/html/provider_rules.py#L92) · [全页后处理](src/paper_fetch/providers/_science_html.py#L720)

### IEEE PDF 身份匹配提前走入 arXiv 分支

`10.1109/MPER.1985.5526567` 和 `10.1109/PGEC.1967.264619` 的 PDF 元数据含完整 DOI，分别为 1 页和 4 页。现有诊断把 DOI 末段识别为 `1985.55265` 和 `1967.26461`，以 `method=arxiv_id` 返回匹配。把后一 DOI 的末位改成 `8` 后仍可复现匹配。相同的数字前缀使身份比较在到达完整 DOI 分支前返回。两份当前原件均以 PDF 元数据中的完整 DOI 单独核对，转换正文逐字透传。 [IEEE 回放来源](tests/fixtures/golden_criteria/manifest.json) · [识别代码](src/paper_fetch/publisher_identity.py#L444) · [匹配分支](src/paper_fetch/publisher_identity.py#L484)

### Springer 独立表页降级时丢失原件已有的题注和链接

`10.1186/s40359-026-04991-8` 的正式主 HTML 提供 `/tables/1` 至 `/tables/3`，表结构在独立页面。主 HTML 的 `figure#Tab1`、`#Tab2` 和 `#Tab3` 含原始题注和表页链接。Markdown 第 62、68、74 行只显示表号及回退提示。获取子页失败时，`_render_table_page_markdown` 只把表号传给占位器。独立页未收入本次原件，表格单元格及脚注在现有来源中无法核对。 [原件](tests/fixtures/golden_criteria/10.1186_s40359-026-04991-8/acquisition/primary-refresh-2026-11-29/original.html) · [Markdown](tests/fixtures/golden_criteria/10.1186_s40359-026-04991-8/extracted.md#L62) · [表页降级分支](src/paper_fetch/providers/springer.py#L935)

### Springer Nature 重复补充材料入口

- `10.1038/s41561-022-00974-7` 原件 `section[data-title="Supplementary information"] #MOESM1` 有一个补充 PDF 入口。Markdown 第 170 和 214 行两次输出同 URL。相同机制见 `10.1038/s41561-022-00912-7`、`10.1038/s41558-022-01584-2` 和 `10.1038/s41586-026-11124-z`。正文渲染先写入链接，结构化补充材料交付再追加一次。 [Markdown](tests/fixtures/golden_criteria/10.1038_s41561-022-00974-7/extracted.md#L170) · [正文外附录渲染](src/paper_fetch/providers/html_springer_nature.py#L296)

### AIP 把仅摘要的落地页判为全文

`10.1063/1.39658` 的 `.article-body` 含正常摘要，以及站点的仅 PDF 提示和版权文字。Markdown 第 7–8 行将文献标记为全文，第 18–28 行又把 Available 状态、主题订阅链接、PDF 提示和版权作为正文。AIP 的 DOM 清理保留这些文本，共享浏览器 Markdown 流程随后补出 Main Text，将包含该节的内容交给 HTML 可用性判定。实际选中 `div.page-column-wrap.article-browse_content`。诊断的正文段落数和连续正文字符数均为 0，但仍因 `explicit_body_container` 判为 `body_sufficient`。此样本保留本次误判的复现证据。 [原件](tests/fixtures/golden_criteria/10.1063_1.39658/acquisition/primary-refresh-2026-11-29/original.html#L7132) · [Markdown](tests/fixtures/golden_criteria/10.1063_1.39658/extracted.md#L7) · [AIP DOM](src/paper_fetch/providers/_aip_html.py#L152) · [可用性调用](src/paper_fetch/providers/atypon_browser_workflow/markdown.py#L169)

### Annual Reviews 重复致谢标题

`10.1146/annurev-med-120811-171056` 和 `10.1146/annurev-environ-102511-084654` 的 DOM 用 `.sectionDivider .tl-main-part` 和 `.tl-lowest-section` 两层标签表示同一个 Acknowledgments。归一化分别将它们提升为 H2 和 H3。Markdown 第 199/201 行与第 257/259 行因此各出现两次同名标题。 [医学样本](tests/fixtures/golden_criteria/10.1146_annurev-med-120811-171056/extracted.md#L199) · [环境样本](tests/fixtures/golden_criteria/10.1146_annurev-environ-102511-084654/extracted.md#L257) · [标题处理](src/paper_fetch/providers/_annualreviews_html.py#L284)

### Science 研究特定许可声明被当成通用许可文案

`10.1126/science.ady3136` 原件的 `#acknowledgments #sec-13` 将作者接受稿的 CC BY 许可条件与本研究的资助者关联。Markdown 第 224–240 行保留致谢、资助、贡献、利益冲突和数据声明，缺少这项研究特定许可。共享 ancillary 标题表和 Atypon 文案规则将其标题 `License information` 作为通用站点标签处理。 [原件](tests/fixtures/golden_criteria/10.1126_science.ady3136/acquisition/primary-refresh-2026-11-29/original.html#L1580) · [Markdown](tests/fixtures/golden_criteria/10.1126_science.ady3136/extracted.md#L224) · [共享标签](src/paper_fetch/extraction/html/semantics.py#L188) · [Atypon 规则](src/paper_fetch/providers/atypon_browser_workflow/profile.py#L84)

### Springer Classic 的许可清理误删同容器资助正文

`10.1007/s10584-011-0143-4` 的 `#Ack1-content` 在 Open Access 小标题之前含资助段和编号。Markdown 第 234–245 行从结论进入参考文献，缺整个致谢。清理函数取同一 div 的直接子标题 Open Access 并删除整个容器，把相邻研究内容一并删除。 [原件](tests/fixtures/golden_criteria/10.1007_s10584-011-0143-4/acquisition/primary-refresh-2026-11-29/original.html#L1394) · [Markdown](tests/fixtures/golden_criteria/10.1007_s10584-011-0143-4/extracted.md#L234) · [清理代码](src/paper_fetch/providers/html_springer_nature.py#L231)

### IOP 科学计数法的指数被压平

`10.1088/1681-7575/ae1dfc` 的 Introduction 使用 `.inline-eqn .tex mjx-assistive-mml math` 下的 `msup` 表示以 10 为底、−8 为指数，公式图的 alt 也带指数。Markdown 第 20 行输出 `$5.7⋅10−8$`，把指数移到了基线上。TeX 候选选择把包含 MathJax 子树的 `.tex` 当作源码节点，后续 `get_text()` 将 MathML 层级压平成字符序列。 [原件](tests/fixtures/golden_criteria/10.1088_1681-7575_ae1dfc/acquisition/primary-refresh-2026-11-29/original.html) · [Markdown](tests/fixtures/golden_criteria/10.1088_1681-7575_ae1dfc/extracted.md#L20) · [TeX 候选处理](src/paper_fetch/extraction/markdown_render/formulas.py#L174)

### IEEE 显式四级声明标题与父小节平级

`10.1109/TCOMM.2024.3395332` 的 `h4.statement.remark.run-in` 标明 Remark 2。Markdown 第 299 行将其渲染为三级标题，与第 249 行的父小节平级。IEEE 调用共享渲染时沿用容器递归层级，同行容器中的显式 H4 优先级丢失。 [原件](tests/fixtures/golden_criteria/10.1109_TCOMM.2024.3395332/original.html) · [Markdown](tests/fixtures/golden_criteria/10.1109_TCOMM.2024.3395332/extracted.md#L299) · [IEEE 调用](src/paper_fetch/providers/_ieee_html.py#L448) · [共享渲染](src/paper_fetch/providers/_html_section_markdown.py#L315)

### 仅在结构化字段中的参考文献 DOI 未进入 Markdown

`10.1093/bioinformatics/btaa823` 原件首条 `.ref-list .ref` 的 Crossref 入口提供 `10.1371/journal.pcbi.1004630`，Markdown 第 246 行仅有文献文本。`10.1093/bioinformatics/btaa161` 第 2 项、`10.1093/bioinformatics/btaa153` 第 1 项和 `10.1109/ACCESS.2024.3352924` 第 1 项同样复现。提取阶段填充书目原文及独立 DOI 字段，Markdown 渲染只输出书目原文。 [Oxford Markdown](tests/fixtures/golden_criteria/10.1093_bioinformatics_btaa823/extracted.md#L246) · [IEEE 书目输入](tests/fixtures/golden_criteria/10.1109_ACCESS.2024.3352924/references.json) · [IEEE Markdown](tests/fixtures/golden_criteria/10.1109_ACCESS.2024.3352924/extracted.md#L322) · [参考文献渲染](src/paper_fetch/models/render.py#L797)

### MDPI 参考文献混入 Scilit 站点文案

九篇新模板的 Markdown 参考文献共带有 344 处 `Scilit` 链出标签。以 `10.3390/en16186655` 第 6 条书目为例，Markdown 第 851 行在完整页码后保留了该标签，原件可在 `#html-references_list` 的对应条目中找到。这是引用检索入口。MDPI 的 DOM 清理与引用链接类别目前覆盖 CrossRef、Google Scholar、PubMed 等入口，未包括新版 Scilit 标签。 [原件](tests/fixtures/golden_criteria/10.3390_en16186655/acquisition/primary-refresh-2026-11-29/original.html) · [Markdown](tests/fixtures/golden_criteria/10.3390_en16186655/extracted.md#L851) · [DOM 清理](src/paper_fetch/providers/_mdpi_dom.py#L125) · [书目断言](tests/golden/test_golden_corpus.py#L110)

### IOP Cookie 面板被识别为书目

`10.1088/2058-9565/ac3460` 的主原件公开了 44 项非空 `citation_reference` 元数据。Markdown 第 533 行的参考文献包含 154 项，第 535 行从 Cookie Categories 开始，真实论文书目排在后面。IOP 将完整页面交给共享编号引用扫描，并在非空时直接采用结果，Cookie 管理面板中的编号条目进入引用列表。 [原件](tests/fixtures/golden_criteria/10.1088_2058-9565_ac3460/acquisition/primary-refresh-2026-11-29/original.html) · [Markdown](tests/fixtures/golden_criteria/10.1088_2058-9565_ac3460/extracted.md#L533) · [IOP 书目选择](src/paper_fetch/providers/_iop_html.py#L318) · [共享扫描](src/paper_fetch/providers/_html_references.py#L234)

### Oxford 的正文公式链接指向无对应目标的本地片段

`10.1093/bioinformatics/btaa823` 原件在正文中有 `a.js-xref-sec[href="#E2"]`，全文 HTML 没有同名 `id`。Markdown 第 128 行继续输出 `#E2`，生成文件中没有对应目标。此版原件可以核对链接来源及当前输出中的断链。 [原件](tests/fixtures/golden_criteria/10.1093_bioinformatics_btaa823/acquisition/primary-refresh-2026-11-29/original.html) · [Markdown](tests/fixtures/golden_criteria/10.1093_bioinformatics_btaa823/extracted.md#L128) · [落盘链接断言](tests/golden/test_november_extraction_audit.py)

## 采集范围

七篇 MDPI 主原件包含 534 个未展开的 `mjx-lazy` 节点。其展示公式包装器仍可核对出版者编号，例如 `10.3390/math11030657` 的 `#FD1-mathematics-11-00657`。同一份 HTML 的 `__NUXT_DATA__` 中，当篇记录的 `contents` 提供了对应 MathML。历史原件另行回放。 [MDPI 当前原件](tests/fixtures/golden_criteria/10.3390_math11030657/acquisition/primary-refresh-2026-11-29/original.html) · [历史公式回放](tests/golden/test_mdpi_provider.py)

审阅按三组覆盖 Springer、Elsevier、Copernicus、arXiv（67 篇），Science、Wiley、PNAS、AMS、MDPI、Annual Reviews（67 篇），以及 IEEE、PLOS、Royal Society、Oxford Academic、Taylor & Francis、ACS、IOP、RSC、AIP、Frontiers（59 篇）。逐篇核对了章节与正文、声明、站点文案、引文、图及图注、表格单元格及脚注、公式和编号。已捕获的图像以字节核对，远程资源以同一对象入口核对。12 份 PDF 的复核覆盖身份、页数、可读性及转换输出原样交付。 [HTML/XML 来源断言](tests/golden/test_golden_corpus.py) · [主原件与落盘对照](tests/golden/test_full_read_2026_10_22.py)

## 回放验证

2026-11-29 在项目环境中运行完整 `PYTHONPATH=src .venv/bin/python -m pytest tests/golden -q`，耗时 15 分 9 秒，退出码为 1。pytest 汇总为 4,228 项通过、139 项失败、12 项跳过。失败明细包括 48 个测试用例及 91 个子用例，其中 86 个子用例来自公式结构断言。另有 52,764 个子用例通过。

本轮回放覆盖 194 条当前基线（193 份本批主原件及一份保留的历史回放），其中 141 份 Markdown 有来源可核对的变更。12 份以 PDF 为主原件的 Markdown 与修复前逐字节一致。原件回放及专项 golden 验证共 258 项通过、4 项跳过。

用同一输出目录内的附件和 CLI 收据同时核对 Markdown 链接和实际文件。PNAS 的 PDF、XLSX，Springer 的补充 PDF 及 Frontiers 的 DOCX 各保留一个文件入口。Science 的 `10.1126/science.aei2575` 实时获取返回 HTML 全文，本次附件点击超时，Markdown 保留官网链接。用同篇先前下载的 PDF 与此次落地页入口复验，CLI 在原说明下输出了单个相对文件链接。

193 份主原件均通过独立离线回放，生产 Markdown 落盘重写的结果与登记的 `extracted.md` 逐字节相等。Provenance 集成用例验证了主绑定和所有登记的采集字节。 [落盘回放断言](tests/golden/test_full_read_2026_10_22.py#L628) · [采集断言](tests/integration/test_fixture_provenance.py)

首轮完整 golden 通报 4,090 项通过、610 项失败、12 项跳过及 4 个设置错误，另有 49,274 个子用例通过。失败统计包含重复计入的子用例和上层用例。MDPI 的 Scilit 书目断言、IOP 的引用错配与 Springer 独立表页题注缺失均有上文的原件复现。另有旧版选择器、旧 PDF 回放入口和公式呈现断言与新主原件发生差异。MDPI 新旧模板定向复验通过 61 项及 609 个子用例。Springer 正式版与预览、历史 PDF 和已回放题名定向复验通过 25 项。RSC 图件、PLOS 公式图、受影响基线与 provenance 定向复验通过 27 项及 2,442 个子用例。
