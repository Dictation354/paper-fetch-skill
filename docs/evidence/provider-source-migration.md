# 全文 provider 来源结构迁移

注册表共 21 项。Springer 提供已有的来源章节契约和共享回归样本，Crossref 负责元数据。下表记录其余 19 家的实施与验收。负责人采用专属子代理名称。来源列区分当前调查范围与已经验收的模板。

| Provider | 负责人 | 主要来源或模板 | 状态 | 验证与剩余问题 |
| --- | --- | --- | --- | --- |
| elsevier | elsevier | Elsevier XML、ScienceDirect HTML | 已验收 | 15 组 XML/HTML 来源。保留未编号图、重复附录标题、图形摘要、附件、书目链接和预览后置材料，更新 24 份基线 |
| wiley | wiley | 嵌套 article、平铺正文、articleBody、摘要预览 | 已验收 | 13 篇原文和 13 项整篇摘要回归，含葡英双语及 PDF 失败回收。仅覆盖已存档模板。 |
| science | science | Science 研究文章、无章节新闻与评论 | 已验收 | 14 份存档，含正式勘误、原位图注及其兄弟科研声明。清除通讯订阅、eLetters、viewer 控件及许可组件 |
| pnas | pnas | core 研究正文、无标题评论、旧版评论与摘要预览 | 已验收 | 13 份存档。保留作者注记和原始标点，清除注册广告、书目检索与下载控件。旧评论 r22 在原件中只有编号，多语摘要用变体验证。 |
| ieee | ieee | REST #article、浏览器 DOM、参考文献 API、RITA 附件 | 已验收 | 8 篇 HTML 的 9522 个原文片段、96 个图表、50 个公式查看器和 233 条书目；付费页仅核对公开内容及回退，另有 2 份 PDF 路径。 |
| arxiv | arxiv | 13 篇官方 HTML / ar5iv LaTeXML、Atom、2 份 PDF 路径 | 已验收 | 354 项及 10227 子断言，另核对 4 份期刊、分类或日期。2605.06598v1 的 S4.F4.fig1 与 S4.F4.fig2 在图前保留来源普通段落中的 `0pt][c]0.47`。 |
| copernicus | copernicus | 8 份完整 JATS、4 份旧摘要 XML | 已验收 | 163 项测试及 4415 子断言。复原通讯作者及 4 篇代码与数据声明；错置在 back 的正文用构造场景核对原定位。 |
| ams | ams | 11 篇全文标签页 / #articleBody、2 份 PDF 回退 | 已验收 | 2119 个六词以上正文片段、各篇完整书目及通讯作者链接，97 项及 1297 子断言通过。多语摘要与同 URL 的独立源对象另有变体验证。 |
| mdpi | mdpi | 9 篇新 HTML、8 份历史 HTML、MathJax 浏览器 DOM | 已验收 | 新版 2832 个文本片段、471 条书目、102 图、39 表；清除与正文明确配对的 137 个 gallery 副本和 141 个扩展按钮。199 项及 2072 子断言通过。 |
| royalsocietypublishing | royalsocietypublishing | 7 篇 Silverchair HTML、1 份 1984 年 PDF | 已验收 | 来源核对 3215 个正文片段、666 条书目和 647 个 viewer 或书目控件。113 项及 1592 子断言通过。 |
| annualreviews | annualreviews | 5 篇期刊全文、摘要标签页、附件标签页、PDF 回退 | 已验收 | 3013 个原文片段、671 条书目、128 幅公式图。133 项及 1750 子断言通过，另核对仅书目标签页的保留路径。 |
| plos | plos | PLOS ONE、Biology、Computational Biology，8 篇 JATS | 已验收 | 180 项测试及 1700 子断言。原文核对 24 件附件、2 份独立摘要、5 对缩写释义及 front 内注记顺序，双语摘要用变体验证。 |
| oxfordacademic | oxfordacademic | 7 篇 Silverchair HTML、2 份历史浏览器 DOM、1 份 PDF | 已验收 | 265 条书目，6 篇恢复正文附件链接，3 篇共去除 111 个隐藏表头句点。184 项及 952 子断言通过，最终控件范围另验 38 项。 |
| acs | acs | 4 篇 Silverchair 全文及历史浏览器回放、1990 年 PDF 提示页 | 已验收 | 1035 个原文片段、151 条书目、25 幅主图和 10 张表，670 个 viewer/书目组件。70 项及 557 子断言通过。此前的旧 NLM 验证使用构造变体。现存 ACS 正文原件均命中 Silverchair 的 `.article-body`，已移除旧 NLM 提取分支。 |
| iop | iop | 4 篇 IOPscience 正文、2 份历史浏览器 DOM、附件索引、1990 年预览与 PDF | 已验收 | 57 个标题、23 幅图、9 个表对象及 163 条书目。86 项及 536 子断言通过。高清链接、拒访及资产集合另验 28 项。 |
| aip | aip | 3 篇 Silverchair 全文、2 份较早的全文 DOM、1990 年预览与 PDF | 已验收 | 145 个正文块、1025 个来源片段、200 条书目。核对作者注记、主题词、两份 Figshare 文件和源标题层级。83 项及 661 子断言通过。 |
| frontiers | frontiers | 2 份 NLM 2.3 XML、landing、附件 API、PDF | 已验收 | 62 项及 580 子断言。保留 8 条注记、7 件附件、130 条书目与正式出版说明。4 个连续的无类型声明只在存档布局下分类。 |
| tandf | tandf | Taylor & Francis 全文、五语摘要、动态表格、附件区与 PDF 回退 | 已验收 | 6 篇主存档含 87 条编号注记、4 个译题和 9 段图像长描述，另验 5 份历史 HTML 与 1 份 PDF。92 项及 1097 个子断言通过。部分备用内容根缺少独立整篇存档，超大 CSV 只有既有边界测试。 |
| rsc | rsc | 4 篇 Silverchair 全文、4 份历史全文 HTML、分组书目、旧文章链接和预览 | 已验收 | 四篇原文核对 1887 个文本片段、239 条书目、29 幅图和 6 个附件。74 项及 600 子断言通过，另验 3 项。旧版 URL 已核对身份路由，独立的旧版全文 DOM 缺少存档。 |

