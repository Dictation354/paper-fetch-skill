# 提取与渲染规则

本文维护 HTML/XML 提取、组装和渲染的用户可见约束，DOI 仅作来源证据，不能成为
特判规则。路由、运行时及资产获取见 [providers.md](providers.md)，阶段与代码 owner
见 [架构映射](architecture/overview.md#extraction-stage-module-map)。测试分层、固定来源
预期及当前样本选择见 [tests/README.md](../tests/README.md)。

### 维护边界

规则只描述用户可见的提取与渲染语义。实现 owner 由代码和 provider-local 测试负责，fixture 身份与预期由 `tests/fixtures/golden_criteria/manifest.json` 负责。显式 HTML anchor ID 保持稳定。

<a id="rule-source-fidelity"></a>

### HTML/XML 内容取舍与保真

- 独立来源区域不继承平铺标题流末尾的父节。显式嵌套的来源节可以跨类别，例如致谢里的数据声明。离开子节后按原父节恢复续段。
- 图页必须与正文入口一致，核对已知文章标识、容器、分图和媒体地址。允许有证据的签名更新及规格、格式变化。单一候选、同名文件、社交元图或大尺寸均不足以证明归属。下载响应指向其他媒体时丢弃暂存内容并继续检查候选。
- 仅有明确原图证据的表示标为 `full_size`。缩略图和限宽图标为 `preview`，正式单规格媒体无等级证据时标为 `unknown`。文件完整性与对象绑定分开记录。绑定冲突或重复嫌疑须传递到验收、复用和补件核对。
- 对正文、扩展数据与附件中的科学图片跨区核对内容摘要。同一来源媒体的独立引用保留各自锚点、标题、说明与顺序。不同媒体地址返回相同内容时留下诊断，不删除原对象。表格中重复使用的单元格与表注符号按父表处理。

- 原始 DOM/XML 的区域边界、上下文及对象间引用决定内容归属和角色。正文中的 Metrics、Permissions 或同名标题、含 metrics 的研究变量 ID 都可以是论文内容。关键词仅用于候选定位、非破坏性标注或访问分析；单独的属性子串、词面或长度阈值不能授权删段、删祖先或截断后文。
- 在已确认的正文内保留未知结构。按具体模板和上下文排除界面组件，例如 Nature 访问量工具条；混合容器仅移除其中的控件。无法确认边界时显式保留不确定性，不能以静默遗漏换取完整判定。
- 出版社已经选出的 HTML 片段按 DOM 直接渲染。通用 Markdown 清洗保留章节标题和后续段落，原稿中单列的操作词在已选片段中也按原文交付。通用 HTML 的结构回退保留文章内的折叠旁注、署名链接和正文页头，导航与操作控件按 DOM 角色识别。
- 已确认章节按源顺序传递，转换、分类、Markdown 清洗及最终渲染均须尊重来源归属。图、表、公式连同标题、说明、脚注及关联链接共同构成对象；折叠、隐藏、弹窗状态不能证明它属于界面。
- 在已确认的正文内，按源顺序处理每个内容节点。给一个段落增加无语义的容器后，该段及其兄弟段落的内容、次数和顺序应与原文一致。修改排除规则时，以真实界面组件标定删除边界，再用同词面或同属性特征的正文核对相邻内容是否完整。
- 完整性验收的预期取自原始来源的受影响区域。正文逐段核对最终 Markdown 的可见内容、出现次数及顺序，元数据逐项核对最终模型字段，图表等对象核对其所属章节和关联链接。用包含目标内容的输出范围及全文预算验收。用户选择的参考文献、资产范围及 token 预算另按输出策略核对。
- 新增或恢复材料时，同时核对章节角色和是否计入主文。模型中保留导语、正式勘误、作者注记或附录的来源位置与归属，最终输出按约定位置呈现。主文计数和全文充分性只使用相应模板认定的主文证据。`has_fulltext` 用于核验全文可用性，段落覆盖以原文逐段比对为准。
- 章节去重须确认两个输出重复呈现了同一份源内容。不同源节点的同文或同名章节按原位置分别保留。子节之后的父节续段可以和前段共用 `source_selector`，两段在输出中仍分处子节前后。验收时把定位回查到原始文档，核对所属章节、次数和相对位置。
- Nature 研究模板、新闻主栏及 `link.springer.com` 的 `article#main → .c-article-body` 模板按原始标题 ID 或 DOM 路径生成章节。多语摘要按来源顺序组装，单个摘要的语言随 `Section.language` 序列化；旧数据缺少该字段时读作 `None`，语言字段不参与 Markdown 排版及充分性判断。编号标题、同名子节和子节后的父节续段保留各自位置。参考文献由独立书目通路交付，原容器内的独立说明按来源位置保留。
- 作者卡片中的单位和贡献按姓名保存，包括 PNAS、Science 的折叠单位与 Wiley 非通讯作者的字段。Oxford 编辑信息面板的职务和姓名作为文章后置信息保留。Annual Reviews 同语摘要预览仅在确认为同一份摘要时合并。
- 对已配对的 ACS、AIP 和 Royal Society 图窗，原图已有的图注只呈现一次，弹窗独有的有序段落及说明随原图交付。Springer 权利面板中的独立研究说明保留，开放许可标签和标准权限申请控件仅在其模板边界内移除。
- IOP 的书目移交核对来源的书目面板或条目标记。ScienceDirect 正文中的关键词面板、表内屏幕阅读器标签和图注下载链接按具体控件识别。Elsevier 的 HTML/XML 书目保留上下标与斜体，XML 段内的普通包装保留陈列公式前后正文。
- 结构化全文可以在主文证据不足时保留公开摘要、作者注记、声明和书目。已接入的路线先尝试其既有回退，回退失败时保留的来源片段仍标记为非全文。Copernicus 的 XML 节点路径在错置正文恢复后仍指向原文位置，摘要保留 XML 的语言声明。[各 provider 的来源与验证记录](evidence/provider-source-migration.md)
- Springer/Nature 作者信息中的单位、对应姓名、通讯段、邮件链接、作者注记列表与贡献段按原序交付，移除作者检索控件。Nature 新闻页保留文章页头的导语和主栏末尾的正式勘误。补充附件标题仅在末尾操作文案与下载图标、文件扩展名均吻合时去掉操作提示，保留附件名及链接。[来源样本与验收条件](#rule-springer-source-acceptance)
- SpringerLink 在所属文章内定位 `.main-content`。普通包装层保留原有段落、作者注记与列表，同一文章正文栏中与 `.c-article-body` 相邻的研究段落、无标题属性的章节和 Box 按来源顺序保留。内嵌附件和数据／代码声明的类别限于所属区域，退出后恢复父节归属。预览页公开的附录、声明、补充材料和书目各有独立归属，主文缺失或为空时依据原始响应执行访问判断与 PDF 回退。独立表页只替换原位表格表示，相邻说明随来源章节交付。Springer 的 HTML 充分性评估使用已确认主文章节中的段落，包括列表、引述以及正文容器内连续的行内文字；与摘要同文的正文也按其独立来源计入。导语、勘误、附录和资产说明按各自归属交付。[SpringerLink 原始样本与 CLI 回放](../tests/golden/test_springerlink_source_sections.py)
- [Nature 来源覆盖检查](../tests/golden/test_nature_source_sections.py)枚举三份存档 article 内、主文之外的论文段落，核对分离图注、Extended Data 说明及四个独立表页的脚注，并用新增范围外研究段落验证能检测遗漏。作者单位、通信地址、推荐、许可及文章元信息组件未纳入该段落检查；它不覆盖任意 Nature 模板、所有非段落对象或线上页面。

- Science 页头导语、Science 与 PNAS 作者或文章页签的说明、Wiley 通讯卡、arXiv 混排作者块及 Annual Reviews 共同贡献标记按源节点保留姓名、标号与原文的对应关系。Wiley 按作者配对桌面与移动卡片。Wiley、PNAS、Science 的作者卡及 arXiv LaTeXML 作者名旁明示的 ORCID 链接随所属作者信息交付一次。Elsevier 从 XML 和 ScienceDirect HTML 各自的显式译题节点读取题名及语言，XML 通讯说明通过来源交叉引用关联作者。导语、作者注、编辑说明与资助说明使用各自章节角色。有来源定位的 `lead`、`front_matter`、`back_matter` 章节参与 Markdown 交付，计算正文词数、段数及判定全文时跳过这些章节。
- Frontiers 与 Copernicus 保留前置资助节点中的机构名和编号，并独立交付后置资助说明。IEEE 使用与请求 DOI 及落地页文章编号均相符的文章元数据中的 `fundingAgencies`。
- JATS 段落在包装内遇到列表或陈列公式时按文档顺序分块，前后文字和行内格式随所属段落交付。SpringerLink 主文内的书目移交需要可识别的书目容器或条目。ACS 成组引文按可见编号与来源 ID 逐一配对，PLOS 表内脚注链接使用所属表注的 ID。
- Oxford 作者注中的共同一作声明按原文和原位置保存，匹配时忽略英文大小写。带编号的共同贡献脚注与作者卡中逐字相同的说明按唯一脚注关联。没有明确关联或无歧义全名时只记录声明，不以署名顺序分配贡献。
- Oxford 同页署名重复时，按作者卡和引用元数据核对完整姓名及顺序。ACS 共同贡献脚注可含后续说明，保留整段，个人关系只取明确指向该脚注的作者卡。
- arXiv 连排姓名、跨行署名和标记紧邻多位作者时，须由同版本目录的完整有序姓名确认拆分。单个姓名后的标记只归该人。多符号组合须有逐个唯一的定义，独立的机构与贡献说明分开登记。
- Silverchair 与 T&F 作者卡保留姓名、单位、职责、通信信息及 ORCID。AIP 主题面板中的本站分类链接进入关键词字段，面板中的研究说明与独立链接随文交付。T&F 的成对表题按内容和链接目标核对，表内及表注中的书目链接保留来源目标。Science、PNAS 的作者脚注依同篇显式引用关联署名。Nature 新闻导语、署名简介、随文编辑摘要和勘误文章关系各自保留归属，独立于主文充分性计数。
- JATS 图注及表注按来源段落、脚注和混合包装的原序呈现，图注中的公式图归属于图注。Elsevier XML 正文与摘要中的外链保留可见标签和来源目标。ScienceDirect 仅在本站主题导航组件中将链接转为文字。
- 配对弹窗中的表题、表注和不同单元格按各自内容保留。T&F 依据原 MathML 运算符、公式编号及公式后的文本渲染，只在广告容器中移除已识别的站点组件。[原件与同篇变体的回放断言](../tests/golden/test_publisher_source_fidelity.py)

- JATS 摘要、引述和列表项混排时，保留块前后的文字和行内格式。JATS 和 Elsevier XML 保留作者单位，姓名按原件的关联标记对应到机构，独立列出的地址也随文交付。ScienceDirect 的署名详情须能核对当前文章 DOI 和 PII。AMS、Springer 和 Nature 署名旁的 ORCID 随原作者保留。Wiley 保留文章详情中的资助记录，配对缩写表的每个术语与释义同级。IOP 页头的正式勘误链接归入前置信息。
- PNAS 的 `figure.table` 使用所属包装的表号。整表位图登记为表，结构化表体保留可读行和表注，单元格图另挂在父表下。展开按钮和播放器控件不进入正文。
- Science Advances 仅排除紧邻补充材料后的独立 Bio-protocol 请求入口，须同时核对容器、站点、请求路径和本篇 DOI。保留研究段落内的链接。致谢中由独立段首标签标记的资助和贡献按原文记录，不按姓名缩写推断人员。
- 结构化表格依据源行、单元格与跨度确定表头。单列表保留列标题，同文但独立的表头和数据行各保留一次。仅有表头的 XML 表仍交付已有字段。无表头的不规则 HTML 表逐行交付可读单元格。RSC 的直接表行与相邻行组依原序交付，表注中的多个段落和链接保留在所属表后。Science 推荐面板内的独立说明与正式勘误按原序随文交付，仅移除模板确定的推荐卡和 eLetter 操作控件。Science 讨论区中已加载的来信和作者回复按原序单独写入 `eletters.md`，同标题的独立回复分别保留，来信及其文献不参与论文正文和书目验收。

- Nature 页头指向本篇修订记录的说明按前置信息交付。Springer/Nature 图注中与幻灯片按钮同名的研究链接、书目信息面板中的独立说明、主栏相邻列表的条目均保留来源位置。表页已由文章链接、表题和媒体身份核实的位图按所属表交付，研究变量 ID 不改变图片归属。
- PNAS 的文章分类、Royal Society 的学科、作者关键词各自保持来源归属。arXiv 书目中的 ISBN、ISSN、arXiv 编号和外链按原序交付。AMS 配对图窗和表窗中的独立说明、MDPI 关键词面板中的研究说明均随文保留。

- JATS 中另列的短题名、署名 ORCID 和共同贡献说明，以及 Elsevier XML/ScienceDirect 的署名 ORCID，按源字段与作者对应。ScienceDirect 的陈列公式及前后篇导航只替换已识别的对象，保留周围的论文文字。T&F 用表格排版的列表保留表题、独立行和有链接的项目标号。AIP 与 Royal Society 的书目回退保留出版商元标签中各条记录的作者、题名、出版信息和定位字段。

- ACS、RSC 的图文摘要保留在摘要位置，图片资产随摘要归类。RSC 图窗中的独有说明随原图交付。ACS、AIP、T&F 和 Oxford 的工具栏清理保留外层正文及控件相邻说明。
- RSC 有一种公开的晶体结构检索链接。原件中 `ClientShortName` 明示出版站点名为 `RSCJ`。只有 `https://www.ccdc.cam.ac.uk/structures/search` 上依次包含 CCDC 登记号 `pid`、期刊 `issn`、RSC 论文 DOI `id` 和站点名 `sid=RSCJ` 的完整格式，才在正文链接和离线快照中保留这个站点参数。隐藏表单仍删除。普通 `sid`、相似域名、缺项、重复参数或夹带授权字段的链接一律按通用规则去敏。[原件与离线回放](../tests/golden/test_rsc_provider.py) · [对照变体](../tests/unit/test_source_snapshot.py)
- Cambridge Core 的图文摘要、图表及表注保留在所属章节，单独的图表浏览页签不重复进入正文。浏览器渲染后缺失的 TeX 仅由同次主文档响应中 DOI 和公式图片均匹配的节点补回，保留原公式编号。
- Cambridge Core 列表内的独立公式保留列表位置和该式的编号。折叠作者卡之外的姓名与 ORCID 需有原始相邻字段支持。图注中同一引文链接内的读屏提示与相邻年份分别识别，保留可见年份及原链接。仅 `citation_keywords` 按组拆分，`citation_keyword` 保留原条目。
- Science 的有序列表仅在书目条目结构得到确认后移交书目。PNAS 有序列表由所属条目标记确定编号，普通包装下的条目仍按源序输出。AMS 关键词面板中的独立研究链接随文保留。IOP 许可栏内的独立说明和链接作为后置信息交付。MDPI 署名行保留姓名与单位上标、通讯标记及 ORCID 的对应关系。
- PLOS 保留 XML 中明示的编辑职务和姓名。JATS 段落中嵌入的列表保留条目并按所属章节计入正文证据。书目注释中的连续文字、多个段落及相邻链接按来源顺序保留。Elsevier 的文章类别、脚注内各段及链接按各自 XML 或 HTML 来源交付。
- IEEE 的 HTML 书目和网页摘要保留局部强调、行内公式及研究链接。arXiv 的 LaTeXML 粗体、斜体止于原文恢复正常字形的位置，算法各行之间的说明和陈列公式均按原序保留。公式表仅合并连续的数学行，原位交付其间的解释段。

- JATS 图表有独立 DOI 时，由所属图表的标签链接到该对象。配套文章的题名与原文链接按前置信息交付。附件说明中的引文链接随说明保留，附件下载记录按文件归属建立。
- Annual Reviews 的小节标题保留原有大小写和行内格式。AIP 与 T&F 仅将有书目区域或书目条目证据的列表移交参考文献。arXiv 的署名机构与国家保留字段边界。RSC 与 Springer/Nature 的书目检索控件按模板识别，面板内的独立说明和链接依原位交付。Springer/Nature 正式书目中的链接保留可见文字与原始跳转目标，即使两者写作不同的地址。

<a id="rule-pdf-conversion-boundary"></a>

### PDF 转换边界：禁止格式清洗与质量修复

- 所有 PDF 解析与转换质量问题均不纳入改进、fixture 补齐或验收目标，以现有 `pymupdf4llm` 的转换输出为边界。
- 禁止在该输出之上做任何格式清洗或内容修复，包括标题层级修复、封面／页眉／页脚／水印删除、空白或断行整理、跨栏内容拼接或重排、引用分条／编号归一化／去重／重排、正文与后置内容重建、公式／OCR／表格修复及导出占位图修复。
- 禁令覆盖 shared 转换包装、provider、文章组装、最终渲染及其他后处理层；不得以通用规则、单篇 DOI 特判、已有实现或测试要求为例外。本文 HTML／XML 清洗规则不得套用于 PDF 输出。
- PDF 元数据的缺失题名和作者可由文件 Info 经现有元数据链路补入；网页摘要去除 HTML 标记，不在已有 PDF 正文之前重复渲染。PDF 获取、合法访问、真实文件及完整论文身份校验、统一 acceptance、候选回退／降级、原始文件与转换器导出资产落盘、必要的本地资产路径改写和来源记录仍按既有契约执行；这些操作不得借机改写 PDF 转换内容，也不得新增 PDF 排版或解析保真验收要求。
- 正文 PDF 候选排除参考文献、站点页脚中的 PDF 链接，以及明确的预览／补充材料链接。下载后仍检查原始及最终 URL、文件开头的补充材料标记和论文身份；DOI 不足以确认身份时，传入的目标标题必须得到文件内标题或开头文本支持。未核实文件不得因 `allow_pdf_only`、有效 PDF 文件头或可转换为 Markdown 而被接受为正文；失败后继续既有候选回退，最终按现有流程降级。此检查不改写转换内容，也不按 PDF 页数短就认定为预览。

## Generic

以下共享规则按内容类型和资产路线适用于各 provider；后文仅补充出版社差异和例外。PDF 始终遵守上方转换边界。

`Generic` 表示共享提取逻辑，不是独立 provider 或 public source。

- Front matter 的 publication watermark 只匹配短 masthead 标签：必须是短文本、无句子标点、token 数受限，并且呈标题式或全大写；`science` / `pnas` / `ams` / `bams` / `acs` / `iopscience` 等 provider 词面只作为 provider-scoped keyword 参与判断，长正文句子里出现这些词不能被当作 front matter。
- 反爬 / 访问阻断文本中的通用 token 统一维护在 `COMMON_ACCESS_BLOCK_TOKENS`，provider 规则只追加自身增量，避免把通用 challenge 语义复制到单个 provider。
- HTML/XML 按源节点顺序保留段落中的公式、图表与列表；相邻行内公式之间须分隔定界符。列表、字面字符和行内格式统一见 [科学格式与补充内容保留](#rule-source-inline-and-supplementary-fidelity)。
- MathML 的空底数保留显式空组，可见花括号保留为可见定界符；组合公式保留各行的原始标签。源缩进空白不转换为由波浪符组成的运算符名，显式间距继续按源单位处理。
- LaTeXML 方程表按源行列组装对齐公式并保留编号；算法保留可排版数学和源层级，列表保留显式标签、续段与嵌套。HTML/XML 文末的致谢、基金、贡献及利益声明按源顺序保留，图形摘要独立于摘要文字呈现。
- arXiv LaTeXML 的 `ltx_text.ltx_font_typewriter` 按行内等宽文字保留，遇到衬线字体复位或 MathML 时停止，其后仍在等宽范围内的文字恢复等宽样式。保留其中的换行与链接目标。代码清单仍按清单原文处理。
- Oxford 仅在纯文本 `.inline-formula` 或 `.tex-math` 节点中移除 `|$…$|` 的外层竖线，正文、图注和单元格沿用同一规则。共享 TeX 渲染器保留来源中的竖线。
- arXiv 方程同一单元格内的多式、间隔文字和尾文保持在同一对齐位置。式间和式尾文本使用已有 `Text` 的 `equation_join` 和 `equation_suffix` 来源角色，仅影响所在方程。无这两个角色的旧片段沿用原有分格。若公式内嵌的 SVG 和原始 TeX 指令能按顺序逐一对应，在式中保留图形标识，在同一段的公式下方按源顺序逐行交付图片。每幅图独立绑定对象和字节区间，保留公式转换降级诊断。布局表不产生数据表单元格归属。
- arXiv 中无标记的扉页只在同版题名、署名、摘要和目录前的结构均可核实时拆分。表格中有独立 SVG 的箭头数值，按原图保存箭头与数值的替代文字、覆盖底色及完整图形。没有本地文件时，只在本格中用转义后的文字和明确的六位底色表示，禁止把数据网址写入表格。已有本地文件时显示原图。两者均定位到同一对象。旧表示缺少 `source_locator.background_color` 时沿用原有图像规则。
- arXiv SVG 中的 `foreignObject` 按原位保留每次图片引用。正文图片请求仅从当前官方版本目录读取明确引用的 PNG。核对最终地址、响应类型、文件头、尺寸、分块校验和解压后的行数据。只在转存副本中嵌入已验证的原字节，保持原 SVG 结构、视口、文字和坐标。重复位置共用同一份快照资源，按完整版本化 URL 的 SHA-256 关联。离线重提取只读快照。未请求、缺字节、跨版本、无法核实或单位画布裁切时仍报告 `unsupported_media` 并定位到 `embedded_image`。交付和读回继续核对来源页面、片段、根 ID 及文件摘要。
- Innovation 只为已核对论文落地页补充材料列表中的 `download_supplementary` 控件解析同源导出地址。使用原始数字 ID 和对应行的标记，保留指向相同内容的不同控件。导出响应使用 `multipart/form-data` 时，仅在未重定向且附件名后缀与原始文件签名匹配时采用 PDF 或 ZIP 文件名。已有结构化表格无需下载图片。
- 已转换的公式节点作为不透明内容保留，不因外围来源容器仍带公式类名而再次转成缺失占位。MathML 的普通可访问性描述不当作 TeX；显式 TeX 节点、注解及含 TeX 命令的 alttext 沿既有验证链路使用。行内数学及反斜杠分隔符不跨段落吞并正文标题。
- 图像候选不使用同篇书目或章节的 fragment 地址。浮动图引用复用来源对象 ID，保留仅显示局部标签的成组引用；脚注控件规范化保留来源上下标，重复调用不叠加括号。
- arXiv LaTeXML 的脚注跟随来源段落，保留正文中的注号及作者说明，去除注释展示组件的重复回引。附录中的 SVG 图文块保持原位。Copernicus 保留正文上标注号，脚注集中到参考文献前的 `Notes` 节。
- 表格保留单元格图片和表注。Science 中由同一统计量跨行覆盖的模型协变量续行按源顺序合并，每组统计值只输出一次；Springer 已捕获的独立表页通过完整获取路径回放。
- 有效的图注 `Source data` 链接保留官方目标；站点控件按 DOM 结构过滤。原文已有的重复、残缺、数值及公式符号问题保持原样。

资产渲染与诊断 contract 由 [正文已内联 figure 时避免重复追加尾部 Figures 附录](#rule-no-trailing-figures-appendix)、[Markdown 图片 alt 只保留短标签](#rule-short-markdown-image-alt-labels)、[已下载的正文图片和公式图片要改写成正文附近的本地链接](#rule-rewrite-inline-figure-links) 和 [下载资产必须保留诊断字段](#rule-asset-download-diagnostic-fields) 共同维护；[图片下载必须验证真实图片内容](#rule-image-download-validates-real-images) 独立约束 payload 真实性和 preview acceptance。

<a id="rule-html-byte-decoding-and-cleanup-bounds"></a>
### HTML 字节解码和正文选区

- 解码依次采用 UTF-8 BOM、UTF-8、HTTP 声明的字符集、HTML meta 声明的字符集和 `charset-normalizer`。这些方式均无法解码时，才按 UTF-8 替换无效字符。
- 由发布方适配器确认论文区域并记录来源位置。选区内的作者说明、折叠段落、单元格和 ORCID 链接按原件保留。同名的站点控件需要独立的结构证据。
- HTML 只有原文或旧 Markdown 预览时，重新从原件读取结构化章节。缺少对应适配器时保留原件和失败说明，禁止按全页文本量推测正文或将旧预览升格为全文。
- 访问评估可在独立证据上识别登录、宣传等提示。该判定不删改已确认的正文。

<a id="rule-keep-semantic-parent-heading"></a>
### 保留语义父节标题

- 只要 HTML 提取链已经识别出一个父节标题，后续的文章组装和最终 markdown 渲染就不能把这个父节标题吃掉，即使正文内容主要落在子节里。
- 代表性 HTML / XML：
  - [`../tests/fixtures/golden_criteria/10.1126_sciadv.adl6155/original.html`](../tests/fixtures/golden_criteria/10.1126_sciadv.adl6155/original.html)
  - 这个样本能证明 `MATERIALS AND METHODS` 是语义父节，而 `Experimental design` 是其子节内容。
- 边界说明：
  - 按各出版社原有标题体系保留父节语义。

<a id="rule-no-trailing-figures-appendix"></a>
### 正文已内联 figure 时避免重复追加尾部 Figures 附录

- 来源中的图及说明由同一对象绑定，交付位置取自原始定义。下载后按对象身份解析本地路径，正文首次提到图号的位置不生成图片。`asset_profile='body'` 和 `asset_profile='all'` 下，已内联的图不能在文末重复出现。尾部 `Figures` 只收录未在正文呈现的独立对象。
- 代表性 HTML / XML：
  - [`../tests/fixtures/golden_criteria/10.1029_2004gb002273/original.html`](../tests/fixtures/golden_criteria/10.1029_2004gb002273/original.html)
  - [`../tests/fixtures/golden_criteria/10.1038_nature13376/original.html`](../tests/fixtures/golden_criteria/10.1038_nature13376/original.html)
  - [`../tests/fixtures/golden_criteria/10.1038_s41561-022-00983-6/original.html`](../tests/fixtures/golden_criteria/10.1038_s41561-022-00983-6/original.html)
  - [`../tests/fixtures/golden_criteria/10.1126_sciadv.aax6869/original.html`](../tests/fixtures/golden_criteria/10.1126_sciadv.aax6869/original.html)
  - [`../tests/fixtures/golden_criteria/10.1126_science.abb3021/original.html`](../tests/fixtures/golden_criteria/10.1126_science.abb3021/original.html)
  - [`../tests/fixtures/golden_criteria/10.48550_arxiv.2605.06667v1/original.html`](../tests/fixtures/golden_criteria/10.48550_arxiv.2605.06667v1/original.html)
  - 这些样本分别覆盖 Wiley root-cause 回放、早期 Nature HTML、新 Nature HTML、Science 回归中“正文已有相对本地图片链接但资产模型里仍是绝对路径”的场景，以及 arXiv official HTML 中正文 figure 图片应原位内联、尾部 `Figures` 只作为未消费图片 fallback 的场景。
- 边界说明：
  - 这条规则只约束 `asset_profile='body'` / `asset_profile='all'` 的正文图渲染结果。
  - 如果正文里还有未锚定的 body figure，或者资产本来就不属于正文，这些内容仍然可以留在兜底附录里。
  - 去重扫描必须覆盖最终会渲染的 lead、abstract、body 和 retained section；不能只看普通 body section，否则摘要/Significance 中已经内联的本地图仍会在尾部重复追加。
  - 去重比较必须能识别远程 URL、绝对路径、相对 `body_assets/...` 路径和 basename 后缀的等价关系；不能只做字符串全等比较。
  - 本规则定义 render-state / caption 去重；本地链接改写和下载诊断字段分别见 [已下载的正文图片和公式图片要改写成正文附近的本地链接](#rule-rewrite-inline-figure-links) 与 [下载资产必须保留诊断字段](#rule-asset-download-diagnostic-fields)。

<a id="rule-springer-supplementary-scope"></a>
<a id="rule-wiley-supporting-information-assets"></a>
<a id="rule-atypon-browser-workflow-supplementary-sections"></a>
<a id="rule-ieee-supplementary-scope"></a>
<a id="rule-supplementary-discovery-explicit-scope"></a>
### Supplementary discovery 必须来自明确附件 scope

- supplementary / supporting / multimedia 文件发现必须先由 provider 切出明确附件 scope，再在该 scope 内解析附件链接；不能在整篇正文里全局扫描 `data`、`code`、`.csv`、`.zip`、`.mp4`、`.pdf` 这类词面或后缀并直接归为 supplementary。
- 代表性 HTML / metadata：
  - [`../tests/fixtures/golden_criteria/10.1109_RITA.2026.3668995/landing.html`](../tests/fixtures/golden_criteria/10.1109_RITA.2026.3668995/landing.html)
  - [`../tests/fixtures/golden_criteria/10.1109_RITA.2026.3668995/multimedia.json`](../tests/fixtures/golden_criteria/10.1109_RITA.2026.3668995/multimedia.json)
  - [`../tests/fixtures/golden_criteria/10.1111_gcb.16414/original.html`](../tests/fixtures/golden_criteria/10.1111_gcb.16414/original.html)
  - [`../tests/fixtures/golden_criteria/10.1126_sciadv.adl6155/original.html`](../tests/fixtures/golden_criteria/10.1126_sciadv.adl6155/original.html)
  - [`../tests/fixtures/golden_criteria/10.1038_s41561-022-00912-7/original.html`](../tests/fixtures/golden_criteria/10.1038_s41561-022-00912-7/original.html)
  - [`../tests/fixtures/golden_criteria/10.1038_s41558-022-01584-2/original.html`](../tests/fixtures/golden_criteria/10.1038_s41558-022-01584-2/original.html)
  - [`../tests/fixtures/golden_criteria/10.1038_s43247-024-01270-5/original.html`](../tests/fixtures/golden_criteria/10.1038_s43247-024-01270-5/original.html)
  - [`../tests/fixtures/golden_criteria/10.1088_1748-9326_ab7d02/original.html`](../tests/fixtures/golden_criteria/10.1088_1748-9326_ab7d02/original.html)
  - 这些样本分别覆盖 IEEE landing `sections.multimedia` + multimedia payload、Wiley `Supporting Information` 区块、Science supplementary section 与正文 Data Availability 普通链接的边界、Springer / Nature `Source data`、Extended Data 和 peer-review 文件排除，以及 IOP 正文页 `/data` 索引与 figure 下载控件/二维码之间的边界。IOP `SM0001` 索引页形态由 provider 单测中的精简真实 DOM 固定。
- Provider 差异表：

| Provider | 明确附件 scope | 关键排除 |
| --- | --- | --- |
| Springer / Nature | `Supplementary information`、`Supplementary material(s)`、`Supporting information`、`Electronic supplementary material`、`Extended data`、`Extended data figures and tables`；`Source data` 独立落到 `source_data/`。 | 正文 / chrome 里的普通 PDF/CSV/ZIP、`Peer Review File` / `Peer reviewer reports` 不归 supplementary。 |
| Wiley | `Supporting Information` accordion/content 内的 `downloadSupplement` 或 `sup-*` supporting file 链接；`file` / `filename` / `attachment` / 非布尔 `download` query 可作为落盘 `filename_hint`。 | 正文 `<figure>` 的 `/cms/asset/...fig-*` 只归 body figure，不并行归 supplementary；`download=true` 不作为文件名。 |
| Science / PNAS | Atypon back matter 的真实 `Supplementary Material(s)` / `Supporting Information` section 子树和 publisher `/doi/suppl/.../suppl_file/...` 附件。 | 正文 figure/formula、Data Availability 链接、页内 `#supplementary-materials` 导航和 supplementary references 中的外部 PDF 不归 supplementary。 |
| ACS | 当前 Silverchair `.widget-ArticleDataSupplements` 中的稳定 publisher `/article-supplement/` 附件。 | 嵌入 Figshare viewer/downloader、正文 figure/table asset、citation/download chrome 和机构 OpenURL 链接不归 canonical supplementary。 |
| IEEE | `--target supplementary` 和正文的 `--asset-profile all` 均使用论文落地页和 Multimedia 附件列表。独立入口先核对落地页的论文身份和文章编号，再读取对应的 `/rest/document/{article_number}/multimedia`。 | `asset_profile=body` 只下载正文 figure/table/formula；正文 `data` / `dataset` / `code` / `media` / repository 链接和文件后缀不能单独触发 supplementary。 |
| RSC | Silverchair 附件区的原始 `href` 存入 `source_href`，下载 URL 根据文章页解析。 | 图表与脚注沿用正文对象 ID。 |
| Cambridge Core | Supplementary materials 页签内的文件下载控件，保留原始链接、标题和说明。 | 论文中引用的外部数据与代码仓库链接保留在原段落。 |
| Copernicus | NLM/JATS XML 中的 `supplementary-material`、`inline-supplementary-material` 和明确 `xlink:href` 附件节点。 | 正文 Data/Code Availability 普通仓库链接不凭文本或后缀升级为 supplementary。 |
| IOP | 正文页的 `#supplDataLink` 或同 DOI `/article/{doi}/data[N]` 入口只是索引；复用文章浏览器 cookie/Referer 打开索引页后，只接受 `#supplementarydata` 内 `id=SM数字` 的真实附件。 | `/data` HTML 本身、正文 figure 的 Standard/High-resolution 控件、页脚 WeChat QR 和未编号链接都不归 supplementary；索引 challenge、DOI 不匹配或空附件必须记录 asset failure。 |

- 浏览器补充文件下载优先在同会话新标签页导航到发现的附件 URL。遇到验证、自动跳转或结论不明的 HTML 时保留标签页，等待目标或其已确认重定向链上的最终响应或下载。新响应须用自身状态码及响应头验收。确认缺失、撤回、要求登录、拒绝访问、文件验收失败或直达超时后，清理暂存并点击原页面控件一次。直达与点击各有 300 秒，等待和完整保存均计入当次额度。仅有控件时直接点击。[浏览器 provider](providers.md) 的附件使用串行 `browser_only`，失败不得回退 HTTP 直链或 context request。发现目录/JSON 与正文图片独立使用原策略；纯 HTTP 分支保留现有行为。点击页、原始链接和最终下载地址形成来源证据，下载事件/内联响应须关联本次目标及其重定向链，并通过统一字节、类型、预算与原子落盘验收。

- 浏览器缺少重定向请求的父指针时，可用本次点击所属页面或弹窗实际收到的 `Location` 关联后续请求。AIP 控件允许在原链接上追加一个 `_gl` 参数。PNAS 按原始 `href` 识别附件，并沿用 `/suppl_file/` 链接中的文件名。

- Science 和 PNAS 优先使用已匹配的响应和可见重定向。Chromium 未提供可关联的请求链时，接受点击页面或其所属弹窗发出的 `/action/downloadSupplement` 下载事件。下载地址须与原始附件链接同源，且 `doi` 和 `file` 各出现一次。解码后的 DOI 和文件名须与原始 `/doi/suppl/<DOI>/suppl_file/<文件名>` 链接完整匹配。DOI 比较忽略大小写，文件名区分大小写。归档优先采用资产的文件名提示，其次采用已核验的文件名，并保留原始链接与实际下载地址。

- 边界说明：
  - 这条规则不定义每个 publisher 的完整 DOM selector、REST endpoint 或 URL allowlist；这些细节由 provider-specific helper 维护，本文只保留用户可见 contract。
  - 它也不限制附件文件类型。只要来源 scope 明确，supplementary 可以是 PDF、Office 文档、压缩包、数据表、图片或视频。
  - Frontiers 未下载的补充材料保留已知官方入口及来源名称；多个来源对象共用入口时仍保留各自身份，不输出无链接的重复占位。
  - IOP 附件下载仍即时使用 publisher 返回的 AWS 签名 URL，但最终资产/失败诊断会复用 HTTP URL 脱敏规则隐藏 `X-Amz-*`、`Signature` 和 `AWSAccessKeyId` 值。

<a id="rule-filter-publisher-ui-noise"></a>
### 出版社站点 UI 噪声不能泄漏进最终 markdown

- 出版社页面里的操作按钮、图窗入口、站点工具栏和明显的站点动作词，不能随着 HTML 提取或后处理一起混进最终 markdown；`Permissions`、`Rights and permissions`、`Open Access` 等标题必须结合对应站点许可组件或操作组件的来源上下文才能排除，不能扩成普通正文词面 denylist。
- 代表性 HTML / XML：
  - [`../tests/fixtures/golden_criteria/10.1029_2004gb002273/original.html`](../tests/fixtures/golden_criteria/10.1029_2004gb002273/original.html)
  - [`../tests/fixtures/golden_criteria/10.1073_pnas.2309123120/original.html`](../tests/fixtures/golden_criteria/10.1073_pnas.2309123120/original.html)
  - 这两个样本分别覆盖 figure viewer / PowerPoint 噪声和 PNAS 站点级 collateral 噪声。
- 边界说明：
  - 这条规则过滤的是站点 UI 和操作噪声，不是过滤所有出现在图题或正文里的英文短语。
  - Markdown promo contains token 只删除短的孤立 UI 行，例如独立 `Learn more`、短标签后的标点或短 `To learn more, ...` 提示；正文自然句里出现 `learn more` 不能被删除。
  - 整句站点文案和 chrome selector / heading / attr 常量是易受站点改版影响的回归点；更新这些规则时必须回看对应 provider fixture，并用用户可见提取结果验证，而不是锁定源码 marker。
  - provider 专用 DOM hook 可以保留在 provider 文件中处理必须晚于结构归一化的逻辑，例如先读取 AMS gallery / full-size 图片链接再删除 gallery chrome；普通 chrome 数据本身仍应来自 provider cleanup policy。
  - `download` 不是全局噪声词；`Source Data Fig. 1 (Download xlsx)`、supplementary file、figure/table asset download 这类有效材料入口必须保留。
  - `preview sentence` 和 AI alt disclaimer 也会被过滤，但它们属于 [Springer 访问提示规则](#rule-springer-access-hint-disclaimer)，不混在本条里定义。
  - 如果某段文本本来就是论文内容的一部分，即使它看起来像按钮词，也不能仅凭字面值删除。

<a id="rule-generic-metadata-boundaries"></a>
### 通用元数据抽取不能把站点描述误当摘要，也不能丢掉 redirect stub 的 lookup title

- 通用 HTML metadata 抽取只能把真正的论文元数据写进文章模型，不能把站点级 description、标题回显或 redirect stub chrome 误当成摘要；如果页面只是 redirect stub，但里面确实带着可靠 lookup title，也要保留下来供后续解析链使用。
- 代表性 HTML / XML：
  - [`../tests/fixtures/golden_criteria/_scenarios/generic_metadata_boundaries/generic_description.html`](../tests/fixtures/golden_criteria/_scenarios/generic_metadata_boundaries/generic_description.html)
  - [`../tests/fixtures/golden_criteria/_scenarios/generic_metadata_boundaries/redirect_stub.html`](../tests/fixtures/golden_criteria/_scenarios/generic_metadata_boundaries/redirect_stub.html)
  - `_scenarios/generic_metadata_boundaries` 是 metadata contract scenario，不是 DOI 级真实 replay。
- 边界说明：
  - 这条规则不是承诺所有 publisher 的隐藏字段或脚本变量都会被完整解析。
  - 它只约束“不要制造假摘要、不要丢掉后续解析必需的 lookup title”。

<a id="rule-html-availability-contract"></a>
### HTML fulltext / abstract-only 判定必须和用户可见访问状态一致

- availability 判定必须把真正可读的正文 HTML 识别成 fulltext，同时把 access gate、abstract-only 页面和带登录 chrome 的摘要页识别成 abstract-only；不能因为站点噪声、机构登录提示或 ancillary sections 把结果判反。
- 代表性 HTML / XML：
  - [`../tests/fixtures/block/10.1146_annurev.pp.19.060168.001235/raw.html`](../tests/fixtures/block/10.1146_annurev.pp.19.060168.001235/raw.html)
  - [`../tests/fixtures/block/10.1126_science.aeg3511/raw.html`](../tests/fixtures/block/10.1126_science.aeg3511/raw.html)
  - [`../tests/fixtures/golden_criteria/10.1126_science.aeg3511/original.html`](../tests/fixtures/golden_criteria/10.1126_science.aeg3511/original.html)
  - [`../tests/fixtures/block/10.1111_gcb.16414/raw.html`](../tests/fixtures/block/10.1111_gcb.16414/raw.html)
  - [`../tests/fixtures/golden_criteria/10.1111_gcb.16998/original.html`](../tests/fixtures/golden_criteria/10.1111_gcb.16998/original.html)
  - [`../tests/fixtures/block/10.1073_pnas.2509692123/raw.html`](../tests/fixtures/block/10.1073_pnas.2509692123/raw.html)
  - [`../tests/fixtures/golden_criteria/10.1073_pnas.2309123120/original.html`](../tests/fixtures/golden_criteria/10.1073_pnas.2309123120/original.html)
  - [`../tests/fixtures/block/10.1007_s00382-018-4286-0/raw.html`](../tests/fixtures/block/10.1007_s00382-018-4286-0/raw.html)
  - 这些样本分别覆盖 Annual Reviews 空全文 shell、Science、Wiley、PNAS 和 Springer 的 paywall / entitled 对照场景。
- 边界说明：
  - 这条规则不约束 provider 路由、PDF fallback 编排或 live 网络重试。
  - 它只约束“用户实际可见的 HTML 内容类型判定不能错位”。
  - availability 相关阈值分三组维护：near-duplicate / inflated abstract 保护渲染层不重复输出摘要；HTML body scoring 保护 access gate 与真实正文判定；provider body thresholds 只覆盖 XML/纯文本 provider 的最小正文量。这些阈值只随回归样本一起调整，不能在单个 provider 内临时覆盖。
  - HTML 接受条件是“可信 container scope + 实质正文证据 + 无 blocking signal”。真实 `article`、有内容的显式 body container，或包含上述实质子容器的 page-level root 才属于可信 scope；空 `fulltext` ID/class 只是 marker，不能与页面其它位置的推荐卡片拼成正文证据。
  - `main` / `body` 的页面总字数、段落数、heading 数和重复 UI 数量不能独立证明全文。provider 把选中节点包装成合成 `<article>` 时必须传递原始 selector/scope，并在 diagnostics 的 body metrics 中保留 `container_scope`、`container_scope_trusted`、`container_selector` 与 `container_synthetic`。
  - Most Read、Most Cited、Recommended 和 Related 等 auxiliary section 后的卡片不计入正文；重复这些 UI 不能把拒绝翻成接受，把相同 UI 附加到真实正文也不能把接受翻成拒绝。
  - Publisher 私有的 availability override 通过 provider `AvailabilityPolicy` / `ProviderHtmlRules.availability` 注册。浏览器、IEEE 正文入口与最终验收从原始 HTML 读取访问证据。可见的门禁、登录或购买控件和独立完整的拒绝提示参与判定。论文标题、摘要、正文、图表说明、引用及数据声明保留原措辞和位置。访问词本身不构成拒绝。
  - DOM 拒绝标记须可见、归属当前论文，访问属性按明确的值判定。Science、PNAS、Wiley 只从页面的有效出版社脚本读取访问数据。隐藏模板、论文内代码示例和明确归属其他 DOI 的记录不参与判定。摘要及访问路线由 URL 路径识别，查询参数、锚点和 DOI 后缀不参与路线匹配。
  - 正文充分性继续使用原有阈值和来源结构。可见遮挡门禁可以在 DOM 仍包含正文时确认阻断。一旦确认同篇限制，停止继续请求全文或附件。仅摘要或证据不足沿用既有降级路径。
  - 提取修订号 40 随新抓取重新验收，已有归档继续可读。
  - Springer/Nature 的 `We are providing an unedited version of this manuscript` 只是 Article-in-Press 访问提示；没有真实 `post_abstract_body_run` 时必须作为 blocking fallback signal，触发 provider 内部 PDF fallback，不能用这段提示撑起 HTML fulltext 判定。
  - Nature 的 `We’re sharing this article early` 页面若仅有摘要与补充材料说明，Springer 内部判为 abstract-only 并进入官方正文 PDF fallback。明确的 `data-test="access-message"` 同篇机构全文授权可以排除残留的 `institution-access-preview` 提示；没有明确授权时保留访问限制。真实回放见 [`test_completed_fulltext_baselines.py`](../tests/golden/test_completed_fulltext_baselines.py)。
  - Springer 的准备／PDF 恢复路径必须保留已有 HTML 失败的具体诊断：`springer_html` trace 携带诊断失败码（例如 `abstract_only`）、说明和 HTTP 状态；有落盘诊断时以 `target` 关联其路径。PDF 成功后仍保留该事件及 `content.diagnostics.html_failure`，供最终失败原因与降级验收使用。

#### HTML 访问证据回放

| 证据 | DOI 与来源位置 | 触发信号 | 验收 |
| --- | --- | --- | --- |
| 原样回放 | `10.1038/s41467-021-21079-6` 的 `#figure-1-desc` 和 `10.1038/s41586-024-08252-9` 的 `#Sec14-content` | 图注和 Methods 段落中的 `get access` | Springer 直接交付 HTML 全文，两处保留原文与章节归属。 |
| 原样回放 | `10.1111/gcb.16998` 的 Wiley 2026-11-29 存档，聊天面板 `.empty-message` | `Institutional access does not support permanent conversation storage` 使共享验收误拒正文 | 交付 HTML 全文。相同界面触发还出现在 `10.1111/cas.16395`、`10.1111/gcb.15322`、`10.1111/gcb.16011`、`10.1111/gcb.16386`、`10.1111/gcb.16414`、`10.1111/gcb.16455`、`10.1111/gcb.16745` 的登记全文。 |
| 原样回放 | `10.1175/jpo-d-24-0098.1` 的 `#articleBody` 数据声明 | 作者用 `get access` 说明如何取得现场数据 | 交付 HTML 全文，在数据声明保留该句和原顺序。 |
| 原样回放 | `10.1146/annurev-med-120811-171056` 的隐藏 `.c-purchase__type-description` | 购买弹窗中的 `Sign in to access` | 保留已加载的 `#itemFullTextId` 正文，经 HTML 交付全文。 |
| 最小变体 | Science `10.1126/science.aeg3511` 图注，PNAS `10.1073/pnas.2309123120` Methods，Wiley `10.1111/gcb.16998`、IOP `10.1088/2058-9565/ac3460`、Taylor & Francis `10.1080/17538947.2022.2137254` 引言 | 在原有选区插入带 `get access` 的科研陈述 | 五家均交付 HTML 全文，保留注入句的原文和次序。 |

回放断言覆盖入口、最终模型和 Markdown。真实订阅页、仅摘要响应及带正文的可见遮挡门禁由对应测试核对终止和降级路径。[原样与变体](../tests/golden/test_html_access_source_context.py) · [Nature 原样回放](../tests/golden/test_nature_source_sections.py) · [真实订阅响应](../tests/golden/test_subscription_response_contracts.py) · [浏览器回放](../tests/integration/test_main_context_html_snapshot.py)

<a id="rule-provider-owned-authors"></a>
### Provider 自有作者与摘要信号必须进入最终文章元数据

作者备用结构的真实依据须区分自然触发与共存：arXiv 单个 creator 的 person-names 回退有原文；Wiley/Springer/Science/PNAS 的备用结构可与首选来源共存，不因此证明首选字段自然缺失；Springer 表格子页的 JSON-LD 不作为文章页回退证据。保留既有 pipeline 顺序。Springer DOM 遍历命中作者 li 时，若含显式姓名节点，复用该节点文本，避免带单位序号的外层文本再次作为作者输出。对应真实断言见 [test_original_author_branches.py](../tests/golden/test_original_author_branches.py)。

arXiv 旧版单个 `ltx_personname` 内可以包含多个逗号分隔姓名及各自的上标单位标记；按真实姓名边界保留全部作者及顺序。`0905.2326v2` 固定版本的完整 HTML 覆盖此结构。

- publisher 自己暴露的作者与摘要信号，一旦已经被识别出来，就要稳定进入最终文章模型；优先使用更结构化的 provider-owned 信号，缺失时再回退到 DOM。
- 代表性 HTML / XML：
  - [`../tests/fixtures/golden_criteria/10.1126_science.adp0212/original.html`](../tests/fixtures/golden_criteria/10.1126_science.adp0212/original.html)
  - [`../tests/fixtures/golden_criteria/10.1111_gcb.16998/original.html`](../tests/fixtures/golden_criteria/10.1111_gcb.16998/original.html)
  - [`../tests/fixtures/golden_criteria/10.1073_pnas.2309123120/original.html`](../tests/fixtures/golden_criteria/10.1073_pnas.2309123120/original.html)
  - [`../tests/fixtures/golden_criteria/_scenarios/elsevier_author_groups_minimal/original.xml`](../tests/fixtures/golden_criteria/_scenarios/elsevier_author_groups_minimal/original.xml)
  - [`../tests/fixtures/golden_criteria/_scenarios/provider_dom_abstract_fallback/payload.json`](../tests/fixtures/golden_criteria/_scenarios/provider_dom_abstract_fallback/payload.json)
  - `_scenarios/elsevier_author_groups_minimal` 是最小 contract scenario，不是 DOI 级真实 replay，用于锁住 Elsevier author groups 结构。
  - `_scenarios/provider_dom_abstract_fallback` 锁住“DOM abstract 恢复正文首段”分支；它不是 DOI 级真实 replay。
- 边界说明：
  - 这条规则不是要求所有 provider 都必须有统一的作者源字段。
  - 它约束的是“已识别的 provider-owned 元数据要稳定进入最终模型”，不是要求不存在的作者信息凭空生成。
  - 摘要重复去重不归本规则约束；前言摘要族顺序与去重见 [前言摘要族的顺序与去重必须稳定](#rule-stable-frontmatter-order)。

<a id="rule-short-markdown-image-alt-labels"></a>
### Markdown 图片 alt 只保留短标签

- 系统生成或重写的 Markdown 图片行必须只使用短 alt 标签；figure 输出 `Figure N` / `Figure`，table 输出 `Table N` / `Table`，listing 输出 `Listing N` / `Listing`，formula / equation 输出 `Formula`，其它图片输出 `Image`。完整 caption 必须保留在下一段或原正文 caption 中，不能塞进 `![alt]`。
- 边界说明：
  - 这条规则不删除 caption，也不改变 `Asset.heading` / `Asset.caption` 数据；它只约束最终 Markdown 图片引用行。
  - 第三方原始 Markdown 只有在项目注入图片或重写图片链接时才会被短 alt 规范化。
  - `Figure 2.2`、`Figure A.1`、Elsevier 原文 `Figura 1` 和 IEEE `Table I/II` 这类结构短标签必须保留；对象类型由内部渲染接口传递，完整图注独立呈现。
  - 本地化时优先保留当前正文出现位置的图号；同一图片文件可在不同位置对应不同图号。仅当当前 alt 缺少编号时，才使用资产 heading 补足。DDPM 原文的 Figure 13/14 与 Figure 1/6 复用文件，但图号不能被覆盖。
  - `Listing 1` 这类代码清单标签也是结构短标签；publisher 把 listing 作为 figure image 发布时不能降级成 `Figure` 或 `Image`。

<a id="rule-rewrite-inline-figure-links"></a>
### 已下载的正文图片和公式图片要改写成正文附近的本地链接

- 正文里已经有 figure、table image 或 formula image 锚点时，最终 markdown 应该尽量把远程图链接或绝对本地路径改写成当前 markdown 文件可用的本地资源链接，而且图和图之间不能误绑；只有真实存在的本地文件才能生成相对路径。未匹配本地资产的 `/cms/...` 根相对链接应使用有效的 publisher `landing_page_url` 补成完整远程 URL；没有有效 HTTP(S) 基址时保留原链接。改写后还要重新规范 Markdown 图片块边界和短 alt 标签，不能让图片和标题、正文句子或公式围栏粘在一起。
- IEEE Xplore 的 `div.figcaption` 在 provider 内转换为语义 `figcaption`，保留嵌套 JATS `fig` 中的图注；否则正文只剩图号。真实 [`TDEI 原文`](../tests/fixtures/golden_criteria/10.1109_TDEI.2024.3373549/original.html) 的 Fig. 1 图注、图片身份和原位输出由 [`IEEE 回放`](../tests/golden/test_ieee_provider_pdf_golden.py) 验证。
- Springer/Nature 的 Box 和新闻图片 `img.src` 若为 `//media...`，由对应模板在 DOM 渲染入口按同篇 `source_url` 补足协议；不改变资产清单的本地路径、full/preview 字段或下载状态，不在最终 Markdown 全局替换。补协议后仍沿用既有图片身份匹配与尺寸选择。[三篇真实来源回放](../tests/golden/test_relative_image_sources.py) 核对 `s42003-021-02908-2`、`d41586-022-01795-9`、`d41586-023-01829-w` 的三处源图地址及 provenance。
- 公式图片锚点只能按 formula 资产改写；它不能被 inline figure 注入逻辑当作 figure 占位，也不能消耗后续正文 figure 的本地资产。
- PLOS XML 的最终文件渲染按完整远程地址匹配已下载资产，保留查询参数中的对象身份；未匹配的公式必须保留原远程引用，不能通过共享的 `/article/file` 路径或文件名绑定到另一公式。[整篇部分下载回归](../tests/golden/test_plos_partial_asset_output.py) 覆盖 0/1/2/7 个公式下载完成条件。
- arXiv 源码图优先按 HTML 图片路径与源码成员唯一对应；只有 HTML 缺少地址或使用生成占位地址时，才允许高相似且唯一的图注匹配。不能按图索引或第一个剩余成员填充缺口；同一成员在原文不同位置合法复用时应全部保留。
- arXiv 源码下载记录保留 HTML 图地址作为 `original_url`，源码压缩包及成员继续记录在 `download_url`、`source_url`、`source_path`。插图按图号、来源别名及出现位置判断是否已有图片，不能全文按文件名去重。
- arXiv 带共用图号的 LaTeXML 图组按来源顺序交付图片和数据表面板。图号、共用图注与正文对整图的引用归父图，图例归图注，格内图片归表格。任一面板可见时，父图计入可见范围。表内没有独立 ID 的图片按各自来源位置绑定，相同地址可以多次出现。
- arXiv 组装保留未下载正文图，并核对最终 Markdown 图片与原始正文 figure 节点；未本地化的正文图必须进入资产验收分母。文章首页的博客、搜索等外围图标不计入正文资产。`none` 不下载资产，但文章模型仍可保留发现记录。
- arXiv 在遍历 LaTeXML 对象时原位输出算法和表格，保留源图号、程序、表格单元格和容器之后的段落。回归见 [arXiv 复核测试](../tests/golden/test_arxiv_review_regressions.py)。
- 交叉引用、图注内提到的其他图号都不构成新定义。同一地址出现在两个不同原始定义中时分别保留。已有 Markdown 的链接本地化须保留图片所在列表项和原说明，同一段提到图片也不插图。
- 代表性 HTML / XML：
  - [`../tests/fixtures/golden_criteria/_scenarios/inline_figure_link_rewrite/article.md`](../tests/fixtures/golden_criteria/_scenarios/inline_figure_link_rewrite/article.md)
  - [`../tests/fixtures/golden_criteria/_scenarios/inline_figure_link_rewrite/assets.json`](../tests/fixtures/golden_criteria/_scenarios/inline_figure_link_rewrite/assets.json)
  - `_scenarios/inline_figure_link_rewrite` 覆盖“远程图 -> 已下载本地资源 -> 本地 Markdown 链接 -> 交叉引用不误绑”的 shared contract；它不是 DOI 级真实 replay。
- 边界说明：
  - 这条规则只改写 Markdown 链接目标，不会去改普通正文里的纯文本路径。
  - 只有当系统手里确实有可用的本地资产时，才应该把链接改写成对应本地路径。
  - 已下载资产匹配优先于 publisher 远程 fallback；远程 fallback 只修复未匹配的 `/cms/...`，不把任意缺失的绝对本地路径猜成网页 URL。
  - `![Table ...]`、`![Extended Data Table ...]` 和 `![Supplementary Table ...]` 图片块不参与 figure 顺序 fallback；table image 的原位链接由 table/provider 链路维护。
  - 对 preview 降级，正文里如果仍引用 full-size 远端 URL，也必须能通过 `original_url` / `full_size_url` / `preview_url` / `download_url` / `source_url` 映射到实际保存的本地 preview 文件。

<a id="rule-markdown-inline-citation-normalization"></a>
### Markdown inline citation normalize 不能破坏非引用语义和图片块边界

- HTML-derived Markdown 保留源文献链接和原有括号、前缀及分隔；使用源 ID、别名与显式弹窗映射解析书目、图表、公式、章节及脚注目标。对象 ID 未在输出中保留时，使用已核实的来源对象地址；缺少目标的空 `#` 控件只保留文字。没有目标关系的数字引用 sentinel 继续渲染为 `<sup>...</sup>`，不把普通数字、年份范围、科学指数或图片 opener `![...]` 当作引用。
- 目标身份须在 DOM 清理或公式替换前解析。Oxford 表脚注将 `content-id` 映射到相邻的源脚注锚点；Science 使用显式 `data-xml-rid` 解析真实书目 ID。Wiley/IOP 动态书目即使不在静态 DOM 中，也保留源文给出的 fragment 并补全同篇来源 URL；Nature 摘要与正文的根相对链接均补全来源 URL。无可解析目标的脚本控件仅保留文字和上下标。
- PNAS 的源 `blockquote` 保持块引用结构；源文已有的 pullquote 内容保留。JATS 的混合 `monospace` 和 HTML 的混合 `code` 在模型中保留嵌套样式和原始空白，行内与表格输出用 HTML 表达内部强调、上下标及链接。纯文本行内代码使用 Markdown 代码跨度。JATS 同一容器内连续的纯 `monospace` 代码段合用一个围栏，保留原字符、提示符、缩进与换行，在说明段、列表或章节边界结束。
- ACS 同一源 wrapper 的可见表格分段复用分组表格表示，共用表号、题注和表注；跨系数列的模型表达式每组呈现一次，后续列使用原短列名，并保持所有数据与列归属。
- Frontiers 附件以已有 `anchor_key`、`source_href` 保留身份。共同的章节入口不构成文件去重依据。已有 supplemental-data 查询仅在文件名唯一匹配时使用直链，下载后使用本地路径。无文件入口时分别保留文件名与共同来源入口，列表并入原补充章节。
- 离线重提取仍按 Frontiers XML 中的文件声明检查附件。需要接口确认时，缺少原始响应报 `source_entry_missing`，原始响应未给出唯一地址报 `supplementary_url_unresolved`，两种情况均保留未完成状态。只有标题且无表体的 XML 表保留表对象及相应损失，不重复计入文件清单。
- 边界说明：
  - 这条规则不尝试修复 publisher 源 HTML 里语义已经损坏的 citation range；它只约束共享 Markdown normalize 层不能制造新的坏标点或破坏图片块。
  - 括号引用识别的 160 字符上限用于避免跨长段误吞普通括号内容。
  - `clean_citation_markers(text)` 保护 Markdown 链接、代码和数学内容，统一处理标点周围的空白与空行。数字引用由 `normalize_inline_citation_markdown()` 处理。Springer/Nature 的标题、链接和图注按来源 DOM 处理。
  - `<sup>` / `<sub>` 前空格由 shared inline token joiner 决定：citation sentinel 和括号脚注默认 tight；源 HTML 原本无空格的上下标邻接保持 tight；源 HTML 原本有 prose 空格时默认保留。额外收紧只允许基于通用 symbol-shape 规则，例如 signed numeric superscript after compact symbol、短单位形态的 unsigned numeric superscript、uppercase chemical-like base 的 numeric subscript，以及单字母/斜体数学符号的 numeric sup/sub；不维护单位或化学 base 白名单。
  - HTML/XML 的科学上下标不得在 provider DOM 清理、标题、摘要、图注或表格路径中展平成普通文字。Royal Society、MDPI、Science/Wiley 标题、OUP 表内 MathML、Annual Reviews 表内脚注及 Taylor & Francis 布局列表均使用现有行内／公式渲染器保留其结构；这不改变 PDF 转换边界。
  - Provider-specific reference payload、bibliography 抽取和 Crossref fallback 优先级不属于本规则。

<a id="rule-image-download-tier-diagnostics"></a>
<a id="rule-image-download-validates-real-images"></a>
### 图片下载必须验证真实图片内容

- 正文图片下载不能把 Cloudflare challenge HTML、Chrome 图片查看器壳或过小的站点图标当成论文图片保存；preview 图只有尺寸达标或 provider 明确接受，并在 `Asset.preview_accepted` 中保存该事实时，才算可接受结果。publisher 只提供的规范公式位图属于显式 accepted preview，不要求伪造 full-size tier。下载后的统一审计必须用 `filetype` 读取真实 MIME、用 `imagesize` 读取尺寸，并记录文件实际字节数和 `SHA256`，不能信任扩展名、响应头或 provider 声明值代替文件事实。
- 代表性 HTML / XML：
  - [`../tests/fixtures/golden_criteria/10.1073_pnas.2309123120/original.html`](../tests/fixtures/golden_criteria/10.1073_pnas.2309123120/original.html)
  - [`../tests/fixtures/golden_criteria/10.1126_sciadv.aax6869/original.html`](../tests/fixtures/golden_criteria/10.1126_sciadv.aax6869/original.html)
  - [`../tests/fixtures/golden_criteria/10.1126_science.abb3021/original.html`](../tests/fixtures/golden_criteria/10.1126_science.abb3021/original.html)
  - [`../tests/fixtures/golden_criteria/10.1126_science.adz3492/original.html`](../tests/fixtures/golden_criteria/10.1126_science.adz3492/original.html)
  - [`../tests/fixtures/golden_criteria/10.1126_science.adz3492/body_assets/science.adz3492-f1.svg`](../tests/fixtures/golden_criteria/10.1126_science.adz3492/body_assets/science.adz3492-f1.svg)
  - 这些样本覆盖 PNAS / Science CMS 图片直接 HTTP 请求被 challenge、只能拿到站点标记为 preview 的图片，或 preview 资产是顶层 SVG 文档时，如何区分真实故障和可接受降级。
- 边界说明：
  - `download_tier="preview"` 不是天然错误；当下载阶段判定 preview 尺寸满足阈值，或 provider 明确把该 preview 标记为可接受，并设置 `preview_accepted=true` 时，它不应写入普通 warning，也不产生 asset issue。source trail 只保留摘要诊断，不能代替该结构化字段。
  - 任意 kind 的 fallback preview 都产生 `asset_fidelity_degraded`，但不产生 `asset_download_failure`；只有 accepted preview 且无其它 issue 时，资产分面保持 `complete`，并继续满足 `preview = accepted_preview + fallback_preview`。
  - `Blank.svg` / `Blank.png` URL、零字节、异常小文件、无效真实 MIME、MIME 与扩展名不一致，以及多个不同逻辑 figure/table 共享完全相同 `SHA256`，都只是保守的 `placeholder_suspected` 信号。公式位图不使用 `tiny_dimensions` 或 `duplicate_sha256` 推断占位，因为规范表达式本来可能很小或重复；但公式仍检查 blank URL、零字节、异常小文件、无效 MIME、扩展名不符、文件缺失或不可读。审计器不会据此删除、覆盖或改写文件，也不会声称已经完成视觉语义判断。
  - 明确的下载 failure diagnostic、声明了本地路径但文件不存在或不可读，才属于确定的资产失败；这些失败仍不能把已经成功的正文内容改判成抓取失败。
  - `asset_profile=none` 时，保留下来的远程链接逐项记为 `not_requested`，不能对它们执行本地存在性失败判定；请求了对应 kind、但 no-download / artifact policy 禁止归档时记为 `not_archived`。`body` profile 不请求 supplement，`all` 才请求 supplement 和 decoration。
  - `figure`、`formula`、`table`、`supplement`、`decoration` 必须分别汇总；公式占位嫌疑不能冒充正文主图失败，主图失败也不能被公式成功掩盖。
  - 图片可用性与正文完整性是两个独立分面：preview、疑似占位、未归档或资产失败只降低资产分面；是否 fulltext 仍由正文验收规则决定。

<a id="rule-asset-download-diagnostic-fields"></a>
### 下载资产必须保留诊断字段

- 成功或失败的资产下载都要保留足够诊断信息；成功图片记录请求 profile、逻辑 kind、`download_tier`、路径、下载 URL、原始 full-size / preview 候选 URL、声明 content type、真实 MIME、实际字节数、尺寸、`SHA256` 和 provenance，失败资产保留 failure code、status、content type、snippet、reason 和 recovery 轨迹。结构化摘要必须同时给出 `requested`、`total`、`full_size`、`preview`、`failed`、`placeholder_suspected`、`not_requested`、`not_archived`，以及按 kind 的同类计数。
- 如果违反，用户只会看到笼统的 `asset_download_failure`，看不出是 full-size 被拦截、preview 可接受、supplementary 失败，还是图片真的缺失。
- 代表性 HTML / XML：
  - [`../tests/fixtures/golden_criteria/_scenarios/asset_download_diagnostics/article_payload.json`](../tests/fixtures/golden_criteria/_scenarios/asset_download_diagnostics/article_payload.json)
  - `_scenarios/asset_download_diagnostics` 锁住 CLI / model payload 的成功下载诊断字段；它不是 DOI 级真实 replay。
- 边界说明：
  - 本规则只要求诊断字段不丢失，不要求所有 provider 使用同一种远端下载实现。
  - Springer/Nature 的 `media.springernature.com/lwNN/springer-static/...` 与对应 `/full/...` 是同一远端对象的尺寸 rendition；provider 必须复用既有 full-size URL promotion 规则规范化 retry identity。成功的 `/full/...` 本地记录覆盖预览别名后只能进入一次逻辑资产验收，不能让无本地路径的 `lwNN` 别名另计为 `missing_path` 或 `asset_remote_only`；真正没有对应本地记录的远端资产仍按失败处理。
  - Browser workflow 的 retry 只覆盖网络、超时、browser context/fetch error 和 challenge 类可恢复失败；404、非目标 content type、unsupported scheme 等确定性失败不触发重试。403、429 和 5xx 只有在 reason 同时指向 challenge 或 browser fetch/context 临时失败时才重试。
  - 诊断字段不能替代用户可见内容；caption、占位和 warnings 仍由渲染规则决定。
  - EPS/TIFF 源转换失败后，如果后续 JPG/PNG 候选成功，最终资产保持成功且记录 `conversion_degraded` provenance；不能保留一个虚假的最终 asset failure。只有所有候选均失败时才计入 `failed`。
  - 旧 cache 或旧模型缺少结构化资产摘要时按“尚未审计”的空摘要读取；不能把字段缺失解释成资产完整，也不能因此拒绝反序列化。

<a id="rule-browser-primary-image-download-path"></a>
### 浏览器工作流图片下载必须使用浏览器上下文或浏览器等价请求头

- browser workflow 的正文 figure / table / formula 下载须保留文章会话与请求上下文，按单篇并发直连，符合恢复条件的失败项由浏览器串行处理，见 [资产获取](providers.md#provider-htmlxml-资产语义)。会话和线程归属见 [浏览器运行时](browser-runtime.md)；preview 是否允许由 provider 策略决定。Atypon/AMS 的 `Blank.svg` / `Blank.png` 只表示待加载占位，不能作为成功资产；候选与最终 `source_url` 必须指向真实图片响应。
- 代表性 HTML / XML：
  - [`../tests/fixtures/golden_criteria/10.1073_pnas.2309123120/original.html`](../tests/fixtures/golden_criteria/10.1073_pnas.2309123120/original.html)
- 边界说明：
  - 这条规则目前适用于 `wiley`、`science`、`pnas`、`ams`、`annualreviews`、`royalsocietypublishing`、`acs`、`iop`、`aip`、`mdpi` 的 browser workflow HTML 成功路径。
  - 它不改变 `elsevier` XML、`springer` direct HTML 或 PDF fallback 的下载语义。

<a id="rule-table-flatten-or-list"></a>
### 按来源行组和单元格关系交付表格

HTML、JATS 和 CALS 的数据表统一进入 `paper_fetch.extraction.table_grid.table_parts`。同一表题下的各个表体按来源顺序分别登记。表题、图形、表注和表体各有来源位置。保留无编号、无表头、只有表头和单列的表。原件没有提供的表头和编号不得补造。空表体标记 `table_body_missing`，即使表题或说明完整也要报告。

模型同时保留原始声明与逻辑坐标。单元格以唯一身份占位。显式空格、跨度覆盖、源行缺格和坐标冲突分别记录。表头和数据必须保持各自的单元格身份、行列位置、单位和顺序。行组内的 `rowspan="0"` 延伸至该组末尾。越界声明只能尝试截到同一行组末尾，且须验证每行等宽、无缺格、无重叠、表头引用明确，并逐项对照原始来源。直接相邻的 `tr` 单独组成隐式行组。

| 适用条件 | 文件中的表体 | 验收 |
| --- | --- | --- |
| 单层表头、无活跃跨度、无复杂块或显式表头关联 | `pipe_markdown` 保留空列，竖线按 GFM 转义，换行用 `<br>` | 逐列核对原始位置。已有的竖线转义不能被重复转义成分列符 |
| 多级表头、无表头、有效跨度、显式关联、多段、列表、图片或嵌套表等 | `semantic_html` 保留行组、物理单元格和验证过的跨度。表头 `id` 与 `headers` 成对重映射，保留合法的 `scope` | 保留各级标题和原分组行。两段 `10`、`20` 分别渲染为 `<p>10</p><p>20</p>`。公式、链接、上下标和图片单独核对 |
| 未能解释的缺格、冲突跨度、表头关系不明或超限 | 告警后输出 `<table data-grid-status="unresolved">`。按物理顺序输出全部行、值和空格，跨度声明改放 `data-source-rowspan`、`data-source-colspan` | 报告 `table_column_mapping_unresolved` 并降级。禁止用物理下标拼接表头和值。超过 1,000 行、256 列或 100,000 个槽位时停止逻辑展开，保留物理载荷 |

表格中的 FTP 文献链接保留原显示文字和地址。该引用不触发资源下载，文件访问策略保持不变。

Science [`adm9732`](../tests/fixtures/golden_criteria/10.1126_sciadv.adm9732/original.html) 尾部的 `rowspan="4"` 按行组恢复为 3，七列结构完整，共享的统计量只出现一次。[`abj3309` 的早期快照](../tests/fixtures/golden_criteria/10.1126_sciadv.abj3309/acquisition/source-completion-2026-09-18/001-browser_rendered_dom.html) 中表 3 末行只有两个源单元格。Science 单行表头、无跨度的简单表仅在最后一行恰缺一个尾格时允许在管道表中保留空位，并附来源缺格说明，模型仍记 `Missing`。

原始文件、锚点、角色和物理行数见[表格证据清单](v11-table-evidence.tsv)。[共享网格测试](../tests/unit/test_table_grid.py)覆盖结构边界，[原件回放](../tests/golden/test_table_evidence.py)逐项核对模型和输出切片。

<a id="rule-xml-table-groups"></a>
### CALS 多个 `tgroup` 必须按各自列定义独立渲染

每个 `tgroup` 使用本组的 `cols`、`colspec`、`spanspec`、`colname`、`namest`、`nameend`、`morerows` 和原始行组，分别校验坐标。多组共享同一表的编号、标题、说明和脚注。保留 `(a) WBGT` 等分组标题的原始位置和跨度。某组发生冲突时仅该组以未决方式交付。没有 `tgroup` 的 JATS 表使用原始 `tr` 行组。

[Elsevier 双表体原件](../tests/fixtures/golden_criteria/10.1016_j.apgeog.2012.04.006/original.xml)的两组各有 6 行和 21 行，列宽不同。[三表体原件](../tests/fixtures/golden_criteria/10.1016_j.envres.2018.12.059/original.xml)按 WBGT、T、AT 顺序各有 21 行。PLOS 的 `alternatives` 中同属一个表对象的结构化表和图形都须登记，未请求图片下载也须交付已取得的结构化表体。

<a id="rule-html-list-marker-rendering"></a>
### HTML 和 XML 列表的项目符号与边界

- 无序列表的显式标签若全部为圆点 `•` 或缺省，Markdown 每项只显示一个项目符号。模型保留 XML 原标签。混合标签、数字标签和段落中的圆点仍按原义保留。
- 同一章节或列表项内，相邻的这类无序列表交替使用 `-` 和 `+`，避免 CommonMark 将两组内容合并。子列表在自己的层级判断相邻关系。
- arXiv 的 LaTeXML 项目标记若以 MathML 同时给出符号与 TeX 注释，只读取可见符号。该规则不处理列表正文中的公式。

- 已选正文中的 HTML 列表和 ARIA 列表按原序保留条目。普通包装中的条目仍归属于该列表，条目之间的独立说明保留原位，不占用条目编号。嵌套列表的可见序号只用于它所属的条目。

- IEEE 等 HTML 来源的十进制项目标签在有序列表中直接作为 Markdown 编号，子列表及续段随父项缩进。无序列表中的显式数字标签作为可见文字保留。

- 列表项若已经由提取阶段生成 Markdown，应直接消费该表示，保留其中公式、链接、强调与上下标，不能再按普通字符数据转义。

- HTML `<ol>` 应渲染为 Markdown `1. item` / `2. item` 编号列表，不能先把 LaTeXML 或 publisher 的可见 item marker 当正文，再额外套一层 bullet，形成 `- 1.` 后接正文的坏列表；HTML `<ul>` 应保留 Markdown `- item` bullet，但要去掉条目开头由上游 HTML 显式输出的 `•` / `◦` / `▪` 这类无序列表 marker，不能形成 `- •` 后接正文的双 marker。
- 代表性 HTML / XML：
  - [`../tests/fixtures/golden_criteria/10.48550_arxiv.2605.06556v1/original.html`](../tests/fixtures/golden_criteria/10.48550_arxiv.2605.06556v1/original.html)
  - [`../tests/fixtures/golden_criteria/10.48550_arxiv.2605.06665v1/original.html`](../tests/fixtures/golden_criteria/10.48550_arxiv.2605.06665v1/original.html)
  - [`../tests/fixtures/golden_criteria/10.48550_arxiv.2605.06667v1/original.html`](../tests/fixtures/golden_criteria/10.48550_arxiv.2605.06667v1/original.html)
  - 这些样本能证明 arXiv official HTML 中 `ol.ltx_enumerate` 的 visible `ltx_tag_item` 需要被去掉，并由 Markdown 有序列表 marker 表达顺序；`ul.ltx_itemize` 中可见的 bullet 字符也只能作为 HTML marker 处理，不能作为正文残留。
- 边界说明：
  - 本规则只约束列表 marker 的 Markdown 语义，不要求重建复杂嵌套列表版式。
  - 无序列表不能因此被改成编号列表。
  - 只清理列表条目开头的已知无序 marker 字符；正文中非列表位置的真实 bullet 字符必须保留。

<a id="rule-arxiv-figure-panel-alt-labels"></a>
### arXiv panel figure 缺 caption 时用 DOM 短标签作 alt

- arXiv official HTML 中 panel figure 可能没有自己的 `figcaption`，并且图片只有 `alt="Refer to caption"` 这类占位文本；最终 Figures 附录的图片 alt 不能退化成泛化的 `Figure`，而应在 caption 缺失时从 LaTeXML DOM id 推出结构短标签，例如 `S4.F2.2` 渲染为 `Figure 2.2`。
- 代表性 HTML / XML：
  - [`../tests/fixtures/golden_criteria/10.48550_arxiv.2605.06598v1/original.html`](../tests/fixtures/golden_criteria/10.48550_arxiv.2605.06598v1/original.html)
- 这个样本能证明 `S4.F2.2` / `S4.F5.6` 这类 captionless panel figure 需要用 DOM id 生成短标签并作为正文图片 alt，同时 `Refer to caption` 不能进入 Markdown 或 asset caption。
- 边界说明：
  - 这条规则不要求重建上游 HTML 缺失的 panel caption，也不从父 caption 拆分或猜测子图语义。
  - `Figure 2.2` 是结构短标签，可用于 Markdown image alt；它不是论文作者提供的 caption。
  - arXiv HTML 的 Markdown 图片 alt 优先使用 `Figure N` / `Figure N.M` 这类短标签；长 caption 保留在正文 caption 或 asset caption 中，不塞进 alt。

<a id="rule-arxiv-multi-image-figure-captions"></a>
### arXiv 一个 figure 内的多图多 caption 必须逐张保留

- LaTeXML 会把多个主图和多个 `figcaption` 放进同一个 `<figure>`，例如同一个 DOM 节点里连续出现 `Figure 9` / `Figure 10` 或 `Figure 11` / `Figure 12` / `Figure 13`。资产抽取必须按图片顺序产出多条 figure asset，正文 Markdown 也必须把多个 caption 渲染成独立块，并把可匹配的图片链接原位内联到对应 caption 附近。
- 代表性 HTML / XML：
  - [`../tests/fixtures/golden_criteria/10.48550_arxiv.2605.06665v1/original.html`](../tests/fixtures/golden_criteria/10.48550_arxiv.2605.06665v1/original.html)
  - 这个样本能证明同一 `Figure 2` caption 下的 `x2.png` / `x3.png` 都应作为正文主图资产保留。
  - [`../tests/fixtures/golden_criteria/10.48550_arxiv.2605.06667v1/original.html`](../tests/fixtures/golden_criteria/10.48550_arxiv.2605.06667v1/original.html)
  - 这个样本能证明同一 LaTeXML figure 中的 `Figure 9` / `Figure 10` 和 `Figure 11` / `Figure 12` / `Figure 13` 必须拆成独立 caption 与独立图片资产。
- 边界说明：
  - 多张图片共享同一个 caption 时，每张图片都应使用自身 asset URL 和 `Figure N` / `Figure N.M` 短 alt；caption 仍保留为正文文本，不复制进 alt，也不能为每张图片重复扩写一遍。
  - 资产顺序、父 figure id、图片 id 都应保留，便于后续下载诊断和本地链接改写。
  - arXiv HTML extraction diagnostics 需要记录 `inline_figure_image_count`、`inline_figure_asset_match_count` 和 `inline_figure_asset_miss_count`，便于区分已原位消费的图片和只能走尾部 fallback 的资产。

<a id="rule-arxiv-article-dom-body-heading-hints"></a>
### arXiv 的正文标题按 LaTeXML 文章结构保留

arXiv 官方 HTML 从 `article.ltx_document` 读取研究内容。每个章节直接在 `Section` 中记录标题、角色、级别、位置和来源。摘要、书目、数据与代码可用性声明按各自角色保留。论文外的浏览量、引文面板及站点导航不进入正文。

书目前连续的无号声明中，文章直属的 `Acknowledgment` 或 `Impact Statement` 若由标题与唯一声明段组成，按原顺序独立归入文后。正文中的同名标题、编号节和嵌套小节保留原角色。

[LaTeXML 原件](../tests/fixtures/golden_criteria/10.48550_arxiv.2605.06667v1/original.html)中的 `Metrics.` 位于实验部分，是其下 `Table 1` 和指标说明的正文小标题。[来源范围测试](../tests/golden/test_arxiv_provider.py)还在相同结构外加入了题为 `Metrics` 的站点侧栏，核对两个标题的不同归属。

<a id="rule-arxiv-html-artifact-cleanup"></a>
### arXiv LaTeXML HTML 伪影不能泄漏到最终 Markdown

- arXiv official HTML 路径需要清理明确的 LaTeXML 转换伪影，包括 `Refer to caption` 图片占位 alt、重复 footnote marker、裸 `****` 表格标题、`Column N` 占位表头、重复分组行、可见 list marker、普通 prose 的源 HTML 硬换行和仅表示未定义宏的 LaTeXML 错误节点；公式内部命令不在此清理范围。
- 代表性 HTML / XML：
  - [`../tests/fixtures/golden_criteria/10.48550_arxiv.2605.06665v1/original.html`](../tests/fixtures/golden_criteria/10.48550_arxiv.2605.06665v1/original.html)
  - 这个样本覆盖 footnote marker、空 label 表格、首行标题推断和多图 caption。
- 边界说明：
  - 清理只针对确定的转换伪影；真实正文中的强调、项目符号、脚注内容、表格数据、display math、代码块和独立图片块必须保留必要换行。
  - official HTML 缺失的内容不从 PDF 猜测重建。

<a id="rule-stable-frontmatter-order"></a>
### 前言摘要族的顺序与去重必须稳定

- teaser、`Significance`、`Structured Abstract`、`Abstract` 这类前言摘要块一旦已经被识别出来，就必须在最终 markdown 里按阅读顺序稳定出现，不能重复注回正文；只有在确实需要把前言和正文切开时，才插入一次 `## Main Text`。
- 代表性 HTML / XML：
  - [`../tests/fixtures/golden_criteria/10.1126_science.abp8622/original.html`](../tests/fixtures/golden_criteria/10.1126_science.abp8622/original.html)
  - 这个样本能证明 Science frontmatter 里的 teaser、`Structured Abstract`、`Abstract` 和正文边界需要稳定保留。
- 边界说明：
  - 这条规则不是要求所有文章都必须同时出现 teaser、`Significance`、`Structured Abstract` 和 `Abstract`。
  - 它约束的是“已识别前言块的顺序、去重和正文边界”，不是要求每个 publisher 都使用同一套标题名称。

<a id="rule-keep-parallel-multilingual-abstracts"></a>
### 并行多语言摘要要并存，单语非英文正文不能被误删

- 如果页面或 XML 里明确存在并行的多语言摘要块，就要把它们都保留下来；如果只有单语的非英文摘要或正文，也必须原样保留，不能因为语言过滤把整篇文章删空。
- 代表性 HTML / XML：
  - [`../tests/fixtures/golden_criteria/10.1111_gcb.16386/bilingual.html`](../tests/fixtures/golden_criteria/10.1111_gcb.16386/bilingual.html)
  - [`../tests/fixtures/golden_criteria/10.1007_s13158-025-00473-x/bilingual.html`](../tests/fixtures/golden_criteria/10.1007_s13158-025-00473-x/bilingual.html)
  - [`../tests/fixtures/golden_criteria/10.1016_j.edumed.2018.09.002/original.xml`](../tests/fixtures/golden_criteria/10.1016_j.edumed.2018.09.002/original.xml)
  - 这些样本覆盖 Wiley、Springer 和 Elsevier 的稳定双语摘要场景；其他 provider 的并行摘要直接见对应测试。
- 边界说明：
  - 这条规则只约束结构上已经能识别为并行语言变体的块，不承诺自动识别所有翻译关系。
  - 它也不是说站点里的所有语言切换器、导航文案或重复 chrome 文本都要保留。

<a id="rule-keep-data-availability-once"></a>
### 保留数据与代码可用性声明，单独计算正文充分性

来源结构明确指向可用性声明时，章节按原文保留一次。数据可用性归入 `data_availability`，代码或软件可用性归入 `code_availability`，混合声明保留完整标题和内容。这两类声明均不计入正文充分性。HTML 提取直接使用来源章节和正文段落证据，纯文本评估仍可按传入的标题和声明顺序匹配章节提示。

- 代表性 HTML / XML：
  - [`../tests/fixtures/golden_criteria/10.1073_pnas.2309123120/original.html`](../tests/fixtures/golden_criteria/10.1073_pnas.2309123120/original.html)
  - 这个样本能证明 PNAS 的 `Data, Materials, and Software Availability` 需要单独保留且不能重复。
  - [`../tests/fixtures/golden_criteria/10.1038_s43247-024-01885-8/original.html`](../tests/fixtures/golden_criteria/10.1038_s43247-024-01885-8/original.html)
  - 这个样本能证明 Springer / Nature HTML 里的 `Data availability` 与 `Code availability` 都需要从正文外 back matter 补回。
  - [`../tests/fixtures/golden_criteria/10.1016_j.rse.2025.114648/original.xml`](../tests/fixtures/golden_criteria/10.1016_j.rse.2025.114648/original.xml)
  - 这个样本能证明 Elsevier XML 的 `ce:data-availability` 与普通 `Code availability` section 都需要归入共享 availability kind。
  - [`../tests/fixtures/golden_criteria/_scenarios/availability_body_metrics/code_availability.md`](../tests/fixtures/golden_criteria/_scenarios/availability_body_metrics/code_availability.md)
  - [`../tests/fixtures/golden_criteria/_scenarios/section_hints_availability/article.md`](../tests/fixtures/golden_criteria/_scenarios/section_hints_availability/article.md)
  - [`../tests/fixtures/golden_criteria/_scenarios/section_hints_availability/section_hints.json`](../tests/fixtures/golden_criteria/_scenarios/section_hints_availability/section_hints.json)
  - 两个 `_scenarios/` 目录是纯文本对照。其一核对仅有摘要和代码声明的文档按摘要级交付并保留声明，其二核对字典及对象形式的提示按明示顺序匹配标题。
- 边界说明：
  - 这条规则不是要求所有 back matter 都必须保留；`Acknowledgements`、`Research Funding`、`Statement of Competing Interests`、`Electronic Supplementary Material` 这类结构标题会归入 back matter / supplementary 语义，不计入正文充分性。具体站点许可组件中的 `Permissions` 和 `Open Access` 可归入 auxiliary / chrome，见 [出版社站点 UI 噪声不能泄漏进最终 markdown](#rule-filter-publisher-ui-noise)。
  - 它只约束“已经被结构信号识别成 availability 的内容”；如果上游只剩普通标题文本且没有结构信号，仍可能先按一般正文节处理。
  - 结构信号优先于单一 DOI 现象；fixture 只是证明样本，不构成 DOI 或 publisher 特判。

<a id="rule-availability-section-kind-mapping"></a>
<a id="rule-availability-excluded-from-body-metrics"></a>
<a id="rule-section-hints-normalize-availability"></a>
<a id="rule-keep-headingless-body-flat"></a>
### 无节标题正文必须保持扁平

- 当文章正文本来就直接以连续段落展开、没有可靠的 body heading 时，组装和渲染阶段不能人为包一层重复标题、`## Full Text` 或同义伪节；如果需要区分前言和正文，最多只插入一次 `## Main Text` 作为边界。
- 代表性 HTML / XML：
  - [`../tests/fixtures/golden_criteria/10.1126_science.aeg3511/original.html`](../tests/fixtures/golden_criteria/10.1126_science.aeg3511/original.html)
  - 这个样本能证明无显式正文小节时，文章正文应保持扁平展开而不是被包成伪章节。
- 边界说明：
  - 这条规则不是说 `## Main Text` 永远不能出现。
  - 它约束的是“没有可靠正文节标题时不要硬造一层节结构”，不是禁止在前言和正文之间加一个必要的边界标题。

<a id="rule-preserve-subscripts-in-headings"></a>
<a id="rule-preserve-inline-semantics-in-body-and-tables"></a>
### 正文、标题和表格里的行内语义格式不能被打平或拆裂

- 标题、节标题、frontmatter、正文段落、图表 caption 和 Markdown 表格单元格里已经识别出的上下标、斜体变量、变量下标和 inline MathML operator，必须先保留为 text / citation / sup-sub / math / br 等结构化 inline token，再由 shared joiner 或 provider-owned inline renderer 统一决定空格；不能在清洗或渲染时被打平成普通空格文本，也不能被错误地拆成断开的 token。行内 HTML spacing 只在 citation、括号脚注和高置信 symbol-shape tight 场景收紧，默认保留 prose 空格。
- 代表性 HTML / XML：
  - [`../tests/fixtures/golden_criteria/10.1126_science.abp8622/original.html`](../tests/fixtures/golden_criteria/10.1126_science.abp8622/original.html)
  - 这个样本能证明 frontmatter / summary / main text 里的 `CO<sub>2</sub>` 和 `log<sub>10</sub>` 需要保持原有上下标语义。
  - [`../tests/fixtures/golden_criteria/10.1073_pnas.2406303121/original.html`](../tests/fixtures/golden_criteria/10.1073_pnas.2406303121/original.html)
  - 这个样本能证明 PNAS 表格单元格和正文里的上下标、变量符号、单位格式需要保持原有行内语义。
  - [`../tests/fixtures/golden_criteria/10.1175_aies-d-23-0093.1/original.html`](../tests/fixtures/golden_criteria/10.1175_aies-d-23-0093.1/original.html)
  - [`../tests/fixtures/golden_criteria/10.1175_jpo-d-23-0234.1/original.html`](../tests/fixtures/golden_criteria/10.1175_jpo-d-23-0234.1/original.html)
  - 这些 AMS 样本能证明正文短下标、caption MathML 和图注上下标不能退化成 `νn`、`ϕ 2` 或紧贴 prose 括号。
- 边界说明：
  - 这条规则只约束已经识别成行内语义的内容，不承诺对复杂公式、整段 MathML 或所有数学符号做完整排版。
  - 它也不是说所有英文字母组合都必须自动识别成变量加下标。
  - AMS 的 `inline-formula` 常把真实 MathML 放在 `script[type="math/mml"]`，caption 和正文也常包含斜体变量、连续下标和上下标后的 prose 括号；AMS 归一化必须先暴露这些结构，再交给 AMS 专用 inline renderer 和共享公式转换器。

<a id="rule-ams-footnotes-stay-linked-to-body-markers"></a>
### AMS/BAMS 脚注必须集中在 Footnotes 小节

- AMS/BAMS HTML 中 `.footnoteGroup` 里的正文脚注要作为正文说明区的一部分集中输出，而不是在正文末尾散落成无标题 URL 或孤立段落。正文中的 `<sup>n</sup>` 标记必须保留，脚注条目使用 `<sup>n</sup> text`。
- 代表性 HTML：
  - [`../tests/fixtures/golden_criteria/10.1175_bams-d-24-0223.1/original.html`](../tests/fixtures/golden_criteria/10.1175_bams-d-24-0223.1/original.html)
- 边界说明：
  - 这条规则只处理 AMS/BAMS 显式脚注组，不把 References、Acknowledgments、Data availability 或普通 URL 段落识别成脚注。

<a id="rule-readable-equation-caption-spacing"></a>
### 公式块和图注句子的块间距必须可读

- `**Equation n.**` 和对应的 `$$...$$` display math 之间必须保持稳定的块级换行，公式后的解释句和 figure caption 的后续句子也不能被粘成一整块坏文本。
- 代表性 HTML / XML：
  - [`../tests/fixtures/golden_criteria/10.1126_science.adp0212/original.html`](../tests/fixtures/golden_criteria/10.1126_science.adp0212/original.html)
  - 这个样本能证明公式标签、display math、解释句和 figure caption 之间都需要稳定的块边界。
- 边界说明：
  - 这条规则不保证公式语义一定完全正确。
  - 它约束的是“公式块和图注句子的可读边界不能坏掉”，不是对编号体系或数学求值做承诺。

<a id="rule-preserve-formula-image-fallbacks"></a>
### HTML 公式图片 fallback 必须保留并进入资产链路

- 每个公式仅按其所属源节点和对应图片关系计一次。预览与原图共享身份，不同节点即使使用同一 URL 也分别计数。结构化表达成功时不计备用图片。原生图片继续计入 `formula_fallback_count`。仅在本地文件通过真实性、占位图及质量审计后免除此项降级，严格原图要求和其他质量规则独立生效。空 MathML、仅有展示字形或来源不明的图片保守降级。图片索引与公式诊断保留 `formula_source` 和 `formula_local`，旧数据缺少证据时不提升等级。
- AMS 在图注和表注转成文字前保留公式节点的身份及候选，弹窗原图与同一容器的预览图合并。Wiley 优先恢复同节点 MathJax 原始 MathML，仅在同一次导航的主文档响应通过身份与访问检查且官方图片一一对应时补齐空表达。
- HTML 中的 MathML、publisher fallback span、inline equation image 和 display equation image 要尽量转成可读公式；如果 MathML 无法转换或公式本来只以图片存在，就保留 `![Formula](...)`，并把它作为 `kind="formula"` 的正文资产候选进入下载和本地链接改写流程。
- Annual Reviews 的 `.disp-formula img` 根相对路径按原文 URL 补成绝对链接，保留正文编号及位置。新样本 [`annurev-control-090419-075625`](../tests/fixtures/golden_criteria/10.1146_annurev-control-090419-075625/original.html) 的公式 1、2 是 GIF，[`专项回放`](../tests/golden/test_annualreviews_provider.py) 验证链接和身份；人工转录见同目录 `reviewed-equations.json`，不宣称 OCR 或 LaTeX 转换。
- Annual Reviews 图注子树的公式图片只在图注内渲染，不作为该 figure 的独立主图再次枚举；渲染副本预先保留图注 Markdown，原 DOM 仍供公式资产发现使用。不按全文 URL 去重，其他源对象中合法复用的图片仍按源次数保留。`annurev-control-090419-075625` 的全部 128 幅独立公式图片（含 Figure 3 图注 124–127）、主图源顺序与 138 条书目见 [`对象回归`](../tests/golden/test_annualreviews_object_ownership.py)。
- display formula 的候选优先级必须是：可转换的 MathML / 显式 TeX、公式图片、非编号可见文本、`[Formula unavailable]`。`(1)`、`Equation 1.` 这类编号只属于 equation label，不能冒充 LaTeX，也不能抢在已有公式图片之前生成 `$$ (1) $$` 伪公式。
- 已经形成的完整 `$$ ... $$` display-math 块属于 Markdown 辅助块，正文后处理不能再用“短全大写 front matter”启发式把它删除；单独的 `$$` 围栏仍按原有块边界规则处理。
- 公式图片 URL 中的强信号（如 `_IEqN_HTML`、`_EquN_HTML`、`math-*`）优先于 figure-context 排除，即使裸公式图片位于 figure caption 中也必须进入 formula 资产链路；只有 URL 没有公式信号时，figure / Silverchair figure wrapper 才用于避免把普通正文图按文件名、alt/title 或 caption 中的 `Equation` 误判为公式。
- 只有公式 bitmap 候选且 publisher 没有更大版本时，下载结果继续如实记录 `download_tier="preview"`，同时设置 `preview_accepted=true`；它不伪装成 full-size，也不单独产生 `asset_fidelity_degraded`。
- 代表性 HTML / XML：
  - [`../tests/fixtures/golden_criteria/10.1111_gcb.15322/original.html`](../tests/fixtures/golden_criteria/10.1111_gcb.15322/original.html)
  - [`../tests/fixtures/golden_criteria/10.1111_gcb.16011/original.html`](../tests/fixtures/golden_criteria/10.1111_gcb.16011/original.html)
  - [`../tests/fixtures/golden_criteria/10.1038_nature12915/original.html`](../tests/fixtures/golden_criteria/10.1038_nature12915/original.html)
  - [`../tests/fixtures/golden_criteria/10.1038_nature13376/original.html`](../tests/fixtures/golden_criteria/10.1038_nature13376/original.html)
  - 这些样本分别覆盖 Wiley 无标签与有 `(N)` 标签的 fallback formula image、早期 Nature display equation 图片 `_EquN_HTML.jpg` 和早期 Nature inline equation image `_IEqN_HTML.jpg`。
- 边界说明：
  - 这条规则不是保证所有 HTML 公式都能转成 LaTeX；保留公式图片 fallback 是正确输出。
  - 只有编号而没有可转换结构、公式图片或其它公式文本时，应保留 equation label 并明确输出 `[Formula unavailable]`，不能根据编号猜造表达式。
  - Nature display equation 结构 `c-article-equation` / `c-article-equation__content` 和 `_Equ1_HTML.jpg` 这类 URL 必须渲染为 `![Formula](...)` 并进入 `kind="formula"` 资产链路；其中 publisher-specific class / selector 只通过 `ProviderHtmlRules` 和显式 `noise_profile="springer_nature"` 生效，不进入 generic 默认 token。
  - 只有看起来属于公式容器、公式 URL、公式 fallback 属性或公式 alt/title 的图片才进入公式资产链路，普通 `FigN_HTML` 正文图片仍按 figure/table 处理。
  - 普通 figure 的文件名或图注只是提到 equation 时仍属于 figure；figure caption 中显式命中 `math-N`、`_IEqN` 或 `_EquN` 的图片才覆盖 figure-context 排除。

<a id="rule-formula-latex-normalization"></a>
### 源 TeX 保真与 MathML 转换边界

- 内部 MathML renderer 在相邻节点拼接处保留 TeX 控制词边界：`∫` 后接 `SMB`、`D` 或 `∑` / `∬` / `∞` 后接 `x`，分别输出 `\int SMB`、`\int D`、`\sum x`、`\iint x`、`\infty x`；嵌套行、根式和表格单元同样适用。不得对已经成形的源 TeX 按命令前缀猜拆，变量与源节点顺序保持不变。
- MathML 叶节点中的字面 `%` 必须转义，不能变成 TeX 注释；源 TeX 的注释语义不据此重写。HTML 的块级公式以独占行的 `$$` 保留到最终渲染，不能在 inline token 空白压缩时退化为行内公式；列表中的公式续行按项目缩进。arXiv `ltx_eqn_cell` 明确建立块级公式上下文，即使其内部 MathML 标为 `display="inline"`；纯货币数值（例如 `\$75`）保留为转义的普通文本；其它行内 TeX 含美元符号（包括单独 `\$` 和文本参数里的 `$…$`）时，共享渲染入口使用比内部最长连续美元符号串更长的外层定界，保持原始 TeX 与行内位置，不改写内部定界符。
- HTML、XML、arXiv 和 Atypon 的公式统一按“源 TeX → MathJax 校验 → 必要时同节点 MathML 转换 → 再校验”选择。源 TeX 通过时原样保留内部内容；失败时只使用同一公式节点唯一可配对的 MathML，不猜选多节点配对。转换副本移除 annotation、alttext 等 TeX 提示，原始捕获不变；沿用既有后端顺序，转换输出须通过 MathJax 编译及 SVG 排版。全部失败时保留原 TeX 和失败诊断；无源 TeX 时沿用图片、文字、缺失回退。PDF 转换结果不进入此流程。
- arXiv 仅对同一节点的唯一 MathML 和最终 TeX 在同一次 MathJax 排版中产生的辅助 MathML 作比较。按操作数保留符号顺序、上下标、根式、分数、矩阵行列、定界符和字形变体。无语义的行包装及间距可以不同。未识别的样式、图形依赖、配对不明和校验失败均不能解除降级。
- `formula_diagnostics` 每条转换可有 `equivalence`。仅 `equivalent` 且有结构摘要、校验通过、无样式损失的条目可以解除该处降级。原 TeX、错误、后端、最终表达和计数保留。旧数据缺少证据时仍降级，其他未通过的公式继续影响全篇判级。仅 arXiv 注册该比较。原生位图仍按文件审计判定。
- `normalize_latex()` 只处理公式外侧空白和成对数学定界符；HTML 入口另外识别 Oxford `|$…$|` 包装。内部命令、字符、空格、注释换行、零宽间距和反斜杠原样保留，包括 `\up…`、`\mspace`、`\unicode`、`\mathop`、`\begin{equation}` 等环境；不添加 `\limits`，不改写字符别名。
- 公式复用原始 Markdown token 保护机制，避开正文、引用清理和最终文章组装中的空白压缩；列表续行缩进、表格的 `<br>` 与竖线转义仍按 Markdown 容器要求编码。
- MathML 后端转换产物修正仅适用于私有 MathML 转换入口，例如后端拆分标识符、标识符中转义的下划线及空 delimiter；源 TeX 不经过该入口。MathML 生成合法 TeX 必需的分组、字面字符转义和控制词边界继续保留。
- MathJax 4.1.3 纳入公式工具与离线包，预载既有扩展以及 `bbm`、`textcomp` 和本地 bbm 字形；不启用 `noerrors`、`noundefined`，不增加公式宏别名。唯一引擎源码是 `resources/formula/mathjax_engine.mjs`，LitRoot 副本由 `scripts/sync_mathjax_engine.py` 生成并检查内容一致性。Node worker 按文档维护宏，结束时清理。质量结果 `semantic_losses.formula_diagnostics` 记录节点、原 TeX、最终 LaTeX、校验错误、转换后端及样式降级，并复用公式 fallback 计数与 warning。Markdown 只保存最终 LaTeX，不嵌入 MathML 或增加旁车文件；检查器与 LitRoot 使用同源引擎。旧 Markdown 没有同节点 MathML 时须从存档源重新提取，阅读器不猜修。
- HTML MathML 的 `merror` 仅保留源中仍可读取的子结构（包括分数、指数及括号），不猜补或宣称修复上游公式；转换结果保留原始 `raw_mathml`，OUP 另在提取诊断与文章 warning 中保留源 `merror` 数量。
- `mspace` 的已知尺寸在真实转换 backend 入口统一保护并恰一次恢复：物理单位直接保留（例如 `40pt` → `\hspace{40pt}`），`em`/`ex` 保持相对单位，CSS `px` 按 `0.75bp` 换算；不能把 `pt` 当 `em` 生成异常 `mu` 间距。命名数学间距保留对应 `mu`，未知单位沿用既有转换行为。预处理复用有界安全 MathML 解析；标记恢复失败不得泄漏标记或静默删去间距。
- 两项真实全文回放见 [`../tests/golden/test_mathml_semantics.py`](../tests/golden/test_mathml_semantics.py)：OUP `btaa153` 与 PNAS `2310157121` 分别通过已安装的 `texmath` 和 `mathml-to-latex` backend；最小实际进程边界归 integration，尺寸及安全边界归 unit。
- 源 TeX 保留、空 TeX 回退及容器组装边界见 [`../tests/unit/test_source_tex.py`](../tests/unit/test_source_tex.py) 和 [`../tests/unit/test_formula_conversion.py`](../tests/unit/test_formula_conversion.py)。代表性原始表达保存在 [`../tests/fixtures/golden_criteria/_scenarios/formula_latex_normalization/samples.json`](../tests/fixtures/golden_criteria/_scenarios/formula_latex_normalization/samples.json)；它是最小片段，不是 DOI 级真实 replay。
- 这条规则不承诺所有 MathML 都能转换成功；失败占位和 provider-specific inline/display 行为由具体公式渲染规则约束。

## Springer

Nature 新闻图注用 margin 样式将说明与 Credit 分开时，纯文本输出保留这个显式间隔，避免句号与 Credit 粘连；仅作用于图注对应的样式节点。

Springer 的 `Ethics compliance` / `Ethics statement` 若在 DOM 中属于 Methods（或 Materials and methods / Methodology）section，须保留为正文小节，完整保留机构、许可编号、数字及相邻节顺序。章节角色取自 Methods 祖先节点。页尾 Ethics declarations 和 Competing interests 仍归入文后信息。真实两篇全文及同名页尾边界见 [`../tests/golden/test_science_springer_source_boundaries.py`](../tests/golden/test_science_springer_source_boundaries.py)。

提前发布通知页若只有摘要、无充分 HTML 正文，应进入既有 PDF 回退；通知本身不构成正文。真实 `s41419-026-09210-1` 回归验证 PDF 候选与目标身份传递，不将 PDF 转换质量纳入验收。

- 不适用 / 部分适用说明：
  - [浏览器工作流图片下载必须使用 shared browser 主链路](#rule-browser-primary-image-download-path) 不适用于 Springer direct HTML；Springer 图片下载走 direct HTML 资产链路。
  - [前言摘要族的顺序与去重必须稳定](#rule-stable-frontmatter-order) 只在 Springer/Nature 页面暴露可识别 frontmatter 结构时适用，不要求所有 Springer 页面生成前言族。

<a id="rule-springer-chrome-heading-normalization"></a>
<a id="rule-springer-article-root-chrome-pruning"></a>
### Springer article root 必须避开站点 chrome

- Springer / Springer Nature HTML 提取必须先选到可信 article root，再剪掉保存文章、期刊 CTA、Aims and scope、Submit manuscript、重复标题块、`About this article` / 权限许可等站点 chrome；已确认属于论文的致谢、可得性、作者贡献及其他声明按其原始位置和角色保留；标题本身不能决定排除范围。
- 代表性 HTML / XML：
  - [`../tests/fixtures/golden_criteria/10.1007_s10584-011-0143-4/article.html`](../tests/fixtures/golden_criteria/10.1007_s10584-011-0143-4/article.html)
  - [`../tests/fixtures/golden_criteria/10.1007_s13158-025-00473-x/bilingual.html`](../tests/fixtures/golden_criteria/10.1007_s13158-025-00473-x/bilingual.html)
  - 这两个样本分别覆盖 Springer classic chrome 泄漏，以及双语摘要后进入正文时不能重复标题和 CTA。
- 边界说明：
  - 这条规则过滤的是站点框架和操作入口，不是删除论文正文里自然出现的相同词面。
  - Creative Commons 许可剪枝必须命中真实 `creativecommons.org/licenses/...` 链接，并且不能因为子节点有许可链接而删除 `article` / `main` / `body` 这类正文根节点。
  - `springer_nature` 是显式注册的 shared noise profile；未迁移模板调用 shared Markdown cleanup 时使用该 profile。已识别的 Nature 与 SpringerLink 研究模板传递来源章节，跳过这一清洗。

<a id="rule-springer-numbered-heading-spacing"></a>
### Springer 编号标题必须规范空格

- Springer / Springer Nature HTML 中由多个 inline span 拼出的编号标题，最终必须渲染成带空格的真实标题。
- 代表性 HTML / XML：
  - [`../tests/fixtures/golden_criteria/10.1007_s10584-011-0143-4/article.html`](../tests/fixtures/golden_criteria/10.1007_s10584-011-0143-4/article.html)
  - 这个样本覆盖 Springer classic 编号标题由 inline span 拼接时的空格规范化。
- 边界说明：
  - 它不要求所有编号标题都改写成某个统一编号体系，只要求已存在的编号和标题文本不能粘连或重复。

<a id="rule-nature-main-content-direct-children"></a>
<a id="rule-springer-main-content-direct-children"></a>
### Springer / Nature main-content 必须按直接子节点顺序进入正文

- 从已确认的主栏按源顺序遍历直接子节点。处理一个容器后继续处理其兄弟，包括直接挂在主栏下的段落、标题和图。Matters Arising 的正文段落与 `Reporting summary` 按各自在原页中的位置交付。
- 代表性 HTML / XML：
  - [`../tests/fixtures/golden_criteria/10.1038_s41586-020-1941-5/original.html`](../tests/fixtures/golden_criteria/10.1038_s41586-020-1941-5/original.html)
  - [2018 无 section 正文块原文](../tests/fixtures/golden_criteria/10.1038_s41556-018-0103-6/acquisition/requested-templates-2026-09-16/article-response.html)
  - [2019 Methods 内 Reporting summary 与正文外 Data availability 原文](../tests/fixtures/golden_criteria/10.1038_s41467-019-11472-7/acquisition/requested-templates-2026-09-16/article-response.html)
  - 真实 replay 分别覆盖正文 div 顺序和 Methods 内 Reporting summary；以各篇自然结构为准，不要求 Main、Data availability、Reporting summary 同级共存。
- 边界说明：
  - 已有 Matters Arising、2018 无 section 正文及 2018–2019 完整正文回放；提取和最终渲染均须保留各自的自然顺序。
  - 结构信号优先于单一 DOI：规则看的是 `main-content` 直接子节点顺序和正文容器形态，不以 `10.1038_s41586-020-1941-5` 本身作为特判。
  - 正文外的 `Data availability` / `Code availability` 仍然允许从 scientific back matter 补回，但已经在正文遍历中出现的 availability 节不能重复输出。

<a id="rule-springer-source-acceptance"></a>

### Springer / Nature 来源验收用例

以下用例以离线存档经 Springer 正常入口生成的文章模型和完整 Markdown 为验收对象。正文对比使用可见文字，保留段落边界，链接另核对目标。标为变体的用例只改动列出的 DOM 结构。表中列出修复应达到的结果。

| 来源与输入 | 可直接核对的结果 |
|---|---|
| [Nature 新闻原页](../tests/fixtures/golden_criteria/10.1038_d41586-022-01795-9/acquisition/primary-refresh-2026-11-29/original.html)，以及只给首段包一层普通 `div` 的变体 | 从原页主栏直接子节点取得 15 个段落和两个小标题。两份输出都逐段保留原文及各自的出现次数，`Rising cases`、`Lessons learnt` 仍位于原来的段落之间。 |
| 同一新闻页的两个独立变体，分别给首段设置 `class="exposure-metrics"`、将第一个小标题改为 `<h3>Open Access</h3>` | 两个变体均保留全部 15 段。后一个变体输出新标题，并保留它与下一个标题之间的 9 段原文。真实页面中带 `data-test="access-message"` 的访问提示应在输出中消失。研究模板中另有[工具条计数与同容器正文的对照](../tests/integration/test_nature_reading_delivery.py)。 |
| 同一新闻原页的导语及主栏末尾的正式勘误 | 导语先于首图图注且仅一次。勘误标题、日期和说明在末节正文之后各出现一次，勘误章节角色为 `back_matter`。与只移除勘误组件的同页对照相比，两者均有 3 个主文章节，正文充分性使用相同的主文段落。 |
| SpringerLink 的 [Classic](../tests/fixtures/golden_criteria/10.1007_s10584-011-0143-4/acquisition/primary-refresh-2026-11-29/original.html)、[多语摘要](../tests/fixtures/golden_criteria/10.1007_s13158-025-00473-x/acquisition/primary-refresh-2026-11-29/original.html)及 [BMC](../tests/fixtures/golden_criteria/10.1186_s40359-026-04991-8/acquisition/primary-refresh-2026-11-29/original.html) 原页 | 在无外部关键词的回放中，从各页 `Keywords` 标题所属列表按原序读取条目。`article.metadata.keywords` 与该列表逐项相等，三篇分别为 5、5、4 项。 |
| 多语摘要原页在致谢与附加信息中各有同一句说明；[父节续段用例](../tests/unit/test_springer_html_regressions.py)在两段之间插入含图子节 | 同一句说明在 `Acknowledgements` 与 `Additional information` 各出现一次。续段用例的模型序列化读回后，两段均定位到原父节，子节标题和图片仍位于续段之前，本地图片在该处出现一次。[同文归属回放](../tests/golden/test_springerlink_source_sections.py) |
| 研究模板的作者注记列表和补充附件标题 | 作者注记按原序出现在 `back_matter`，先于来源中随后的贡献段。带下载图标且文件扩展名吻合的附件去掉尾部操作提示，附件名、原有强调和链接目标均保留。没有该图标、标题本身含 `(download PDF)` 的附件保留完整标题。[原页回放](../tests/golden/test_nature_source_sections.py) · [附件标题对照](../tests/unit/test_springer_html_regressions.py) |

<a id="rule-springer-original-html-artifact"></a>
<a id="rule-springer-access-hint-disclaimer"></a>
### 访问提示、预览语和 AI 免责声明不能混进正文

- publisher 页面用来告诉用户“这里只是预览”“这是访问提示”“这段 alt 可能由 AI 生成”的站点说明，不能被当成论文正文或摘要输出。
- 代表性 HTML / XML：
  - [`../tests/fixtures/block/10.1007_s00382-018-4286-0/raw.html`](../tests/fixtures/block/10.1007_s00382-018-4286-0/raw.html)
  - [`../tests/fixtures/golden_criteria/10.1038_s44221-022-00024-x/original.html`](../tests/fixtures/golden_criteria/10.1038_s44221-022-00024-x/original.html)
  - 这两个样本分别覆盖 Springer paywall preview 句子和 Nature figure AI disclaimer。
- 边界说明：
  - 这条规则删除的是明显的站点提示，不是删除所有提到 `preview`、`AI`、`generated` 的正常论文句子。
  - 如果某段话本来就是论文正文内容，即使包含相同词面，也不能仅凭关键词去掉。

<a id="rule-springer-caption-precedence"></a>
### 正文 figure 优先相信正式 caption，不相信噪声 fallback

- 图已经有正式图题或图注时，渲染链必须优先使用这些正式内容，不能再把站点塞进来的 `data-title`、`alt`、朗读文本、下载入口和展示控件重新拼回图注里。
- 代表性 HTML / XML：
  - [`../tests/fixtures/golden_criteria/10.1038_nature12915/original.html`](../tests/fixtures/golden_criteria/10.1038_nature12915/original.html)
  - [`../tests/fixtures/golden_criteria/10.1038_nature13376/original.html`](../tests/fixtures/golden_criteria/10.1038_nature13376/original.html)
  - 这两个早期 Nature 样本覆盖正式 caption 存在时清理 `PowerPoint slide` / `Full size image` 这类控件文案。
- 边界说明：
  - 这条规则不是说 `data-title` 或 `alt` 永远不能用。
  - 当 figure 真正缺少 caption / description 时，这些字段仍然可以作为兜底来源。
  - `PowerPoint slide`、`Full size image` 这类控件文案的兜底过滤见 [出版社站点 UI 噪声不能泄漏进最终 markdown](#rule-filter-publisher-ui-noise)；本规则只负责 caption 来源选择。

<a id="rule-springer-methods-summary"></a>
### 早期 Nature 的 Methods Summary 与 Online Methods 分节保留

[早期 Nature 原件](../tests/fixtures/golden_criteria/10.1038_nature12915/original.html)中，`h2#Sec2` 为 `Methods Summary`，`h2#Sec3` 为 `Online Methods`。两节分别保留来源标题、内容和顺序。后一节直接以小节展开时，仍应保留其父标题。单独出现的 `Methods Summary` 也保留原名。

[章节往返测试](../tests/golden/test_models_render.py)核对源标题、模型序列化前后与最终 Markdown，确认两个标题各出现一次，`Online Methods` 下的浓度小节保留下标。

<a id="rule-springer-inline-table"></a>
### 正文内联 table 占位必须被真实表格替换，替不出来也不能把占位符漏给用户

- 正文里如果先放了一个 table 占位，后续拿到 table page 时要把真实表格插回原位置；如果 table page 最终没拿到真正的表，也不能把内部占位符直接漏给用户。对于 Springer/Nature inline table 节点，只要 label 是 `Extended Data Table N` 且存在匹配的 `/tables/N` 页面链接，若 table page 实际是图片响应或只能从 HTML 中提取 full-size image，应输出 `kind="table"` 的 table 图片资产；若解析失败，应输出明确的 `[Table body unavailable: ...]` 降级占位。
- 代表性 HTML / XML：
  - [`../tests/fixtures/golden_criteria/10.1038_s43247-024-01295-w/original.html`](../tests/fixtures/golden_criteria/10.1038_s43247-024-01295-w/original.html)
  - [`../tests/fixtures/golden_criteria/10.1038_s43247-024-01295-w/table1.html`](../tests/fixtures/golden_criteria/10.1038_s43247-024-01295-w/table1.html)
  - [`../tests/fixtures/golden_criteria/10.1007_s10584-011-0143-4/article.html`](../tests/fixtures/golden_criteria/10.1007_s10584-011-0143-4/article.html)
  - [`../tests/fixtures/golden_criteria/10.1038_nature13376/original.html`](../tests/fixtures/golden_criteria/10.1038_nature13376/original.html)
  - [`../tests/fixtures/golden_criteria/10.1038_s41586-020-1941-5/original.html`](../tests/fixtures/golden_criteria/10.1038_s41586-020-1941-5/original.html)
  - 这几份样本分别覆盖“真实 Nature table page 被注回正文”、“Springer classic article 遇到坏 table page 也不能把占位符漏给用户”、早期 Nature Extended Data Table 图片 / 占位降级，以及非 `nature13376` 的 Extended Data Table 结构 fallback。
- 边界说明：
  - 这条规则不是要求所有 table page 都必须成功转出表格。
  - 它约束的是“成功时正确注回，失败时不把内部占位符暴露给用户，也不让整篇文章失败”；当原始站点只提供 Extended Data Table 图片时，图片 fallback 是正确输出，不是图表丢失。
  - 普通 `Table N` 不默认启用图片 fallback，避免把非 Extended Data Table 的坏表页误当成图片表格。

## Elsevier

- HTML 正文外声明根据当前文章容器与 `#body` 的祖先、兄弟关系收集，保留页面顺序，父子节点只选取一次，并排除导航、推荐与阅读助手。双语摘要按外层摘要容器生成 `heading/text/language/order`，子标题保留在对应摘要文本中；最终文章仅组装一次，摘要段落不计为正文。参考文献 DOI 优先来自条目内 DOI 链接，文本回退使用去除工具链接且保留块边界的节点；表格仅按 DOM 类去除辅助提示，保留真实单元格文字。
- XML 的 `data-availability`、`conflict-of-interest`、`acknowledgment` 从文章 head/body/tail 按来源顺序统一渲染，已遍历子树不重复输出。文章关键词组合并入 metadata；图资产注册表先于摘要渲染建立，图文摘要保持 `section=abstract` 并在摘要内消费，不进入正文图附录或正文图计数。
- XML 的 `ce:sections` 在编号主文之后有时附带无编号声明。末节紧邻 `ce:conflict-of-interest`，且 CRediT 姓名对应署名角色或 Funding information 含资助标记时，该声明及相邻的 Author contributions 原位保留为 `back_matter`。若正文直接接书目，末尾带资助标记的 Funding 和同级利益冲突声明也按此保留。声明前带实际链接的 Data Accessibility Statement 或 Code availability 各按数据或代码可用性处理。同名编号章、研究中段和全文无编号的常规章节保留正文归属。贡献原段另存来源与明确作者的双向关系，仅有缩写不作个人归属。原件与对照见 [Elsevier XML 交付](../tests/golden/test_elsevier_markdown.py) 和 [署名关系](../tests/unit/test_xml_attribution.py)。
- XML 参考文献 DOI 只在全文和身份验收后使用 Crossref 补全，模型转换保持无网络副作用。先匹配父论文 Crossref 书目（优先复用会话记录），再按题名查询书目信息充分的期刊条目。父书目的可靠 reference key 必须无书目冲突；书目匹配要求规范化完整题名、首作者、年份与可用卷页一致。仅用唯一匹配填空，保留 XML 引文文本、编号、顺序及已有 DOI，补全来源与依据进入 diagnostics/trace。正常零命中记为 `info`；服务错误或超时且零新增时记为 `unavailable`，全文验收降级。已取得的匹配保留，故障单独记入诊断。补全预算为 15 秒，受请求剩余期限约束，显式取消照常传播。所有结构规则不以具体 DOI、题名、段落或固定节点编号为条件。

- 官方 PDF 的 HTTP 200 不能覆盖授权限制：响应头 `x-els-status` 明确声明 `limited to first page` 时，PDF route 返回 `no_access`，不把同篇首页预览报告为全文；其它 WARNING 或没有该声明的正常 PDF 仍走原有验收。真实输入与回放见 `tests/golden/test_acquired_publisher_inputs.py`。

- Elsevier XML 实现与规则索引另见 [`../references/elsevier_markdown_mapping.md`](../references/elsevier_markdown_mapping.md)；下面只保留当前主干必须维持的用户可见 Markdown 行为约束。
- 不适用 / 部分适用说明：
  - [HTML fulltext / abstract-only 判定必须和用户可见访问状态一致](#rule-html-availability-contract) 不适用于 Elsevier XML 主路径；PDF fallback 的正文 Markdown 仍走共享 PDF 转换。
  - [出版社站点 UI 噪声不能泄漏进最终 markdown](#rule-filter-publisher-ui-noise) 和 [HTML 公式图片 fallback 必须保留并进入资产链路](#rule-preserve-formula-image-fallbacks) 不适用于 Elsevier XML 主路径。
  - [浏览器工作流图片下载必须使用 shared browser 主链路](#rule-browser-primary-image-download-path) 不适用于 Elsevier 官方 XML/API。

<a id="rule-elsevier-formula-rendering"></a>
### 正文公式优先保留数学表达，locator 图片作为保真 fallback

- Elsevier XML 段落里的行内数学要留在正文行内，display formula 要单独渲染成公式块。若 `<formula>` 只通过 `<link locator="fx*">`（或 `xlink:href` 的末段）指向 `<objects>` 中的官方公式图片，渲染器必须按 object `ref` 选择最高优先级资源并在公式原位置输出图片；已下载时优先使用本地相对路径，`asset_profile=none` 时保留官方远程 URL。只有数学表达和官方图片都不存在时，才输出明确的 unavailable 占位并记录 `formula_missing`。
- 代表性 HTML / XML：
  - [`../tests/fixtures/golden_criteria/10.1016_j.agrformet.2024.109975/original.xml`](../tests/fixtures/golden_criteria/10.1016_j.agrformet.2024.109975/original.xml)
  - [`../tests/fixtures/golden_criteria/10.1016_j.jhydrol.2023.130125/original.xml`](../tests/fixtures/golden_criteria/10.1016_j.jhydrol.2023.130125/original.xml)
  - [`../tests/fixtures/golden_criteria/10.1016_j.uclim.2019.100528/original.xml`](../tests/fixtures/golden_criteria/10.1016_j.uclim.2019.100528/original.xml)
  - [`../tests/fixtures/golden_criteria/_scenarios/elsevier_formula_inline_display/original.xml`](../tests/fixtures/golden_criteria/_scenarios/elsevier_formula_inline_display/original.xml)
  - [`../tests/fixtures/golden_criteria/_scenarios/elsevier_formula_missing/original.xml`](../tests/fixtures/golden_criteria/_scenarios/elsevier_formula_missing/original.xml)
  - real Elsevier XML 覆盖 display formula 渲染为公式块；`uclim` 样本锁住两个 locator 公式分别映射到官方 fx1/fx2 图片；两个 scenario 分别锁住 inline/display 混排和 conversion failure 占位分支。
- 边界说明：
  - 这条规则不是保证所有 Elsevier MathML 都能被完美转成 LaTeX。
  - locator 图片属于诚实的保真 fallback，不做 OCR、不伪造 LaTeX：每张图片计一次 `formula_fallback_count`，不计 `formula_missing_count`，仅保留远程图片时仍为 `degraded`。
  - 公式上下文中的 `fx*` 按正文 `image` 处理；普通附录 Figure 使用的 `fx*` 仍保持 `appendix_image`，不能因公式兼容逻辑改变其位置或分类。
  - 它约束的是“行内和 display 数学不能混渲，失败时不能静默丢失”；源 TeX 保留及转换处理见 [源 TeX 保真与 MathML 转换边界](#rule-formula-latex-normalization)。

<a id="rule-elsevier-supplementary-materials"></a>
### Supplementary data 的源附录和附件入口

- XML 明确标为补充材料的附录保留原题名、引介语和附件说明。`asset_profile=all` 展示这些章节及附件。每件附件优先链接已下载文件，缺少本地文件时使用与该 locator 对应的官方对象地址。
- 代表性 HTML / XML：
  - [`../tests/fixtures/golden_criteria/10.1016_j.ecolind.2024.112140/original.xml`](../tests/fixtures/golden_criteria/10.1016_j.ecolind.2024.112140/original.xml)
  - [`../tests/fixtures/golden_criteria/_scenarios/elsevier_supplementary_display/original.xml`](../tests/fixtures/golden_criteria/_scenarios/elsevier_supplementary_display/original.xml)
  - [`../tests/fixtures/golden_criteria/_scenarios/elsevier_supplementary_asset_only/original.xml`](../tests/fixtures/golden_criteria/_scenarios/elsevier_supplementary_asset_only/original.xml)
  - real Elsevier XML 覆盖 `ce:e-component` supplementary locator 与下载文件映射；两个 scenario 分别锁住 display 排除正文和无 display 资产兜底。
- 边界说明：
  - real XML 锁住 `ce:e-component` 主干；两个 scenario XML 分别锁住 supplementary display 的正文排除行为，以及无 display 时已下载 supplementary 文件仍进入 Supplementary Materials。
  - 这条规则不是说 supplementary 资产不能下载或不能暴露给用户。
  - 它约束的是“补充材料不属于正文主体”，不是限制 supplementary 元数据的存在。
  - 当 `asset_profile='all'` 时，supplementary 应作为独立文件资产下载并落到 `section="supplementary"` / `download_tier="supplementary_file"`；它不属于正文 figure inline 逻辑。

<a id="rule-elsevier-appendix-context"></a>
### Appendix figure/table 保持 appendix 语境，不因正文交叉引用被提到正文

- 凡是已经处在 appendix 语境里的 figure 和 table，就要继续留在 appendix 里渲染；即使正文提到 `Fig. A1` 或 `Table A1`，也不能把这些 appendix 资产提前到正文区。
- 代表性 HTML / XML：
  - [`../tests/fixtures/golden_criteria/10.1016_j.rse.2026.115369/original.xml`](../tests/fixtures/golden_criteria/10.1016_j.rse.2026.115369/original.xml)
  - 这份 real Elsevier XML 同时覆盖 appendix figure、appendix table 和正文中的 appendix 交叉引用。
- 边界说明：
  - 这条规则不是说正文里不能出现对 appendix 图表的交叉引用文字。
  - 它约束的是 appendix 资产的实际渲染位置和上下文，而不是正文文字是否能提到它们。

<a id="rule-elsevier-table-placement"></a>
<a id="rule-elsevier-inline-figure-table-placement"></a>
### Elsevier 正文引用到的 figure / table 要就地插回

- Elsevier XML 正文里已经引用到的 figure / table 要尽量在引用位置附近渲染；没有正文锚点的浮动表才进入 `## Additional Tables`。
- 代表性 HTML / XML：
  - [`../tests/fixtures/golden_criteria/10.1016_j.jhydrol.2021.126210/original.xml`](../tests/fixtures/golden_criteria/10.1016_j.jhydrol.2021.126210/original.xml)
  - [`../tests/fixtures/golden_criteria/10.1016_j.agrformet.2024.109975/original.xml`](../tests/fixtures/golden_criteria/10.1016_j.agrformet.2024.109975/original.xml)
  - 这些 real Elsevier XML 覆盖正文图片插入和正文表格就地插回。
- 边界说明：
  - 本规则不要求没有正文锚点的 float 强行插入正文；这类图表仍可进入 Additional Figures / Tables。

<a id="rule-elsevier-consumed-figure-table-dedup"></a>
### Elsevier 已消费图表不得在尾部重复追加

- 已经在正文消费过的 Elsevier 图表必须通过 render state 或 consumed key 从尾部资产附录里过滤掉。
- 代表性 HTML / XML：
  - [`../tests/fixtures/golden_criteria/10.1016_j.jhydrol.2023.130125/original.xml`](../tests/fixtures/golden_criteria/10.1016_j.jhydrol.2023.130125/original.xml)
  - 这个样本覆盖已消费表格避免尾部重复。
- 边界说明：
  - 本规则只处理“已经消费过”的图表；未锚定或 appendix 语境的图表仍按对应规则输出。

<a id="rule-elsevier-complex-table-span-degradation"></a>
### Elsevier 复杂表格保留多层表头和合法跨度

[Journal of Hydrology 原件](../tests/fixtures/golden_criteria/10.1016_j.jhydrol.2021.126210/original.xml)和[Remote Sensing of Environment 原件](../tests/fixtures/golden_criteria/10.1016_j.rse.2024.114346/original.xml)中的 CALS 表按[分组规则](#rule-xml-table-groups)校验。合法的多层表头和合并单元格以语义 HTML 输出，不产生布局降级提示。[受控跨度样本](../tests/fixtures/golden_criteria/_scenarios/elsevier_complex_table_span/original.xml)用于核对覆盖位置与物理行组。列定义、跨度或行宽发生冲突时保留原始单元格，报告布局未决。仅在实际内容丢失时报告语义损失。

<a id="rule-fulltext-reference-priority"></a>
### 全文 references 优先于 metadata/Crossref fallback

- 任何 fulltext provider 从 HTML / XML / 出版社 REST 成功抽取非空 references 时，文章模型和最终 Markdown 的 references 必须以这些全文/出版社 references 为准。metadata / Crossref references 只能在 provider references 为空、失败或不可用时兜底，不能在全文 refs 非空时追加未匹配的 title-only 或 DOI-only 条目。
- Provider 差异表：

| Provider | 全文 reference 来源 | Provider 小节只保留的差异 |
| --- | --- | --- |
| Elsevier | XML `<ce:bibliography>` / `<ce:bib-reference>` / `<sb:reference>`。 | 保留结构化 label、作者、题名、来源、页码、年份和 DOI；缺字段时保留 raw citation text 或显式占位。 |
| Wiley | HTML reference item 的可见 citation body。 | 清理 `Google Scholar`、`Crossref`、`getFTR` 和隐藏链接区，不把 DOI-only 链接当完整 reference。 |
| Cambridge Core | 文章页的 References 列表。 | 书目检索控件不进入引文文字。优先读取同一条目检索链接中的完整 DOI，保留旧式 DOI 的尖括号字段及成对的末尾圆括号。 |
| Science / PNAS | `#bibliography .biblioentry` 及旧版 `role=listitem` 的可见 citation body。 | 保留原编号、正文、DOI 与顺序；只有编号而 citation 容器为空的源节点不伪装成完整书目，也不重排后续编号。PNAS `2317456120` 捕获页有 22 个节点，其中 `r22` 为空，仅能恢复 21 条正文。 |
| IEEE | `/rest/document/{article_number}/references` 的可见 citation text。 | payload 非空时覆盖 Crossref / metadata fallback；payload 为空或不可用时才保留 fallback。 |

- 边界说明：
  - 这条规则不禁止 metadata-only 结果用 bullet 形式渲染 references；它只禁止在全文 references 非空时把 metadata/Crossref fallback 作为额外条目追加。

<a id="rule-elsevier-xml-references"></a>
### Elsevier XML 参考文献必须优先使用结构化 bibliography，保持编号和作者信息

- Elsevier XML 里存在 `<ce:bibliography>` / `<ce:bib-reference>` / `<sb:reference>` 时，文章模型的 `references` 必须优先从这些结构化节点构建，保留原始顺序、编号、作者、标题、来源、页码、年份和 DOI；字段缺失时必须回退到 visible raw reference text 或显式 `[Reference text unavailable]`，不能直接跳过 bib 条目。Crossref metadata references 只能作为兜底，不能在结构化 XML references 非空时追加未匹配条目。
- 代表性 HTML / XML：
  - [`../tests/fixtures/golden_criteria/10.1016_j.agrformet.2024.109975/original.xml`](../tests/fixtures/golden_criteria/10.1016_j.agrformet.2024.109975/original.xml)
  - 这个样本能证明 Elsevier XML bibliography 中的 label、作者、题名、期刊卷期页码和 DOI 需要进入最终 references。
- 边界说明：
  - 这条规则不要求所有 Elsevier 文献都有完整 DOI 或页码；缺失字段不能凭空生成。
  - 全文 references 与 metadata / Crossref fallback 的优先级归 [全文 references 优先于 metadata/Crossref fallback](#rule-fulltext-reference-priority)；本规则只约束 Elsevier XML 的来源和结构化字段保留差异。
  - 它约束的是“结构化 XML references 存在时必须优先使用并保持条目数量”，不是禁止在 XML 缺 references 时回退到 metadata references。

<a id="rule-elsevier-graphical-abstract"></a>
### Graphical abstract 不进入 Additional Figures

- graphical abstract 这类站点或期刊 frontmatter 资产不能混进 `## Additional Figures`，即使它们也有图片文件。
- 代表性 HTML / XML：
  - [`../tests/fixtures/golden_criteria/10.1016_j.scitotenv.2022.158499/original.xml`](../tests/fixtures/golden_criteria/10.1016_j.scitotenv.2022.158499/original.xml)
  - 这份 real Elsevier XML 覆盖 `class="graphical"` abstract figure 与正文 figure 同时存在的场景。
- 边界说明：
  - 这条规则不是说 graphical abstract 必须从所有输出里彻底删除。
  - 它约束的是 graphical abstract 不能被误归到正文 figure 附录里。

### Elsevier 主文表格的文字回退必须区分附录引用

- `Table 1 of Appendix C`、`Supplementary Table 1` 不能触发主文 Table 1 的插入；Table 1 也不能匹配 Table 10。原有显式 XML 引用和附录归属继续优先。
- 真实回归：`10.1016/j.envres.2018.12.059` 的附录引用先于主文 Table 1 调用点；canonical 表格位置检查以正文调用段和相邻段落为依据，不以 XML 集中存放的 `floats` 顺序推断正文位置。

### ScienceDirect HTML 专用解析

XML 作者组排除期刊 `<editors>` / `<title-editors-group>` 下的客座编辑；`edumed.2018.09.002` 的原 XML 与页面作者列表提供对应依据。

Elsevier HTML 由 `_elsevier_html.py` 经 `extract_markdown` 接入；只选正文 `#body`、明确的摘要/关键词与文章 back matter，排除导航、阅读助手和推荐区。ScienceDirect 的 `#abstracts .abstract.author-highlights` 是作者提供的研究要点，按源顺序在正式摘要之前作为前置材料保留。双语摘要保留各自语言；研究要点和图文摘要不参与主文充分性判定。

HTML 保留源标题编号与层级，独立编号标签合并时不重复；XML 组合章节直属 `<ce:label>` 与 `<ce:section-title>`，没有源编号时不按位置推算。两路参考文献均按提取顺序展示为 `1.` 至 `N.`，作者年份型源标签作为条目末尾注记；内容、DOI、匹配 key 和原始顺序保留。HTML 提取 Markdown 与 ArticleModel 共用已经编号的 raw citation，年份不充当编号，不重复添加 label。

Elsevier 列表直属 `.list-label` 与 `.list-content` 共同构成列表项首块，显式序号保持原样并与首段同一行，装饰圆点及首部空块不单独输出。多段正文、公式、图与图注、嵌套列表按实际父子关系保留在原列表项内；图片分块和边界规范化保留续块缩进，缩进宽度依实际 Markdown 标记计算，不通过全文空行替换修复。PDF 转换路径不参与这些调整。

MathJax 页面准备读取保存的原始 MathML，将其绑定到对应渲染节点；直接 MathML/TeX 沿用共享路径，不从可见字形猜测公式。无法转换时沿用共享降级记录。图像优先使用页面明确给出的高分辨率链接，图文摘要、正文图和附录图分别记录 scope；补充材料仅从明确 `.e-component` 等附件容器发现，保持 `none/body/all` 语义。API key 不发往 ScienceDirect 或 CDN。PDF 验收和转换边界不变。

原始 DOM 的 SHA-256、响应状态、来源与 MathJax 采集计数见各 `sciencedirect.provenance.json`。派生产物重建与来源维护见 [测试说明](../tests/README.md)。

Elsevier HTML 的 `.display` 按图、表、附件、公式顺序分派，图注内 MathML 不改变图容器的身份。公式只使用源标签；缺少标签时显式设置 `data-no-equation-label`，不从 `eq0010` 等 ID 推导编号。公式图片保持 fallback 及语义损失计数。Elsevier 启用共享章节遍历的可选表格单元格渲染器，正文、章节、列表和嵌套容器中的表格保留 `<br>`（含表头）、上下标、链接及数学；其他 provider 的默认渲染不变。

主标题按 `h1 .title-text`、`h1.title-text`、`h1` 顺序选择，不输出独立英文译题。真实 `div#p数字` 按段落处理，`<u>` 保留同句内容，图注内段落/来源块保持边界。Topics 链接保留原文字；确切的 `Unlabelled Image` 占位说明省略，图片保留。附件保留源文件类型、大小及地址，不重复下载指令。

保留内容使用 `elsevier-` 前缀和源 ID 生成 HTML 锚；章节锚位于标题后的内容中，图表及公式锚随对象保留列表归属。书目导航只复用实际书目 key 与 `ref-id-` 别名，不能按文献位置猜配。两条路线均在来源侧标明生成锚和指向该锚的 `document_link`。组装和预算裁剪后，`RenderMap.keep_local_targets` 只保留一次目标锚，缺少目标的生成链接退为原文字。代码、数学与原有外部链接不参与处理。两路引用与已有 DOI 补全共用格式函数，已知 DOI 缺少时仅补一次，作者年份注记仍在末尾；纯 XML 转换不增加网络访问。文章级 `footnote` / `article-footnote` 与 HTML 文章脚注在 References 前以 `Article notes` 输出源标签和完整内容；表注留在原表附近。

## Wiley

- Wiley `.fallback__mathEquation[data-altimg]` 与紧邻的 `mjx-container` 内唯一 MathML 属于同一公式；provider 预处理将该图片地址绑定到公式并解析根相对地址。结构化数学仍优先，空 MathML 使用图片回退；不得跨正文或其他元素借用相邻公式图片。来源回放见 [Wiley 公式](../tests/golden/test_wiley_gcb16758_formulas.py)。链接输出验证不替代图片下载与可读性验收。

- 适用说明：
  - [源 TeX 保真与 MathML 转换边界](#rule-formula-latex-normalization) 同时约束 Wiley 源 TeX 与 MathML 转换；公式图片 fallback 仍由 HTML 公式图片规则约束。

<a id="rule-wiley-abbreviations-trailing"></a>
### Wiley 缩略语表保留原位

Wiley 的缩略语表按来源位置输出，保留各缩略语和解释的行列关系。癌症研究存档的缩略语表位于首个编号章节之前，缩写与解释保留在同一行。[Wiley 真实页面](../tests/fixtures/golden_criteria/10.1111_cas.16395/original.html) · [最小顺序用例](../tests/fixtures/golden_criteria/_scenarios/wiley_abbreviations_trailing/original.html)

<a id="rule-wiley-reference-text"></a>
### Wiley 参考文献必须使用可见 citation 文本而不是 DOI-only 或链接 chrome

- Wiley HTML references 要从可见 citation body 中抽取作者、题名、期刊等文本，删除 `Google Scholar`、`Crossref`、`getFTR` 和隐藏链接区，不能把 DOI-only 链接当成完整 reference。
- 代表性 HTML / XML：
  - [`../tests/fixtures/golden_criteria/10.1111_gcb.15322/original.html`](../tests/fixtures/golden_criteria/10.1111_gcb.15322/original.html)
  - [`../tests/fixtures/golden_criteria/10.1111_gcb.16998/original.html`](../tests/fixtures/golden_criteria/10.1111_gcb.16998/original.html)
- 边界说明：
  - 结构信号优先于单一 DOI：规则看的是 Wiley reference item 的可见 citation body 和链接 chrome 边界，不以 `10.1111_gcb.15322` 或 `10.1111_gcb.16998` 作为特判。
  - 全文 references 与 metadata / Crossref fallback 的优先级归 [全文 references 优先于 metadata/Crossref fallback](#rule-fulltext-reference-priority)；本规则只约束 Wiley HTML 的来源和清洗差异。
  - 这条规则只过滤 publisher reference chrome，不会补全原始 HTML 中没有的 bibliographic 字段。

## Science

- 对包含作者接受稿条款的许可段，保留研究资助说明、项目编号、作者接受稿和 CC BY 条款，剔除段首版权套话及复用政策链接。

- 适用说明：
  - [源 TeX 保真与 MathML 转换边界](#rule-formula-latex-normalization) 同时约束源 TeX 与 MathML 转换；纯公式图片 fallback 仍按 HTML 公式图片规则处理。
  - Science / Atypon 正文中的 boxed text（例如 `Box 1`）必须作为普通内容块保留，不能因为内部正文引用 `Fig. N` 就被误标成 figure caption 或触发 figure 图片注入。

## PNAS

提取修订号 47。当前与旧模板的正文、图片索引和附件发现共用播放器边界。仅清除 Atypon 播放器内部的播放控件、时间轴、字幕导航和状态提示，保留论文对象、题注、作者文字及独立媒体链接。

表格图、行内图和公式图依照所属对象、同篇 CMS 地址、规格属性和链接关系确定候选。真实原图优先。来源只提供一个明确规格时按实际等级下载，普通预览图仍不自动回退。旧索引缺少来源证据时报告 `no_download_candidate` 和 `candidate_reason`，不从文件后缀推断原图。

PNAS 的 supplementary 资产范围见 [明确附件 scope](#rule-supplementary-discovery-explicit-scope) 的 provider 差异表；其余 HTML 语义沿用共享规则。

- 适用说明：
  - [源 TeX 保真与 MathML 转换边界](#rule-formula-latex-normalization) 同时约束源 TeX 与 MathML 转换；PNAS 公式图片 fallback 仍按 HTML 公式图片规则处理。

## AMS

<a id="rule-ams-html-body-assets-formulas"></a>
### AMS HTML 必须保留完整正文并把图表图片回填原位

- 同一幅图有多个子图时，按缩略图和配对滑块的原图位置分别核对。共用的图注只交付一次，单个子图的下载按钮只绑定该子图。附录中的算法行保留原有缩进和行内标记。
- 仅有 MathJax 渲染帧时，若同一公式容器、帧、相邻脚本及数学标识匹配，安全快照可在 `article-math.json` 保存该位置的 MathML。离线读回先核正文 DOI、路径和各标识。旧快照若只剩帧，缺少的表达式仍按实际损失报告。

- AMS 文章页头的作者弹窗按卡片保留姓名与完整单位，排除同卡检索提示与站外检索控件。该信息位于摘要之前，不计入主文充分性。正文有序列表保留来源给出的步骤编号；主文内仅有 References 标题的研究列表仍留在所属章节。
- AMS HTML 从 `#contentRoot` 或 `#articleBody` 抽取正文。页面存在 `.container-fulltext-display` 时，在该全文标签页内查找。提取时保留通讯作者注记、摘要、Significance Statement、后部 section、Acknowledgments、Data availability 和书目旁注；正文中的 figure 与 image-only `.tableWrap` 要在原始位置渲染图片块与 caption；MathJax 渲染层旁边的扁平 fallback 文本不能和结构化公式重复出现；display equation 编号只来自源站明确 label 或 AMS `E...` 公式 id，`UE...` 无编号公式不合成 `Equation n.`；AMS 专用 inline renderer 要在正文和 caption 中保留 MathML、上下标和斜体变量，并保守修复上下标后 prose 括注的空格。
- AMS 默认用 selected-browser 请求 `journals.ametsoc.org/view/...xml`；浏览器 HTML 失败或正文质量门槛不通过时，沿用同一 runtime/profile 和页面 seed 尝试 AMS `downloadpdf` PDF fallback。
- AMS figure 资产候选必须优先使用源 HTML 的 `Download Figure` EPS/TIFF 链接，并保留网页 full-size JPG/PNG 作为回退；PowerPoint 下载项不是图片资产。EPS/TIFF 下载请求必须继承浏览器 UA/Referer，下载成功后应通过图片转换后端转成 PNG 用于 Markdown，本地同时保留原始源文件和转换元数据。
- 代表性 HTML：
  - [`../tests/fixtures/golden_criteria/10.1175_bams-d-24-0223.1/original.html`](../tests/fixtures/golden_criteria/10.1175_bams-d-24-0223.1/original.html)
  - [`../tests/fixtures/golden_criteria/10.1175_jamc-d-24-0048.1/original.html`](../tests/fixtures/golden_criteria/10.1175_jamc-d-24-0048.1/original.html)
  - [`../tests/fixtures/golden_criteria/10.1175_waf-d-24-0019.1/original.html`](../tests/fixtures/golden_criteria/10.1175_waf-d-24-0019.1/original.html)
  - [`../tests/fixtures/golden_criteria/10.1175_jpo-d-23-0234.1/original.html`](../tests/fixtures/golden_criteria/10.1175_jpo-d-23-0234.1/original.html)
  - [`../tests/fixtures/golden_criteria/10.1175_jtech-d-24-0028.1/original.html`](../tests/fixtures/golden_criteria/10.1175_jtech-d-24-0028.1/original.html)
- 边界说明：
  - Atypon 共享 asset extractor 负责正文 figure、公式图片和 supplementary material；AMS `.tableWrap` 常只有表格截图而没有真实 HTML `<table>`，只在 AMS 专用补充步骤中降级为 `kind="table"` 图片资产，只在同一 tableWrap 内排除其作为 figure 的重复表示，独立对象即使使用相同 URL 也分别保留；后续 figure 链接注入也不能把 `Table` 图片块当作 figure 顺序 fallback 消费。
  - AMS `Download Figure` 源图是在 DOM 归一化删除下载菜单前读取并合并回正文 figure 资产的；后续下载阶段识别 EPS/TIFF payload 或 URL 扩展名，再走 Ghostscript/libvips 转换。转换失败不得让正文图直接失败，必须继续 full-size JPG/PNG fallback。
  - MathML script type 只在 `extraction/html/formula_rules.py` 维护，AMS HTML 归一化与 HTML availability 诊断复用同一组 `math/mml` / `application/mathml+xml` / `text/mml` 判定。
  - AMS display formula 不为了单调性重编号，也不为无编号公式创建 `Equation n.`；子公式如 `7a`、`9b` 保留源站原始 label。
  - AMS 的数据声明、致谢、附录和脚注按来源位置输出。附录后的数据声明保留在原位置，内嵌声明只改变所属范围内的章节角色。
  - 已在正文图片块消费的 AMS figure / table 资产必须通过 URL、路径或 basename 等价关系从尾部 `Figures` / `Tables` 附录中过滤。
  - 这条规则不改变 AMS 的 waterfall 和 no-XML 语义；`citation_xml_url` / `/doc/...xml` 仍不作为 AMS 正文来源。

## Annual Reviews

- 编号和标题分居同一小节标题的相邻子项时，保留一个分隔空格。文首作者区的直接脚注段按原有顺序分别检查文章许可和共同贡献声明。作者没有相应星号时保留声明，作者范围留空。图注中列明的使用许可只属于该图。
- 摘要标签页中，包含说明及期刊文章链接的勘误卡保留原有标题、说明、地址与 DOI 关系，位于正文前。同一处的多媒体卡沿用补充材料归属。

- 正文、通讯作者、图表、词汇表及补充文件说明由文章 DOM 和已装载的标签页决定。章节跳转、PowerPoint 和书目数据库搜索分别在本组件内移除，正文和书目题名中的同词短语保留。书目项中的普通链接保留显示文字和原始目标，DOI 优先读取条目属性或其 DOI 链接。主文不足时，公开的摘要、声明与书目可在既有回退之后交付。[来源与回放](evidence/provider-source-migration.md)

- `.table-caption-container .table-label` 是表格标签，以普通加粗说明呈现，紧邻原图表说明和数据；不进入章节目录，也不沿用网页 H5 字号层级。文章后部已加载的 `#viewGlossaryPopup`、`#viewFootnotePopup` 分别将 Terms And Definitions、Footnotes 作为 H2，与文章主节同级，保留原内容和位置；不提升其他 modal 或真正的正文子标题。源对象、表格单元格／表注、术语／脚注及相邻正文位置见 [`对象回归`](../tests/golden/test_annualreviews_object_ownership.py)。此规则只适用 HTML，不适用 PDF fallback。

## MDPI

- 新版延迟公式和折叠单位可能依赖安全快照要移除的页面脚本。只有本站规范地址与文章身份一致，且能将数据对应到本篇公式槽、预览帧或折叠机构行时，才在 `article-fields.json` 留存对应的公开字段。快照不保存整段脚本或页面状态。离线读回重新核对来源位置与结构。旧快照缺这些字段时按现有可见内容提取，无法恢复的公式和未决署名保留诊断。

- 正文图片的相对路径若与同页图集中显式 `https://pub.mdpi-res.com` 链接的完整路径一致，保留正文 URL 并将该 CDN 链接（含原 query）作为 `download_url`。不凭文件名拼接 CDN 地址；没有同路径链接时沿用原候选。真实 `math11030657` Figure 1 的原 HTML、PNG 和最终文章回放约束该行为，见 `tests/golden/test_acquired_article_assets.py`。
- 旧版 HTML 的科学附录可位于 `.html-back` 内：标题为 `Appendix` 的 `section[id^=app]` 需要连同正文复制，避免遗漏附录表格；父附录已纳入时不重复复制嵌套子节。这不包含 Supplementary Materials 下载区。真实 `math11030657` 的 Appendix A / Table A1–A4 约束该边界。
- 参考文献的 CrossRef 链接保留为 `Reference.doi`，同时继续清理可见引用中的 Google Scholar / CrossRef UI 文案；缺 DOI 时不生成字段。真实 `membranes15030093` 首、中、尾条约束作者、题名和 DOI。
- 表注中保留的书目／表格 fragment 若对应原 DOM 的书目或表对象，使用同篇 HTTP(S) 来源页的对象地址；表格弹窗 ID 按其 wrapper 显式链接映射到可见表对象 ID。原 HTML ID 不在 Markdown 输出中时不假造本地目标；无有效来源基址时保留无跳转文字。全部、部分、不输出参考文献或过滤附录时均保留对象身份。真实 `math11030657` 的 B68、B69、Table A4 见 `tests/golden/test_retained_object_links.py`。

<a id="rule-mdpi-browser-html-cleanup"></a>
<a id="rule-mdpi-display-object-anchoring-dedupe"></a>
### MDPI 正文与附录图表的原位及图集副本

- 已按源 ID 和打开目标配对的图表弹窗，其独有图注、说明和链接跟随原位图表。可见文字相同而链接目标或科学上下标不同的内容分别保留。

- 正文和附录已有的图表在所属节点渲染，保留嵌套列表中的表格、图注和脚注。图集包装器的 `media_<对象 ID>` 指向已有图表，且二者弹窗片段集合相同时，合并图注和已对应的图像。图集独有的说明保留在所属对象处。单独由图集提供的对象按原文链接或唯一图表编号就位，未引用的对象依源序置于书目前或内容末尾。图片 alt 使用短标签，完整说明在图注内呈现。
- 新模板的图件按钮在清理前保留其论文图片。正文表格包装器按 ID 和片段链接匹配正文容器外的 `.html-table_show`，复用原图 URL、图注、表格及脚注渲染。新旧模板回放见 [MDPI golden](../tests/golden/test_mdpi_provider.py)。
- 代表性 HTML：
  - [`../tests/fixtures/golden_criteria/10.3390_su12072826/original.html`](../tests/fixtures/golden_criteria/10.3390_su12072826/original.html)
  - [`../tests/fixtures/golden_criteria/10.3390_rs16010010/original.html`](../tests/fixtures/golden_criteria/10.3390_rs16010010/original.html)
- 边界说明：
  - 复杂 HTML table 可以降级为单个去重文本块；这条规则不承诺所有 rowspan/colspan 都能无损还原，但不允许重复 caption、丢失锚定位置或拆成散乱多行字段。
  - 已在正文图片块消费的 figure / table 资产必须通过 URL、路径或 basename 等价关系从尾部 `Figures` / `Tables` 附录中过滤。
  - PDF fallback 不适用本 HTML display object 锚定规则；PDF 图片只由共享 PDF 转换导出并按正文 asset 记录。

<a id="rule-mdpi-formula-inline-display-rendering"></a>
### MDPI formula 必须区分 inline 与 display 渲染

- MDPI MathML 必须进入共享 MathML -> LaTeX 转换链路；`.html-disp-formula-info` 和 `math[display=block]` 渲染成 `$$ ... $$` Markdown 块并保留源站 `(1)` / `(2)` 编号；段落内 inline 公式、变量、上下标和 `html-italic` / `html-bold` 样式 wrapper 必须保持行内；没有 MathML 的 HTML-only 化学式 / 反应式必须保留 `<sub>` / `<sup>` 语义并压缩成单个公式块。
- MDPI browser DOM 中相邻且由 `MathJax-Element-*` / `*-Frame` 对应的 Preview、渲染 frame 和公式 script 属于同一个公式；只保留一份源 MathML，Preview 为空时使用 script 的 MathML / TeX，不能把渲染 UI 再输出为空公式。真正缺失的公式仍保留 `[Formula unavailable]`，MDPI 提取及文章质量的 `formula_missing_count` 必须对应实际占位数。
- 代表性 HTML：
  - [`../tests/fixtures/golden_criteria/10.3390_math11030657/original.html`](../tests/fixtures/golden_criteria/10.3390_math11030657/original.html)
  - [`../tests/fixtures/golden_criteria/10.3390_w15040758/original.html`](../tests/fixtures/golden_criteria/10.3390_w15040758/original.html)
  - [`../tests/fixtures/golden_criteria/10.3390_ijerph18094484/original.html`](../tests/fixtures/golden_criteria/10.3390_ijerph18094484/original.html)
  - [`s23010001 真实 browser DOM`](../tests/fixtures/golden_criteria/10.3390_s23010001/acquisition/assets-2026-09-15/mdpi-headless-002-browser_dom.html)：同一 CO₂ 公式的 Preview、frame、script 重复表示。
- 边界说明：
  - 段落内只包裹 inline 文本、citation、inline MathML、`<sub>` / `<sup>` 或样式 span 的 MDPI `div` wrapper 应在 provider DOM 阶段转为 inline；真正的 display formula、figure/table、HTML table、list、heading、section、references 不适用这条 inline 化规则。
  - 公式编号只保留源站显式编号；provider 不为了单调性重编号，也不为无编号公式创建 `Equation n.`。

<a id="rule-mdpi-references-numbering-link-cleanup"></a>
### MDPI references 必须保留源编号并清理站点链接

- MDPI reference `li data-content` 里的出版社编号必须写回 raw citation，并在最终 References 中保留为编号列表；Google Scholar / CrossRef / PubMed / Green Version 等 UI 链接不能进入 Markdown 或 reference raw text；全文 references 优先于 metadata / Crossref fallback。
- 代表性 HTML：
  - [`../tests/fixtures/golden_criteria/10.3390_w15040758/original.html`](../tests/fixtures/golden_criteria/10.3390_w15040758/original.html)
- 边界说明：
  - MDPI references 只保留源 HTML 已提供的编号；metadata / Crossref fallback references 不在 provider 内人工补号。
  - 只清理 reference UI 操作链接，不删除 citation 标题、期刊名、DOI 或正文内正常链接。

<a id="rule-mdpi-body-semantics-chrome-removal"></a>
### MDPI article body 必须保留正文语义并移除 chrome

- MDPI selected-browser HTML 只能从 article container 中抽取题名、摘要、正文 section、references、figures、tables、formula 和明确 supplementary section；article menu、下载按钮、分享/引用/metrics、SciProfiles 等站点 chrome 不能进入最终 Markdown，也不能通过全页后缀扫描把正文外链接误判为 supplementary。`#html-keywords` 中的关键词组进入 `metadata.keywords`。同面板独立标注的数学学科分类（MSC）在原位置作为前置信息保留。
- 代表性 HTML：
  - [`../tests/fixtures/golden_criteria/10.3390_membranes15030093/original.html`](../tests/fixtures/golden_criteria/10.3390_membranes15030093/original.html)
  - [`../tests/fixtures/golden_criteria/10.3390_s23010001/original.html`](../tests/fixtures/golden_criteria/10.3390_s23010001/original.html)
  - [`../tests/fixtures/golden_criteria/10.3390_foods10081757/original.html`](../tests/fixtures/golden_criteria/10.3390_foods10081757/original.html)
- 边界说明：
  - MDPI XML 链接不是本 provider 的 success route；waterfall 和 PDF fallback 语义归 [`providers.md`](providers.md)。
  - Markdown 归一化只能压缩单行内多余空格/制表符，不能压平 `\n\n` 块边界或行首 heading；否则 ArticleModel 会把 HTML 主路径误判为非全文并触发 PDF fallback。
  - `asset_profile=all` 只扩展明确 supplementary/app section 内的 `/s1` 等附件链接；普通正文里的 `Download` 字样不能作为全局附件发现规则。
  - PDF fallback 不适用本 HTML 清洗和资产发现规则；PDF 图片只由共享 PDF 转换导出并按正文 asset 记录。

## ACS

<a id="rule-acs-silverchair-body-assets-references"></a>
### ACS 当前 Silverchair 页面必须保留完整正文并隔离嵌入 viewer

- 文章顶部 `.widget-ArticleTopInfo .wi-footnotes` 中的通讯与利益冲突注记保留为论文前置内容。摘要区内的 Visual Abstract 与主文图片按各自来源定位保存，单独记录下载状态。
- ACS 表注中的补充材料链接按出版社站点解析为绝对 URL；例如 `/acsodf/article-supplement/…` 保留在 `https://pubs.acs.org` 下，不能在 Markdown 中变成本地绝对路径。
- ACS selected-browser HTML 必须把当前 `.article-body` 作为完整提取根，等待 `.article-body` / `.widget-ArticleFulltext` 稳定，并保留正文 section、table、`.fig.fig-section`、MathML formula 与 `.ref-list .ref`；Supporting Information 中动态加载的 Figshare `<article>` 不能被通用 content selector 误选为正文。
- 代表性 replay：
  - [`../tests/fixtures/golden_criteria/10.1021_acsomega.4c03987/original.html`](../tests/fixtures/golden_criteria/10.1021_acsomega.4c03987/original.html)：Silverchair 正文、图表、附件和参考文献来源。
  - [`../tests/fixtures/golden_criteria/10.1021_acsomega.3c06992/original.html`](../tests/fixtures/golden_criteria/10.1021_acsomega.3c06992/original.html)：Silverchair 公式、图表和参考文献来源。
  - [`../tests/fixtures/golden_criteria/10.1021_acsomega.2c02828/original.pdf`](../tests/fixtures/golden_criteria/10.1021_acsomega.2c02828/original.pdf)：历史存档由当时的 Camoufox 捕获，记录 `article-pdf` 回退。ACS 当前使用 [Solverr Chrome](browser-backends.md)。
- 边界说明：
  - figure normalization 把一个 `.fig.fig-section` 折叠成一条带 label/caption 的正文图，不输出 `Open figure viewer`、`View Large`、`Close modal` 或重复 modal 文本；`/view-large/figure/` 仅保留为来源关联，不触发额外查看器请求；正文真实 `DownloadImage.aspx` 包装必须继续解析为签名原图，CDN `m_*.png` 按 preview 质量规则处理。
  - references 必须从清洗前的 `.ref-list .ref` 提取可见 citation；优先读取 `.year`，并移除 Crossref/ADS/OpenURL 操作 chrome，再由 provider 渲染一份编号 references。
  - supplementary 只从清洗前的 `.widget-ArticleDataSupplements` 建立独立 scope，并只接受稳定 `/article-supplement/` publisher 链接；嵌入 Figshare downloader 不作为 canonical 附件。
  - PDF fallback Markdown 仍由共享转换器负责；页面 footer 和双栏 references 顺序是 PDF 布局限制，不应反向写成 ACS DOI 特例。

## IOP

- 可见 bibliography 未加载时，可使用原始 HTML 的 `citation_reference` 元数据。空条目不生成引用，但保留后续条目的原始编号，避免正文引文错指；书籍条目保留 `citation_publisher`。真实 `ac3460` 的第 31 个 meta 为空，最后一条 Geurts / Extremely randomized trees 必须仍编号 45 并对应正文 `[45]`，不能重排为 44。

<a id="rule-iop-body-challenge-cleanup"></a>
### IOP article HTML 必须拒绝 challenge 并清理站点 chrome

- 全文入口前独立的图示授权更新保留为前置信息。版权面板的标准声明须和链接指向同版，原链接末尾的斜线可有可无。另有说明或版本不一致时仍保留原文。致谢后的数据、代码、利益冲突及署名分工按各自的标题与相邻折叠面板确认。姓名缩写不能单独建立作者关联。
- 编号算法标题与紧随其后的单列表明确配对时，保留步骤起始编号及其两侧的不间断空格。算法标题内强调、上下标和引文保持原有嵌套。
- 只跟进本篇的补充材料索引。索引中带文章前缀的文件入口需核对期刊路径、论文身份、控件标识和文件名。原有 `SM` 与 `supp` 数字编号的文件名可以不同。已发现但地址缺失或归属不明的入口仍报告未解决。换签只在同标识、同一公开地址下视作同一文件，每个点击位置均保留。
- IOPScience selected-browser HTML 只能从 article body / `articleBody` 语义容器中抽取题名、摘要、正文 section、body table、formula image、figure caption 和 references；`Download PDF`、metrics、citation/export、导航、相关内容和 Radware/hCaptcha challenge 页面不能进入最终 Markdown。
- 代表性 HTML：
  - [`../tests/fixtures/golden_criteria/10.1088_1748-9326_ab7d02/original.html`](../tests/fixtures/golden_criteria/10.1088_1748-9326_ab7d02/original.html)
  - [`../tests/fixtures/golden_criteria/10.1088_2058-9565_ac3460/original.html`](../tests/fixtures/golden_criteria/10.1088_2058-9565_ac3460/original.html)
- 代表性 PDF：
  - [`../tests/fixtures/golden_criteria/10.1088_1748-9326_aa9f73/original.pdf`](../tests/fixtures/golden_criteria/10.1088_1748-9326_aa9f73/original.pdf)
- 边界说明：
  - IOP PDF fallback 只接受真实 PDF magic bytes 或 `application/pdf` payload；Radware/hCaptcha HTML wrapper 必须被拒绝。
  - IOP 图注内的下载提示与按钮必须在 DOM 范围一并清除，不能只删按钮而留下 `Download figure:`；科学图注及正文中正常讨论下载的文字保留。
  - IOP `math/tex` 公式已经渲染成 Markdown LaTeX 时，公式 GIF fallback 不作为 body asset 下载；正文 `_online` figure preview 作为已接受的 figure 资产诊断处理。
  - IOP Appendix figure caption 已经出现在正文时，尾部 fallback `Figures` 可以保留图片，但不能重复整段 caption；已原位内联的正文 figure 资产仍保留其 caption 诊断字段。
  - 本 provider 不实现未授权的 IOP XML/PDF TDM route。

## Royal Society Publishing

<a id="rule-royalsociety-silverchair-markdown-cleanup"></a>
### Royal Society Silverchair figure caption 与原图分层必须保真

- Royal Society Publishing 的 Silverchair HTML 图像资产必须从 `div.fig-section` 读取真实 figure label/caption，并把 `DownloadImage.aspx` 中的签名 CDN 原图、`/view-large/figure/` HTML 查看页和 `m_*` preview 分别建模为 `full_size_url`、`figure_page_url` 和 `preview_url`；查看页不能冒充原图。
- 正文章节链接在 Markdown 中保留同篇来源页的可定位目标：原始 `#fragment` 对应标题 `id` 时使用该 ID；Silverchair 的 `data-legacyid` 别名只按原 DOM 显式映射到标题真实 `id`。使用 HTTP(S) `source_url` 构成绝对链接，不猜测 Markdown 阅读器的标题 slug；没有明确目标或有效基址时保留原链接，其他链接不受此规则影响。真实回归：`10.1098/rsif.2019.0334` 的 6 个 `#s2` / `#s3` 链接。
- 代表性 HTML：
  - [`../tests/fixtures/golden_criteria/10.1098_rsta.2019.0558/original.html`](../tests/fixtures/golden_criteria/10.1098_rsta.2019.0558/original.html)
  - [`../tests/fixtures/golden_criteria/10.1098_rsos.150470/original.html`](../tests/fixtures/golden_criteria/10.1098_rsos.150470/original.html)
- 边界说明：
  - 这条规则只针对 Royal Society Publishing/Silverchair 的 HTML figure wrapper；共享 figure container 判定只接受真实 `<figure>`、精确 `class="figure"` 这类显式通用 figure 容器，或显式 Silverchair `fig fig-section` / `js-fig-section` / 受这些祖先约束的 `graphic-wrap`，不能因为普通正文 wrapper、section、anchor id/href 中出现 `-f` 或 `figure` 就提升为 figure。
  - 原图入口必须在删除 `.download-slide` 前从原始正文 DOM 提取；caption 仍从清理后的 DOM 获取，避免 `<sub>` / `<sup>` 等 inline markup 引入额外空格。
  - 在同一 `.fig-section` 内读取原图、预览和查看页，按显式 ID 关联弹窗，在原文位置输出图及图注。核对下载控件中的 CDN 域名、签名参数和文件 basename，避免把分组 slide 的邻图配给当前图。不同源 figure 可复用同一个图像地址。正文无匹配原图时继续通过 viewer 发现，最后使用预览。
  - 文章栏的后置声明和表格行由来源 DOM 组装。查看器、弹窗副本及下载操作在对象范围内排除；同一栏的标题、单元格、脚注及普通链接按源序保留。
  - PDF fallback Markdown 统一由 shared `pymupdf4llm` 转换产生；`body/all` 且允许 artifact 落盘时，PDF 图片由 shared 转换导出到 `<doi>_assets/`。provider 负责获取并校验真实 PDF、设置 source/route；所有层均遵守 [PDF 转换边界](#rule-pdf-conversion-boundary)，禁止额外格式清洗。
  - HTML 正文已包含可读 figure caption 时，远程图 URL 可以只作为资产原始链接保留；最终 Markdown 至少要保留 caption 文本，不能输出空 caption placeholder。

## IEEE

<a id="rule-ieee-real-html-semantics"></a>
<a id="rule-ieee-html-structure"></a>
### IEEE REST HTML 必须保留正文结构和标题层级

- 图像或图注位于脚本型链接内部时，去掉链接动作，保留其包裹的论文内容。

- IEEE Xplore REST `#article` HTML 要按真实 DOM 结构抽取正文，而不是依赖 synthetic 片段。`SECTION I.` 这类裸 marker 必须清理；`div.section` / `div.section_2` 嵌套层级必须保留为主节 `##`、字母子节 `###`、数字子节 `####`；`tex-math` / `disp-formula` 必须渲染成可见 LaTeX，不能输出 `[Formula unavailable]`。Xplore 表题中作为字符数据提供的 `$…$` 同样按公式处理，不能二次转义为字面 TeX。
- 代表性 HTML：
  - [`../tests/fixtures/golden_criteria/10.1109_ACCESS.2024.3352924/original.html`](../tests/fixtures/golden_criteria/10.1109_ACCESS.2024.3352924/original.html)
  - [`../tests/fixtures/golden_criteria/10.1109_CICTN64563.2025.10932570/original.html`](../tests/fixtures/golden_criteria/10.1109_CICTN64563.2025.10932570/original.html)
  - [`../tests/fixtures/golden_criteria/10.1109_TBME.2024.3434477/original.html`](../tests/fixtures/golden_criteria/10.1109_TBME.2024.3434477/original.html)
  - [`../tests/fixtures/golden_criteria/10.1109_TCOMM.2024.3395332/original.html`](../tests/fixtures/golden_criteria/10.1109_TCOMM.2024.3395332/original.html)
  - [`../tests/fixtures/golden_criteria/10.1109_TDEI.2024.3373549/original.html`](../tests/fixtures/golden_criteria/10.1109_TDEI.2024.3373549/original.html)
  - [`../tests/fixtures/golden_criteria/10.1109_TE.2024.3376795/original.html`](../tests/fixtures/golden_criteria/10.1109_TE.2024.3376795/original.html)
  - [`../tests/fixtures/golden_criteria/10.1109_TIM.2024.3509573/original.html`](../tests/fixtures/golden_criteria/10.1109_TIM.2024.3509573/original.html)
- 边界说明：
  - 这条规则不要求修复 publisher 源 HTML 中已经损坏的 caption 字符串；坏源样本只作为输入事实保留，不提升成主干 citation range 修复规则。

<a id="rule-ieee-landing-metadata-references"></a>
### IEEE landing metadata 和 references payload 必须覆盖 fallback

- IEEE landing metadata 的 IEEE Keywords / Index Terms / Author Keywords 要进入 `metadata.keywords`；IEEE `/rest/document/{article_number}/references` 成功返回非空 references 时，文章模型必须使用该 payload 的可见 citation text，不能把 Crossref / metadata fallback 追加到 numbered references 后面。payload 不可用或为空时，才保留 metadata / Crossref references。
- 代表性 HTML / metadata：
  - [`../tests/fixtures/golden_criteria/10.1109_ACCESS.2024.3352924/landing.html`](../tests/fixtures/golden_criteria/10.1109_ACCESS.2024.3352924/landing.html)
  - [`../tests/fixtures/golden_criteria/10.1109_ACCESS.2024.3352924/references.json`](../tests/fixtures/golden_criteria/10.1109_ACCESS.2024.3352924/references.json)
- 边界说明：
  - 这条规则是 IEEE 对 [全文 references 优先于 metadata/Crossref fallback](#rule-fulltext-reference-priority) 的 provider 入口约束；不禁止 metadata-only 结果用 fallback references。

<a id="rule-ieee-mediastore-body-assets"></a>
### IEEE mediastore 正文图表资产必须锚定并按身份优先级去重

- IEEE dynamic HTML 中的正文 `figure-full` / `figure-full table` mediastore 图片必须抽取为正文 figure/table 资产，在首次 caption 位置以内联图片锚定；正文公式图片只能作为 formula fallback，不能抢占 table/figure 资产身份；`/assets/img/icon.support.gif` 这类 support icon 必须排除。
- 代表性 HTML：
  - [`../tests/fixtures/golden_criteria/10.1109_CICTN64563.2025.10932570/original.html`](../tests/fixtures/golden_criteria/10.1109_CICTN64563.2025.10932570/original.html)
  - [`../tests/fixtures/golden_criteria/10.1109_TBME.2024.3434477/original.html`](../tests/fixtures/golden_criteria/10.1109_TBME.2024.3434477/original.html)
- 边界说明：
  - 已锚定正文图表不得在尾部 Figures / Tables 附录重复追加，归共享 [正文已内联 figure 时避免重复追加尾部 Figures 附录](#rule-no-trailing-figures-appendix) 约束。
  - 这条规则只约束正文 figure/table/formula 资产；supplementary / multimedia 文件附件见 [Supplementary discovery 必须来自明确附件 scope](#rule-supplementary-discovery-explicit-scope)。

<a id="rule-ieee-html-access-waterfall"></a>
### IEEE HTML 可用性与 fallback 顺序

- IEEE block-page 检测只能使用人可见的页面文本；`script/style/svg/noscript/template` 中的 `captcha`、challenge 或 access token 不能拒收已经就绪的真实 `#article`。页面可正常发起自身 REST 子请求，DOM-only 验证不读取 REST response body 时也不能在网络层阻断该请求。可见区域中的验证码、人工验证或访问阻断文案仍必须 fail closed。
- provider 路由、REST/DOM readiness 和 PDF fallback 细节参见 [`providers.md` 的 IEEE provider 说明](providers.md#ieee)。

本规则只约束检测语义，不改变既有 route 顺序。

## Copernicus

<a id="rule-copernicus-xml-jats-rendering"></a>
### Copernicus NLM/JATS XML 必须保留正文结构、公式、图表和 references

- Copernicus XML 主路径要从 NLM/JATS 结构中提取标题、作者、摘要、正文 section、figure/table caption、表格、MathML display formula、data/code availability、supplementary link 和 references，不能只把 XML 当纯文本拼接。
- 图表以 XML 自有 `label` 为准。仅在缺少该元素、关联页面的 DOI 与主件相符、两边同一 ID 唯一且对象类型一致时，取对应面板唯一的 `caption-number`。保留原始 XML 和页面，锚点仍指向该 XML 对象。没有独立面板的续表不按文件名或次序补号。
- 对 `mfenced` 明确将 `open` 或 `close` 置空的 MathML，保留单侧定界符。在解析副本中只移除同一 `mrow` 内配对的 Copernicus `xmltex` 字号包装指令，使转换器能读取原式。保留公式内容、未知指令与原始快照，不改写源 TeX。
- 多行陈列式在同一顶层 `mtable` 中混用 `mtr` 与唯一的 `mlabeledtr` 时，若整式没有 `label`，取编号行的首格作为整式编号。保留所有续行和对齐关系。空编号、多个编号行不按顺序推断整式编号。
- 书目中的显式数字 label 以 `1.` 等形式保留一次，正文和 DOI 取自对应的 mixed-citation。
- 空 `xref[ref-type=bibr]` 按 `rid` 指向的真实书目 label 恢复可读引文；Copernicus natbib 标签仅取已有作者年份短标签，多目标保持源顺序。已有显示文字不改写，未知目标明确报告，链接指向同篇官方 XML 对象，不能依赖可能被过滤的本地 References。
- 代表性 HTML / XML：
  - [`../tests/fixtures/golden_criteria/10.5194_acp-24-1-2024/original.xml`](../tests/fixtures/golden_criteria/10.5194_acp-24-1-2024/original.xml)
- 边界说明：
  - 这条规则不承诺所有复杂表格布局都能零损失复原；复杂表格降级语义仍归 [按来源行组和单元格关系交付表格](#rule-table-flatten-or-list)。
  - PDF fallback 的正文 Markdown 走共享 PDF 转换，不适用本 XML 结构规则；PDF 图片只作为导出正文 asset 记录。

## Oxford Academic 层级、引用身份与后置内容

- 结构化摘要在一个二级 Abstract 下按原件顺序保留三级小标题、段落和链接；文章模型的正文从摘要之后开始。

- 图资产按同一 DOM 图片关联 `figure`、外层 `.fig-section` 和嵌套 `.graphic-wrap` 的发现结果，在下载前合并为一条逻辑资产；不同子图分别保留。原图候选只来自页面显式属性／链接（含 Silverchair 下载控件），沿用原签名，不通过去掉文件名 `m_` 猜测地址，也不改变不同尺寸 URL 的请求身份。
- 正文原位使用显式原图 URL；下载成功后替换为本地原图，未下载时保留远程原图，不追加重复 Figures。只有原图缺失或获取失败才尝试预览；预览成功仍原位内联，记录 `download_tier=preview`、Oxford `preview_fallback` 和 `preview_accepted=false`。即使尺寸达标也保留 `asset_fidelity_degraded`，资产与整体验收为 degraded，全文获取保持成功；降级只进入报告／诊断，正文不增加提示。两种图片都失败时沿用资产失败报告。
- 在文章范围内移除 `#Toolbar`、工具栏包装及引用和分享弹窗。正文中的 `PDF`、`Share` 等词保留。表格的 inline 和 modal 呈现按同一个表包装器关联。
- 附件区保留可点击链接，以文章 URL 解析相对地址；附件去重、资产范围与下载语义沿用现有契约。结构化摘要复用行内渲染保留上下标和公式，并保留段落、语言、顺序和来源信息，组装时不用纯文本摘要覆盖。
- 清理作者信息卡前按显式脚注目标 ID 采集作者关联，输出姓名与注释；没有关联信息时保留原注释，不根据作者顺序推断。`nwae442` 原网页没有共同贡献脚注的作者关联。
- 参考文献仅依据明确 DOI 超链接修复同一 DOI 的断裂空格并合并重复表示；保留编号、条目顺序、书目信息及不同 DOI。共享图注渲染仅在同一逻辑图内合并相同规范图注的有号／无号候选，优先保留明确图号；不同图号、不同图注与子图说明继续保留。
- 原始 HTML 与身份／来源记录见 [`nwae442`](../tests/fixtures/golden_criteria/_scenarios/oxford_nwae442/source.json)。上述行为仅适用于 HTML，不处理 PDF 转换输出。
- Silverchair 原文的同级 DOM `h2` / `h3` / `h4` 必须按各自层级渲染，防止组装时丢弃没有直属段落的父章节；同名标题按原文出现顺序处理。
- 引用 Crossref 控件中的期刊 `(ISSN)` DOI 不能作为被引论文 DOI；保留原文可见作者、题名和出版信息。
- Oxford 的 `h2.backacknowledgements-title` 及其辖下的 Funding 子标题按后置材料保留。独立 `h2.section-title` 声明保持正文身份。两种结构均按原始资助段落登记，见 [Oxford 三份 Funding 对照](../tests/golden/test_oxfordacademic_provider.py)。Oxford 和 Frontiers 的声明均保留在原文书目之前。Frontiers 依据 JATS 声明区与致谢标签标记为 `back_matter`，独立于主文充分性和参考文献。
- 对应阶段：`provider-html-or-xml-extraction`、`section-classification`、`article-assembly`、`references-rendering`。Owner：`_oxfordacademic_html` 与 `frontiers`。原文证据为 `10.1093/bioinformatics/btaa161` 和 `10.3389/fmars.2023.1101972`；回归见 [`test_reviewed_publisher_content.py`](../tests/golden/test_reviewed_publisher_content.py)，逐项比较原文标题、正文文本片段和全部可见引用。

## 跨来源的内容保留与验收

共享 heading、inline whitespace、citation sentinel、DOI 与 formula 识别复用现有代码 owner；provider 只覆盖自身不同的语义。

AMS 在正文 DOM 中解析行内和独立公式的相对图片地址。优先使用已有 MathML 或 LaTeX，图片下载后引用本地文件，未下载时保留绝对地址。仅在同一公式的全部图片候选均确认返回 404 或 410 且没有可用表达时输出 `[Formula unavailable]`，按公式对象累计 `formula_missing_count`，保留失败记录。超时、权限受限或未请求下载不计入确认缺失。弹出层中与同图下载文件对应的重复展示只算一幅，保留独立子图、图注和链接。

Springer Classic 的非编号 author–year 文献列表按原顺序保留，不添加正文并不存在的编号；Springer 参考文献链接中的 `%2F` 在该 provider 内解码后识别 DOI。AMS 优先从可见 author–year 条目及其 DOI 链接提取引用，保留旧式含角括号的 DOI。图片形式的 Wiley 公式和 AMS 表格只保留资产身份，不声称 OCR 或结构化单元格还原。 Wiley 公式的 `/cms/asset/` 与 AMS 表格的 `/view/` 图片地址在 provider DOM 阶段按同篇 `source_url` 解析，再形成 Markdown fallback；preview/full 候选分别保留，远程 URL 不代表已下载，本地资产路径不参与解析。

Springer、Wiley 及共享浏览器 PDF 回退在 HTML/PDF 双失败时保留底层 PDF 失败的精确原因 trace；最终内容分类与既有降级规则一致。

JATS 已知公式容器内的 `inline-graphic` 与 `graphic` 均可作为图片回退，保留 MathML／TeX 优先级；容器外普通行内图片不因此升级为公式。PLOS XML 入口复用既有 DOI 图片路由，将同篇 inline-graphic 的 `info:doi` 身份解析为官方地址并进入原有资产链路；无有效图片仍报告缺失，不将图片地址保留称作 TeX 恢复或像素已下载。 PLOS 组装按同篇 info:doi 对象身份精确匹配资产，不能因官方 `/article/file` 端点相同而合并不同 query 的图片。已下载对象原位使用各自本地文件，未下载对象保留各自官方 HTTP 地址及来源并进入完整资产分母；规范源身份可保留在 Article 资产来源字段，临时组装表示不得泄漏到正文，重复渲染应稳定。

Taylor & Francis 弹窗表格按控件身份与正文位置配对。CSV、页面内嵌数据与存档 HTML 回放均不按行数、列数或字符数截断。通用表格网格仍限制跨度展开，容量不足时保留源单元格的行列顺序。弹窗原图继续按图号、目标地址和来源验证。

外部 XML 默认允许 64 MiB、250,000 个节点和 128 层深度，保留实体与外部引用防护。内嵌 MathML 仍使用原有独立限制。

Taylor & Francis 的引用链接同时可能含当前页面 `doi` 与被引条目的 `refDoi` / `doiOfLink`；引用 DOI 仅从后两者或该条目的 getFTR `data-target` 补齐，不误用页面身份。复用共享编号引用文本抽取；回归见 `tests/golden/test_reviewed_remaining_provider_content.py`。

Taylor & Francis 的相邻 `.NLM_disp-formula-image`／`.NLM_disp-formula` 属于同一公式，只保留一个表示：优先真实 MathML／TeX；只有 MathJax CHTML 展示树时，不把字形顺序当作源公式，改用该对 `data-formula-source` 的官方图片地址。地址按同篇 `source_url` 解析，并进入既有 formula 资产链路；配对不跨正文，同一 URL 在不同公式的合法复用不去重。`//:0` 不是可用图片，无可用内容时保留缺失提示和 missing 计数。官方地址可输出不等于图片已下载或像素可读。

### 局部内容验收

- PDF 请求带有目标身份且身份结果为 `insufficient` 时，必须通过既有标题匹配才能接受；缺少、空白或不匹配的标题均返回 `pdf_identity_unverified`，清理临时文件并继续既有回退。独立 DOI 成功不要求标题；底层无目标身份调用契约保持。`allow_pdf_only` 不绕过身份验收，也不改写转换器输出。
- Oxford Academic `.table-wrap-foot` 按 DOM 顺序紧跟对应表格，位于下一正文块之前；保留标记、强调、公式和链接，移除下载控件。
- Science 按致谢区明确、可见的同级粗体声明标签切分数据、代码及材料可用性内容；标签可以位于混合段落中，内容截止于下一个同级声明标签。保留原文标题、链接、引用和行内格式；混合数据／代码声明归 `data_availability`，纯代码归 `code_availability`。普通致谢、基金、贡献和利益声明保留原有标题、正文及源顺序；可用性声明不增加正文充分性。
- Science 保留声明中的书目 fragment 仅按原 DOM `.citations[id]` 核验后转换为同篇来源页对象地址，无有效 HTTP(S) 来源基址时保留无跳转文字；不依赖最终 `include_refs` 筛选，也不把普通同名 ID 当成书目。真实 `science.abp8622` R43 与 `science.adp0212` R49 见 `tests/golden/test_retained_object_links.py`。
- AIP 在同一来源图对象内关联正文和弹窗表示，保留完整图注和正文讨论。补充区中只在 Figshare viewer 出现的文件名、落地页和直链由对应记录保留，去除按钮、统计和显示状态。来源见 `10.1063/5.0188905`；不扩大为全局相似段落去重。
- arXiv 源码图发现支持 `figure` / `figure*` 与已由原始 TeX 验证的 `extdatafigure` 环境，后者使用 `extdatacaption`；保留原始图路径、caption 和 label。不扩展为通用自定义 LaTeX 环境展开；来源样本为 `2606.00587v2`。

- Springer/Nature 的 `.c-article-section__figure-description` 中的下方图注及公式图片与所属 figure 一起输出，保留其独立段落和对象链接。排除已识别的下载控件；公式图片不得作为下一张正文图重复提取。Springer 的未知、未编号图片不得按出现次序配给下一张编号图；其他 provider 的既有策略不变。`nature13376` 的四张原图及四张 extended-data table 图片由同篇真实响应回归，表格图片不作 OCR 或单元格恢复。
- Nature 的 expandable box 保留可展开内容；仅含图片的 `.c-article-box__content` 将原始标题作为该图片的粗体说明保留在原位置，避免生成仅有图片而被省略的正文节。真实 `s41467-022-32108-3` 验证两段 Box 原文，`s42003-021-02908-2` 验证图片型 Box 的标题与同篇 PNG。隐藏界面文字的过滤不变。

### 按证据保留出版社图片候选与 arXiv 结构

- ACS／Royal 的原始文章可能只有缩略图、查看器和 `DownloadImage.aspx` 包装；独立查看器中存在直链不能证明文章也有普通直链。保留同图、同 CDN 的解包装检查；ACS 仅使用正文提供的图片候选，Royal 因真实分组 figure 反例保留该路径。原文回归见 `tests/golden/test_requested_template_evidence.py`。
- PNAS 在公式规范化前按实际文章 URL 解析相对图片地址，保留绝对地址的原域名。旧版正文 `figure.graphic`、`[role=math]` 和独立公式中的唯一源图，只有在 PNAS 官方域名、同篇 DOI 和 `/cms/<DOI>/asset/<标识>/assets/graphic/<文件>` 均匹配时，才登记为 `full_size_url`。显式原图和独立查看页沿用原规则。存在多个来源或预览标记时不提升。小尺寸公式图仍需精确匹配目标并通过图片和占位图校验，计入公式降级。该规则用于新提取与新索引，历史归档保持原样。[原始响应来源与脱敏记录](../tests/fixtures/golden_criteria/_scenarios/pnas_1222477110/source.json) · [正文与索引回放](../tests/golden/test_pnas_source_sections.py) · [构造的边界变体](../tests/unit/test_pnas_source_sections.py)
- PNAS 仅下载原图，不下载 preview；仍可从已有 figure-page 入口识别原图，并保留原图的浏览器恢复；浏览器 canvas/已加载图片须精确匹配目标 URL，不能以页面上的 preview 替代原图。原图失败按现有失败／远程资产验收报告，不以缩略图冲销。`tests/unit/test_provider_asset_candidate_boundaries.py` 覆盖串行浏览器和普通执行路径。其它 provider 的 preview 契约不变。
- arXiv HTML frontmatter 和 bibliography 只使用已验证的 LaTeXML 选择器，并通过官方摘要页和 ID 补齐 metadata。
- Science 原生 canvas 导出字节单独记录 `capture_kind=browser_canvas_export`，HTTP 状态为未知。导出 helper 自带的 status 不能当成真实 HTTP 状态；文章导航 challenge 也不能替代图片请求 challenge。

<a id="rule-arxiv-object-and-inline-svg"></a>
### arXiv LaTeXML 图形表示与合法重复位置

- 多行署名出现在最后一人的单位栏时，只有原署名前缀及逗号续接的各行人名与同版官方作者顺序逐项吻合，才按续行作者处理。保留换行后独立列出的机构。作者星号与异页脚注明确对应时保留该关系，无定义时保留原标记。题名前报告号的可见值归前置区域。
- 同一姓名节点中多行并列、只有部分作者带上标时，按行对照同版有序名单，保留未带标记的作者。贡献声明须与原文标记和指称范围同时相符。同号脚注按各自定义和指回区分，联合邮箱没有明确归属时保留未指名地址。
- 摘要和关键词之后的独立署名块，须在各行姓名与同版名单逐一相符、标记和机构全部对应、联系人与原作者卡明确吻合时，才登记到前置信息。两处原文和单独的项目链接均保留。未指名的联系人不按地址猜配。
- 书目与附录之间的无题说明只指向后续附录时，按独立文后段保留原文和链接。仅有一个无链接段落时，须同时看到前面的正文章节和书目的标题或条目，才归入文后。独立的说明不接回文章开头的图。
- 书目之后独立出现且有原文引用的图保留其文后位置、图号和正文引用。不要从图的 ID 推造附录标题。行表头内纯换行的排版格保留格内文字和断行，独立数据网格仍按表格处理。
- 带明确题注编号的程序清单保留题注、程序和各自的引用。只有同一清单控件携带的纯文本与可见程序逐行吻合，才采用源码缩进和引号，核对时允许 LaTeXML 排版的单引号和反引号。没有对应证据时沿用可见各行，不把内嵌数据地址当作文件链接。
- 清单排版标记与可见着色范围逐字对应时，程序文本保留空格和换行，代码块的可选 `colors` 数组记录每一段的来源、六位前景色和本块文本内从零开始的字符范围，含起点、不含终点。交付时内容先转义，再按原位生成 `pre`、`code` 和 `span`。章节及对象索引用最终文件的 UTF-8 字节位置。其他代码块以及无此字段的历史记录仍按原围栏处理。阅读器可能保留文字而过滤颜色。

- 原文用前景色区分对照项时，同一处的粗体、斜体与空格一并保留。表注明示各行的高亮项且表格位置与标记相符时，在对应数值上用 `ColoredText(style="mark")` 保存六位底色，输出为 `mark` 的 `background-color`。整行或固定列的排版底色不产生这类标记。颜色只属于所在行内片段，旧片段的前景色及无颜色的样式保持原义。过滤行内样式的阅读器可能只显示文字和强调。

- 表题图例与单元格中的多种颜色相互对应时，保留这些文字的六位色值及原有下划线。正文同节明确以单、双下划线区分类别时，按原标记保留对应范围。标签只作用于本段内相关子项，不能把页面样式带到邻格、邻段或其他节中。

- arXiv HTML 的正文 `object[data]` SVG 和 figure 内 `svg.ltx_picture` 是图形内容，须接入现有图片/资产管线，保留 DOM/子图身份、源顺序与图注；不把 frontmatter 图标和普通行内数学 glyph 作为正文图。
- 标题开头的无题占位图只有在没有独立引用、题名余文与同版目录完整吻合且符合原图标结构时，才按题名装饰处理。没有目录输入时，须由文章外的版本水印、官方 HTML 地址和当前版本共同确认身份，再按 `head > title` 核对完整题名。该证据仅用于判定标题图标，不能补足署名或覆盖冲突的目录。
- 单个逻辑块中仅有一幅独立 SVG 和紧随其后的空图框题注时，需核对原图号与正文回指，且图片本身没有其他指回，才归入同一对象。图、题注与各引用按原位置单独记录。
- 原文扩展图以无图片的 `p.ltx_figure_panel` 承载 `Extended Data Figure N` 图注时，将该已有图注接入同一 figure 的 caption 路线，保留其中公式，不生成新图注。
- `object` URL 和普通图片相对 URL 先按原响应来源解析，再提取语义表格；表格 cell 中图片仍须输出。内联 SVG 保留原路径、文本与命名空间，可由已有 ArtifactStore/AssetBudget 落盘；远程链接不能当成本地下载证据。
- 相同 URL 在不同原文 figure 中可合法重复。DDPM 原文 `A4.F13/A4.F14` 及正文引用均存在，Figure 1/6/13/14 各原位保留一次；禁止因共享 URL 删除独立源对象。
- 标题提取排除 `h1.ltx_title_document .ltx_pubnotes`，metadata、YAML 与 H1 一致；仅删除无内容、无图形且不在正文 section/figure 内的 frontmatter 排版表，保留有效内容表。

### 来源对象与访问边界回归约束

- HTML 表格中的相同值仍属于各自单元格，不能按文本去重或移到首列；表格内图片不拆为独立 Markdown 段落。
- Springer 的 Reporting summary 保留在正文原位置，不作为摘要前置；只有官方入口的 Extended Data Table 保留题注和表页链接，不据此声称取得表格内容。Extended Data 统一属于现有 `supplementary` 语义，完整输出按原编号及内部顺序保留图、表、说明与入口，包括主文容器外的节点；受 `include_supplementary`、`asset_profile` 和既有预算控制，不增加正文充分性。关闭补充内容也排除所属图表资产；已在该章节呈现的同一资产不追加图注。已取得同篇官方表页及真实表图时，沿用既有资产链路保留图片和来源，不将图片内容转写为表格。
- Wiley 参考文献的显示编号不进入引用正文；Royal Society 优先使用 HTML 完整书目；PLOS XML 作者姓名与相邻作者之间保留边界。
- Copernicus 的空图表 xref 按明确 rid 对应的 label 恢复文字，保留已有文字。公式引用也核对陈列公式内的 MathML `mlabeledtr`，第一格为原始编号。缺编号时保留目标 ID，无法唯一对应的空公式行引用记录 `reference_target_mismatch`；章节标题经现有公式渲染器保留 MathML。PDF 身份比较仅去除该 provider 元数据题名中的 HTML 标记，不改变 PDF 转换结果或降低身份阈值。
- Oxford Academic 的 Abstract 标题和下载幻灯片控件不构成摘要内容；ACS 图像式表格计入正文资产发现和严格本地验收。ACS 表图使用所属表格标签区分身份；同为通用 `Graphic` alt 的不同表图不能在下载结果合并时互相覆盖。
- Science 直接读取 `#bibliography-collapsible-text[data-method="clamp"]` 中的书目，跳过通过 `aria-controls` 指向该列表的 `data-trigger="collapse"` 按钮。正文引用的条目尚未加载或缺少可提取文本时，仍滚动并等待异步加载。最终仍缺正文引用目标时输出 `reference_targets_missing` 及缺失列表，统一验收降级。
- Science 已加载的 `.biblioentry` 书目保留引用正文及其相邻外部 DOI 链接。IOP `citation_reference` 的会议名称和学位授予机构与其余书目字段一并保留。
- IEEE 直接 stamp 路线未取得 PDF 时，可从同篇官方文章页点击可见 PDF 链接，捕获同篇 stamp/getPDF 的文档或下载响应（含 popup）；direct PDF 的 HTTP 502 允许进入该恢复路径。已匹配的 PDF 响应若在读取字节时丢失，Chromium 可在同一浏览器上下文以原始 Referer 重取该 GET。继续执行既有大小、身份和权限验收，保留 HTML 失败及 PDF 降级来源。
- arXiv 已有 HTML 署名记录时，按原作者顺序和显式归属合并同版元数据。除原文可核实的续行外，目录名单另存为 `field_conflicts` 中的备选值。只有姓名列表时整份采用较长者，同长优先 HTML，不拼接不同拼写。
- Royal Society、T&F、ACS 等 browser-workflow HTML 题名的源换行作为空白归一为单行 H1；ACS HTML 小节标题同样不因源换行拆成普通段落。此行为只作用于 HTML 路线，不改写 PDF 转换器输出。

<a id="rule-source-inline-and-supplementary-fidelity"></a>
### HTML/XML 科学格式与补充内容保留

- Markdown 书目用同一格式输出完整和限额条目。当 `Reference.doi` 有值且条目正文尚未显示该 DOI 时，追加 DOI 解析链接。比较时识别 URL 编码、Markdown 转义和大小写差异。
- 原文补充材料标题和说明中的附件链接与下载记录对应时，在原位使用持久相对路径。多个文件共用同一索引时，按各自文件身份保留。

- MathML 的缺省 `mfenced separators` 使用默认逗号；显式空值表示不插入分隔符。保留源节点中的数字间隔、可见 `~` 关系符、函数运算符和 `mathvariant` 字形，包括向量的粗体数字及文字标签的斜体；保留原有脚标后间隔和列表续段缩进。内部 fallback 与外部转换进程共用节点语义；不猜补操作符、变量或矩阵列，不改写任意源 TeX。
- 正文、图注、表注和参考文献保留强调及上下标；Elsevier `ce:inf` 按下标处理。普通文本中的 Markdown 字面字符与已有公式、链接、代码分别渲染；相邻、嵌套或词内强调使用无歧义的 `<em>/<strong>`。不因行内标签边界插入词内空格，也不将无标记的普通数字猜成下标。
- 列表保留源编号、续段、子项及附属表格／公式；缩略语表保留行列关系，意义声明和真实小节保留独立标题。保留标题大小写、缩略语及所有格。
- 引用条目以段落或列表保持独立；保留强调、科学脚标、`etal` 作者省略标记及唯一定位链接。`monospace`、`code`、`pre` 按源代码结构输出，保留提示符、`<NA>` 等缺失值和原始字符。
- 图、表、图注按源对象归属；同一对象的尺寸副本不重复发出，图注内公式不提升为正文插图；不同源对象可合法复用相同 URL。补充入口按解析后的目标去重，下载成功使用持久相对路径，否则保留有效来源链接（包括 JATS `info:doi/` 的 HTTPS DOI 地址）。不把补充 PDF 转换成正文。
- 同类 availability 最终合为一个对应章节，保留不同原文内容；不以语义相近为由删改作者陈述。补充入口及已呈现资产按结构和资产身份去重，不按作者措辞去重。
- 上述规则仅适用于 HTML/XML；PDF 仍严格遵守 [PDF 转换边界](#rule-pdf-conversion-boundary)。原文的错误、矛盾、重复措辞和异常数学表达式保留原样。

### v10 章节、对象和验收

来源容器决定章节归属。仅在同一容器、同一语义区域的连续真实标题流内使用来源等级。显示等级不改变父级，退出嵌套时显式恢复父节。署名和资助只按来源明示关系连接。文件位置依据渲染游标和最终链接计算。

每个来源对象保留独立身份。分图、表内图和图表中的公式使用直接父对象及角色。结构化表无需二进制文件。查看页候选必须能核对页面、对象与媒体，社交元图或页眉本身不能证明归属。限宽表示为预览，未知清晰度不能满足严格原图要求。跨区域重复媒体只做审计，不删除文件。对照样本见[来源核对记录](v10-evidence.md)，读写契约见[迁移说明](migration-v10.md)。