## 已验证的共享契约

- HTML 在已确认的内容区内按 DOM 顺序生成 `Section`，嵌套区退出时恢复父节。组件之外的同词标题或段落继续保留。模型组装直接读取章节和摘要的原始位置、语言、角色及定位。15 家的 122 份 HTML 输入回放中，2831 个篇内章节定位均在相应原件查回。另从正文及对应弹窗对照完整图注文案，ACS 25 对、AIP 13 对、Royal Society 20 对和 RSC 29 对文字一致。[HTML 渲染](../../src/paper_fetch/providers/_html_section_markdown.py)
- 已注册的 Atypon 提取器使用各自的文章栏和资产范围。原先按标题或任意属性子串猜测附件区的公共选择器，以及只供旧 Markdown 清洗使用的 provider 回调，已从生产分派中移除。
- JATS 原文中的前置声明和多份摘要、正文、后置材料依次进入模型。正文充分性只使用主文段落，附件、图注、脚注和书目有各自的输出路径。三家使用同一实际入口，旧的扁平 JATS Markdown 路径已删除。[JATS 提取](../../src/paper_fetch/providers/_article_markdown_jats.py)
- 有来源定位的父节前后续段可以共用同一定位。Wiley 的双语同文摘要、续段与同词正文已通过磁盘缓存写入、读回和最终 Markdown 核对。提取修订号更至 27，使新请求重新生成旧版缓存的成品。[缓存往返测试](../../tests/unit/test_fetch_cache_variant_selection.py)

- 书目分组的引言存入该组首条的可选 `Reference.group_intro`。引言与题名、年份、DOI 分开，引用输出选择或预算选中这一条时才在其前面单独呈现。旧数据缺少字段时读为空，未使用分组的条目序列化时省略该字段。磁盘缓存往返覆盖全部、前一条及不输出参考文献三种选择。[缓存测试](../../tests/unit/test_fetch_cache_variant_selection.py)
- 结构化图注和独立面板按源位置保留，包括相同 URL、相同图注，以及研究中提到的“full size image”。正文图件通过同一来源对象关联更新的签名，在模型中保留提取时的链接和实际下载地址。行内公式优先用完整 URL 匹配，同一下载入口的不同查询参数可以对应不同文件。附件的来源 ID 参与下载回填，同一下载页上的独立附件均可渲染。[图注边界](../../tests/unit/test_html_shared_helpers.py) · [附件回填](../../tests/unit/test_plos_asset_identity_assembly.py) · [历史签名与实物回放](../../tests/golden/test_historical_signed_assets.py)

## 已核对的结构边界

| Provider | 来源判断与淘汰的旧行为 | 原文及交付验证 |
| --- | --- | --- |
| Elsevier | ScienceDirect 在文章栏按 DOM 顺序处理正文、未编号图、作者研究要点和后置声明，书目只拆出条目。图像下载、推荐和书目检索控件按所属组件移除。XML 的研究要点和重复标题各自保留。 | 15 对同篇双来源中，13 份 HTML 的作者要点原先整个丢失。逐条核对恢复后的列表和顺序、正式摘要字段，去掉恢复区块后 13 份直接提取基线与上轮结果相同。另核对两篇的声明角色。15 份 XML 中，10 份的 86 条书目恢复 58 个 `et al.`、2 个省略号、两处再次出现的同名作者及 25 个来源链接。链接分别位于 16 处结构化书目与 9 处 `other-ref`。[XML 书目回放](../../tests/golden/test_elsevier_markdown.py) · [双路线回放](../../tests/golden/test_elsevier_html.py) |
| Wiley | 文章栏中嵌套或平铺的正文、前后材料分别生成章节。解除正文标题黑名单与按文本去重，只清除已识别的被引面板、读者操作和图表 viewer。含缩写表的来源仍保留后续全部设备行。 | 13 份发布存档，按源序核对书目字段、图表和多个摘要。桌面与移动卡配对后，12 篇中的 53 个 ORCID 链接随对应作者交付。历史预览在 PDF 失败后仍返回公开资料。[Wiley 回放](../../tests/golden/test_wiley_provider.py) |
| Science | 研究正文和无章节新闻分别从文章栏进入。旧的标题截断与许可段整块删除改为移除通讯订阅表单、eLetters、图像控制键及许可声明中的固定操作区，保留相邻科研声明。 | 14 份新闻、评论和研究文章，核对正式勘误、原位图注及嵌套说明。11 篇中贡献者面板的 99 个 ORCID 链接随各自署名交付。13 份带书目的原档共 724 条。`science.adp0212` 的同篇变体核对 61 个编号内的连续引文、空首段、混合条目布局、首条 DOI 与年份及独立旁注。渲染展示的 Main Text、Correction、Graphical summary 和可用性标题可查回各自的原始容器、图或标签。[Science 来源测试](../../tests/golden/test_science_source_sections.py) · [书目变体回放](../../tests/golden/test_publisher_source_fidelity.py) |
| PNAS | 研究文章和旧评论均按正文、作者标签页、信息标签页、参考条目的原有关系组装。移除注册广告、书目查询按钮和拒访页摘要槽中的 PDF 首页预览，保留同名声明、附件文件名和书目旁注。 | 13 篇发表存档含 11 组关键词。原件贡献者面板中的 49 个 ORCID 链接均在模型读回后按署名交付。旧评论有一条源书目只有编号，保留来源的空缺。[PNAS 来源测试](../../tests/golden/test_pnas_source_sections.py) |
| IEEE | REST 和浏览器均读取已装载的文章，依据章节、对象 ID 和 viewer 控件的关系取图文；不再以购买词面否决段落或按重复 URL 合并来源对象。 | 8 篇 HTML 核验原句、公式与图表，同时核对 7 份书目 API 和公开落地页。多语摘要及共用附件地址另有构造变体。[IEEE 存档回放](../../tests/golden/test_ieee_provider_pdf_golden.py) |
| Copernicus | JATS 按 front、body、back 的节点关系留存通讯作者、原位声明和书目旁注。主文证据排除附件、脚注、声明和每条书目。 | 8 份完整 XML 和 4 份只有摘要的旧 XML，核对原节点和 PDF 回退。60 个存档图件核对标签、图注和主图顺序，同篇变体核对第二语种、独立面板、公式、第二张网格及署名。错置正文另外用最小变体验证。[Copernicus 回放](../../tests/golden/test_copernicus_provider.py) |
| PLOS | 根据 JATS 的 author-notes、glossary、abstract、supplementary-material 和 ref 恢复内容身份。附件身份来自独立源节点；图形摘要的浏览缩略图依来源链接关系识别。 | 8 篇原文核对前置作者信息、缩写及附件顺序；部分下载回放核对相同路径、不同对象参数的公式链接。36 个存档图件核对图注顺序；三篇原件的图注、表题、单元格和表注共 36 处引文按来源链接到同篇书目，同篇变体核对多面板和多语种说明。[PLOS 回放](../../tests/golden/test_plos_provider.py) |
| Frontiers | NLM 2.3 的 front/author-notes、back/ack、supplementary-material 和 API 文件记录分别保留。源对象共享访问入口时仍分别列出，消除重复附件占位。 | 双模板核对作者、电邮、声明、出版说明及附件文件名；4 个无类型的连续声明按所在文章后段的布局识别。9 个存档图件核对标签、图注和主图顺序，同篇变体核对多面板、独立说明及表格。[Frontiers 回放](../../tests/golden/test_frontiers_second_template.py) |
| AMS | 从完整文章标签页保留正文、Significance Statement、通讯作者及书目旁注。图库副本和下载菜单在拥有它们的对象内排除；EPS/TIFF 归属各自源 figure，删除按图号、URL 或图注跨图配对的路径。 | 11 份 HTML 配合真实图表、脚注组来源定位、DOI 与模型往返核对，两份 PDF 保持原回退契约。[AMS 回放](../../tests/golden/test_ams_provider.py) |
| arXiv | 按 LaTeXML 正文、书目项、注释和图表节点输出。删除旧 Markdown 关键词清洗、对象占位回填以及从正文引文猜文章身份的规则；清除分页、导航和书目回引，保留日期、期刊与 CCS 学科字段。 | 13 篇 HTML 独立核对来源定位、书目数量、图表和模型往返。2605.06667v1 作者名旁的 9 个 ORCID 均在对应作者说明中交付，保留同一作者的单位及邮箱。两个面板的疑似排版字符在源内没有独立边界。[arXiv 回放](../../tests/golden/test_arxiv_provider.py) |
| MDPI | 从 #article-contents 或经典 .html-article-content 读取原文。新版按共同 viewer fragment 和 media_ 所指对象删除图集副本；经典仅有图集的页面仍按论文引用取图。机构折叠页的完整字段须与同篇已显示记录对齐。旧的整篇关键词和引用文本后处理已移除。 | 对两种模板核验图注链接、表注强调及列表内表格。W15040758 的 4 个可见条目与同 DOI 的 Nuxt 数据前缀吻合，恢复全部 9 个机构和 1 条通讯注记。多语与共用图片地址另有变体。foods10081757 和 su12072826 的当前与历史存档分别构造正文网格和预览控件变体，核对表前后段落、独立表注、第二个网格及不同链接目标。旧版仅有图集时，整张表随正文引用移动。[MDPI 回放](../../tests/golden/test_mdpi_provider.py) |
| Royal Society Publishing | 文章栏、标题与后续兄弟节点确定正文和后置段落归属。拆出书目节点，保留同栏的论文说明、普通文献链接、公式和前置作者脚注。图表 viewer 与书目检索工具按所属组件去除。 | 7 篇 HTML 核对 227 个标题、35 个关键词、20 图、4 表及 13 条前置注记，另有历史 PDF 回退。书目中的双线体符号根据原始 MathML 核对。rsif.2019.0334 的同篇变体核对表题容器的独立前后段和显示公式编号旁的说明。[Royal Society 回放](../../tests/golden/test_royalsocietypublishing_provider.py) |
| Annual Reviews | 从已装载的全文和摘要、附件标签页选取内容。按源图分别保留图注、公式 GIF 和复用图件；移除跳节、PPT、表格展开与书目搜索组件。章节同名、通讯地址、书目旁注及附件说明按来源输出。 | 五篇逐段核对并做模型往返，另核对 25 个带目标的作者关键词、条目内 10 个普通超链接及 3 个由 DOI 链接提供的引用标识。神经科学综述的 5 个文件虽共享同一个 itemId，仍有独立文件身份和说明。[Annual Reviews 回放](../../tests/golden/test_annualreviews_object_ownership.py) |
| Oxford Academic | Silverchair 的 flat h2/h3、文章栏、书目项及 viewer 的所属对象确定归属。移除旧按行清洗和按标题还原层级。仅从相关组件移除检索和幻灯片操作、表格副本与隐藏标点。普通 Funding 归其正文位置，位于致谢内的子标题随父节。 | 7 篇 HTML 的每个章节定位均能在原 DOM 查回。覆盖无标题书评、结构化摘要、未下载附件链接、图表及部分内容的 PDF 失败回收，另有 2 份真实浏览器 DOM。btaa161 变体将原表题移入正文网格的 caption，模型读回后在数据行前交付一次。[Oxford Academic 回放](../../tests/golden/test_oxfordacademic_provider.py) |
| ACS | 文章栏及顶部 `.wi-footnotes` 保留结构化摘要和图形摘要、12 条作者注记、20 个 Subjects 条目与补充说明。退出旧的 Markdown 删词和截断，按对象身份匹配 25 个图件弹窗，61 个公式仅去除同一公式的重复编号。 | 4 份全文核对 71 个标题、151 条书目及图表。历史签名回放中 8 幅已下载图全部原位替换，第 9 幅未下载图形摘要仍用来源地址。1990 年预览独立判定为主文不足。acsomega.2c02828 的同篇变体核对移入正文网格的原表题，以及题文前后的独立说明。[ACS 来源回放](../../tests/golden/test_acs_provider.py) |
| AIP | 根据 Silverchair 标题与正文包装的关联、顶部作者注记和独立附件记录保留内容。替代关键词清洗及标题截断，移除同一图的 viewer、书目操作与编辑徽标。单独标记有附件关系的补充区，正文中同名标题仍可保留其原角色。 | 核对 3 篇全文及 2 份历史 DOM。3 篇主文章节各为 14、9、22，附件不计入。两份只在 Figshare viewer 提供的文件保留各自文件名、落地页和直链。历史页面的 4 个图件分别从正文缩略图和同对象的原图下载控件核对。5.0188905 的同篇变体作为对照，原表题移入正文网格后仍按原文交付。[AIP 来源与往返测试](../../tests/golden/test_aip_provider.py) |
| IOP | 从 IOPscience 的正文、标题后续段、作者定义列表及书目元数据各自取值。移除图内下载选项、表格 viewer、作者面板工具和二维码。完整链接、跨多个网格的同一张表和表脚注依源对象保留。 | 4 篇正文核对 1674 个文本片段、57 个标题、25 个作者记录、23 幅图、9 个表对象和 163 条有效书目。无内容的 citation_reference 保持序号空缺。另验附件索引与只有摘要的 PDF 路径。[IOP 回放](../../tests/golden/test_iop_provider.py) |
| RSC | Silverchair 文章栏内保留正式摘要、图形摘要、研究声明及分组书目。移除与原图 ID 配对的 viewer、与原表配对的重复网格和书目检索组件。按原始 ref-list 与 ref-body 归属区分组前引言和条目内部的注记。 | 4 篇全文中有 29 对图与 viewer、227 个书目检索组件。C4SC02365J 含 3 个来源表、58 幅表内结构图、3 段引言和 4 条书目内部注记。分别核对独立引言及引文链接。C4SC02365J 的同篇变体作为对照，原表题移入正文网格后仍按原文交付。[RSC 回放](../../tests/golden/test_rsc_provider.py) |
| Taylor & Francis | 按文章栏、翻译标题与摘要语言、正文图表 ID、注记区、书目项及附件盒划定范围。保留原位长图注、说明及表注。正文中的图表按钮恢复为指向同篇实际对象的链接，检索和下载控件按所属组件清除。取消旧的相邻句去重。 | 6 份 HTML 核对模型往返、最终 Markdown、公式、CSV 与页面内表格数据。19455224 的英语摘要及西、阿、葡、中四个译题与对应摘要分别核对。该文的一处原句按来源出现两次。6 篇覆盖 14 个表及 322 条书目；36 个图逐一核对本图 ID、27 个远程原图地址和 9 个本地文件，另验 11 个公式预览中的重复呈现。[T&F 回放](../../tests/golden/test_tandf_provider.py) |

## 证据范围

真实 HTML、XML、API 捕获用于核对已发表内容和网站组件。构造变体用于验证同词正文、嵌套续段、对象复用和混合容器等具体触发条件。表内按家列出的数量各有口径，书目、图件、文本片段和子断言分别计数。历史摘要及 PDF 提示页只用于核对当时公开的信息、访问判断与回退。此次验收采用本地存档和离线重放，覆盖范围以表内列出的模板为准。

## 集成验证

| 验证 | 提取修订 33 的本地回放结果 |
| --- | --- |
| Unit | 3371 项通过，416 个子断言通过 |
| Integration | 440 项通过，7 项按配置跳过，2495 个子断言通过 |
| Golden | 4477 项通过，12 项按配置跳过，52952 个子断言通过 |
| 静态检查 | Ruff 检查及 1150 个文件的格式检查、361 个源文件的 mypy 检查和 `git diff --check` 均通过 |
