# Browser runtime ownership

`paper_fetch.providers.browser_runtime` 按出版社和平台选择引擎，并管理线程、context、状态目录与资源释放。Linux 和 Windows x86_64 的 AMS 使用 Byparr；其余浏览器路线使用受管 Solverr Chrome。目录和安装方式见[浏览器后端](browser-backends.md)及[部署指南](deployment.md#浏览器安装与准备)。

## 依赖方向

```text
provider/browser workflow
        ↓
browser_runtime facade (api / html_fetcher / readiness / telemetry) + BrowserRuntimeConfig
        ↓
RuntimeContext.new_browser_context_for_runtime_config → BrowserSessions（请求独立、线程归属）
        ↓
PublisherProfileManager → SolverrManager → 原生 /v1 服务 → SessionStore → Chrome / Stealth
                        → ByparrManager → InvisiblePlaywright (AMS)
```

浏览器 HTML 导航与原子 DOM 快照、就绪探测和页面遥测分别归位在 `providers.browser_runtime.{html_fetcher,readiness,telemetry}`。`RuntimeContext` 仅保留委托给 `BrowserSessions` 的会话方法。provider 只读取显式 `BrowserRuntimeConfig`，不探测 backend、不持有全局 browser，也不直接导入引擎私有实现。缺少 `browser` extra 时，静态状态返回结构化缺失依赖；core import 和非 browser provider 仍可正常工作。

Solverr 私有服务启动时按上游入口使用 certifi 证书包，初始化平台信息并执行原生浏览器自检。自检使用临时 Chrome profile，由 Solverr 加载 IP 查询配置、初始化 User-Agent 和时区，再以出版社持久 profile 创建业务会话。自检耗时计入启动预算。

会话种子读取页面实际的 User-Agent。`PAPER_FETCH_BROWSER_USER_AGENT` 仅用于出版社直连和部分资产请求。会话种子按名称、域、路径和 URL 合并 Cookie，同键保留最新值。定向补图沿用出版社专用恢复路径，通用下载直接使用 HTTP，失败时保留 HTTP 诊断。

## 生命周期与线程边界

`RuntimeContext.fetch_browser_preparation()` 只建立请求或批次的准备范围。启动浏览器时才检查组件，同一范围内的并发请求共享进行中的准备和仍有效的结果。失败后可重试，取消会传递给等待者。离线安装仍通过 `browser_runtime.api.prepare_runtime()` 显式准备。

浏览器预检将选定的 profile 通过 `runtime_config` 传入 `bootstrap_browser_workflow()`。`BrowserWorkflowDeps` 只承载运行时与实际 I/O。HTML 引导、Markdown 提取、PDF 回退和资产拆分直接调用实现。资产计划显式接收 client、运行时上下文、资产范围和可选的已提取资产。每轮恢复最多刷新一次会话，只有刷新成功且种子发生变化时才重试符合条件的失败项。重试使用独立计划和会话快照，同键 Cookie 采用刷新值，其余保留。结果按原计划的来源顺序合并。

`BrowserAssetPolicy.figure_page_discovery` 和 `preview_fallback` 分别控制图页发现和预览回退。Annual Reviews 与 Royal Society 使用 `preload_figure_selector`。已有原图直链时优先使用直链，缺少原图时在浏览器所属线程解析图页，再将下载交给 HTTP 工作线程。下载计划保留显式候选构造器供站点和存档回放使用。

下载执行层按当轮计划创建获取器。Wiley 图片获取器只接收本轮正文资产。IEEE 的预览、重试、耗时、诊断和结果合并使用同一资产身份键，同标题图片分开处理。403 可触发会话刷新，429 跳过刷新。AMS 直连模式只使用 HTTP。

共享图片获取器为每张图片创建一份时间预算，预热、两次尝试、页面读取与请求共用剩余时间。IEEE 保留独立的恢复预算。

一个 `RuntimeContext` 在 owning thread 内复用同一出版社 context；正文 HTML、PDF、
figure page discovery、图片、附件、auth 与 preflight 均通过同一 runtime 入口获取会话。
文章页通过身份校验后可交给同一请求、同一浏览器线程的附件点击流程。交接前移除
正文阶段的监听器和资源拦截。图页有独立会话。附件按实际来源 URL 选页，连续点击同一
目录的文件时保留目录页。文章页关闭、发生文档导航或与来源不符时，沿原路径导航并校验
控件和响应。请求结束或取消时，由所属线程释放页面和 manager。

PNAS、Annual Reviews、Science、AIP、AMS 和 ACS 可在附件串行点击期间并行直连
正文图片。附件占用一个已有资产并发名额，图片的浏览器恢复仍在所属线程执行。
有效并发为 1 时顺序执行。

`BrowserSessions` 管理每个请求的 manager、profile 冲突、出版社切换、诊断与关闭。正文、辅助导航和随文资产共用本篇的原生 context，请求完成后由所属线程关闭页面和 context，再释放 profile 锁。下一篇重新打开对应的持久 profile。暂停阻止继续派发，取消封锁提交。`RuntimeContext` 管理 transport 和请求内缓存。

浏览器工作流和 Oxford Academic 直接组装文章时都使用 `ensure_html_markdown()`。同一载荷的同一个 `ProviderContent` 转换失败或返回空文本时只尝试一次。替换内容后重新判断。尝试状态只在当前载荷内生效，不写入归档。确认付费墙后立即传播访问失败。

`readiness_probe()` 接收请求 DOI 和成功响应的 URL。附件索引不传正文身份。Wiley 仍须连续两次得到相同的摘要指纹。首轮下载的预览和回退预览共用 `annotate_preview`，IEEE 只在存在原图失败记录时追加恢复证据。Wiley 和 Oxford Academic 明确记录的图片回退即使达到尺寸阈值也会保留降级警告。

bundle 的 `BrowserAssetPolicy` 显式声明附件点击和 figure page 能力、调度与 preview hooks；`BrowserPagePolicy` 承担页面复核。共享执行代码按能力调用 provider adapter，保持既有候选顺序、并发和重试。单个 HTML 候选执行与文档诊断收集分别封装，页面准备回调统一接收取消入口。

所有 provider 由原生 profile owner 管理持久上下文、出版社归属与目录锁；认证、预检、正文及资产共享相同目录。
规范化目录使用进程间排他锁，同目录请求排队，不同出版社可并行；等待遵守取消和
请求期限。切换出版社前关闭上一会话并释放锁，不交叉持锁等待。外部占用、归属冲突、
元数据损坏和等待超时明确报错，不删除引擎原生锁或回退临时会话。

受管子进程启动经过版本与 SHA-256 校验的 Solverr 1.11.0 原生服务，仅监听本机 loopback，并使用每会话私有凭据。所有导航通过原生 `/v1`，由上游负责 SessionStore、浏览器启动、验证和引擎回退。用户无需另外部署服务。POSIX 私有管道和 Windows Job Object 沿用原有生命周期监管；控制进程退出后只清理本次启动的进程树，5 秒宽限后强制结束。

正文准备、HTML 快照、IEEE 页面观测、图像、文件和 PDF 采集在服务内执行。Chrome 通过异步 CDP 访问原生页面，Stealth 使用已有页面和事件循环；现有 provider 策略通过服务内异步桥接复用。主进程只接收有限业务结果和私有临时文件，不持有远程浏览器对象。原生求解和业务操作串行执行，回退后绑定最终引擎的页面。

原生默认求解时限和上限保持不变；只有显式设置浏览器超时时才传入 `maxTimeout`，项目总预算和取消仍然约束服务生命周期。诊断记录 `solverr_version`、实际 `engine`、`available_engines`、`native_status`、`engine_attempts` 和 `actual_timeout_ms`。HTTP 状态来自真实响应，缺少证据时为未知；原生 `solution.status=200` 和 `status=ok` 不代替全文验收。下载使用真实响应与下载事件保存原始字节，不经过原生 API 的 32 MiB Base64 返回限制。

适配层只处理路径、profile、页面业务访问、被动观测和证书校验：删除上游两个忽略证书错误的 Chrome 参数，其余身份、语言、时区和验证行为由原生实现决定。默认 headless，认证 headed；macOS 不启动 Linux Xvfb，Linux 已有显示服务时复用它。

macOS 检查 Chromium 原生占用锁时保留 `SingletonSocket` 指向的短路径，避免展开文件系统别名后超出 Unix socket 路径长度限制。
仅在 Playwright 发起的导航中，未收到主文档响应事件时可使用同一页面的导航返回值。已跟踪的 POSIX 子进程组拒绝信号时，清理继续处理其余已跟踪的组，并等待 launcher 退出。
Byparr 由调用线程直接持有 Invisible 的原生持久上下文。Firefox 原生占用锁与项目的目录租约共同保护 AMS profile，浏览器关闭后才释放目录租约。
启动进度与错误写 stderr；CLI stdout 默认只承载逐篇 JSON 回执。

## HTML 策略与内容就绪

browser profile 的正文策略是内部配置，不改变 CLI schema。Solverr 不安装通用、IEEE 或 PNAS 资源过滤器，也不自行刷新挑战页或重复 GET。内容就绪、来源识别和论文业务点击保留；点击和 POST 不因挑战自动重放。AMS Byparr 保持现有策略。

Solverr 的常规正文路线默认可用 240 秒，首次取得 profile 锁时开始计时。显式设置较短的
`PAPER_FETCH_BROWSER_TIMEOUT_MS` 时按该值计时。正文 DOM、RSC 正文选择器和 IEEE 正文
REST/DOM 共享 60 秒就绪上限，实际等待取此上限与请求剩余时间中的较短值。就绪后立即
继续验收。导航、认证、元数据和独立附件索引各按其时限执行。Wiley 点击附件前检查正文
是否就绪时，也最多使用点击尝试剩余时间中的 60 秒。

Wiley 正文轮询在 HTTP 200 页面上连续两次确认同 DOI 摘要视图与访问状态后，可提前
结束并记录 `abstract_only`。该结果继续进入正常的提取、访问验收和 PDF 回退路径。

PNAS、Science、Wiley 在正文连续两次指纹一致（观察间隔 750ms）后，通过服务拥有的事件循环
内的一次异步 `page.evaluate` 捕获含 doctype 的 HTML、标题和最终 URL。权限检查使用
provider preparation 前的快照，之后重新捕获以保留展开的引用。捕获异常、导航切换或
结果无效时沿用原生捕获路径；请求 deadline 与协作取消保持生效，取消直接传播。

### 补充材料索引

独立 `target=supplementary` 任务的浏览器索引模式允许从摘要页及正文付费页发现公开材料。附件自身仍遵守访问限制。两种任务都在同一受管会话的新标签页先打开附件 URL，保留原文章或目录页供点击回退。打开附件 URL 时开始直达的 300 秒计时。验证页、自动跳转页和无法判定为最终错误的 HTML 会留在同一标签页，等待目标附件或已确认重定向链的响应或下载事件。相同 URL 的新响应使用自己的状态码和响应头。明确的缺失、撤回、登录要求或访问拒绝可以提前结束直达。直达超时或文件验收失败时也会清理暂存，再点击一次原控件。点击另有 300 秒，每次尝试的等待、重定向、传输与暂存共用同一截止时间。文章发现用时和 `PAPER_FETCH_BROWSER_TIMEOUT_MS` 不扣减这两个额度。只有控件的附件直接进入点击步骤。取消会中止下载并清理暂存。回执按尝试顺序记录路线及结果。材料范围见 [CLI 说明](cli.md#独立补充材料任务)。

### PNAS 获取边界

PNAS 正文使用浏览器 DOM；就绪采样覆盖 `p` 和 `[role="paragraph"]`，从选中正文
容器的 `textContent` 生成指纹，避免布局变化重置稳定性判断。仍要求两次相同指纹、
750ms 观察间隔。每个候选独立计算 60 秒就绪上限，并受请求剩余时间约束。
每次 PNAS DOM 探测由所属线程使用剩余预算发起限时调用。
正文图片先并发直连。该轮直连结束后，浏览器按原图顺序逐张恢复符合条件的失败项，
优先通过同会话 `context_get` 携带 cookie 和文章 Referer 收取原始字节，成功即返回，
失败才进入原有页面请求与图片恢复路径，同一轮不重复 context request。原图候选、
并发上限和验收保持不变。侧栏统计请求拦截不构成性能保证。项目尚未接入 PMC
获取路径，不将第三方归档图视为 PNAS 原图验收的等价替代。

### 主文档诊断

主文档诊断会同时记录响应头声明的 `content_length_bytes`、`page.content()` 实际序列化的
`captured_html_bytes`、是否声明 transfer encoding、Playwright 是否观察到
`requestfinished`，以及页面采样时的 Navigation Timing（`document_ready_state`、
`response_end_ms`、transfer/encoded/decoded body size 等）。这可以区分“服务端已完整结束但
只给了小空壳”与“采样时主响应仍未结束”；实现不会等待可能无限阻塞的
`response.finished()`。Content-Length、网络传输字节和 DOM 序列化字节含义不同，只能结合
lifecycle/readiness 判断。诊断不保存响应头集合、cookie、query 或原始 HTML；transfer
encoding 也只输出布尔事实。

正文 diagnostics 会记录实际阻断类型/数量、导航次数、readiness 预算与结果，以及
Wiley 的脱敏 `http_access_status_review`（状态、正文是否稳定、DOI 是否匹配、阻断
signal、最终全文验收与原因）；该复核不保存
Cookie、Authorization、storage-state 或原始失败 HTML。

## 网络与登录态边界

- 浏览器的主文导航、重定向、子资源和 service worker 使用引擎原生
  网络行为；项目不安装 context-wide URL/DNS 安全 interceptor，也不把带 cookie、
  storage state 的 context 额外限制为单一 origin。
- Provider 的 image/font/media 屏蔽是 page scope 的性能优化，只按 catalog/runtime
  配置处理资源类型，不承担 URL allowlist 或 SSRF 安全保证；其它跨源页面资源继续
  交给浏览器原生加载。
- Direct HTTP/API、二进制流式下载与 cookie-seeded direct fallback 继续使用
  `SafeRemoteUrlPolicy`：每个 redirect hop 重新验证 HTTP(S)、公网 DNS、标准端口、
  userinfo 与 HTTPS downgrade，并在跨 origin 时剥离标准敏感 header。Catalog host 与
  sensitive-header 数据不作为授权 allowlist；调用方显式给出的
  `allowed_hosts` / 额外敏感 header 仍逐跳生效。
- Browser cookie 转 direct opener 时使用标准 `CookieJar`，保留 host-only/domain、
  RFC path boundary、secure 与 expiry，避免把 publisher cookie 扩到子域或相邻路径。
- `persistent_profile` diagnostics 区分原生目录加载和同 context 复用；不导入或导出 JSON 状态。
- CLI 私有缓存使用实际目录与从打开的 context 获取的最新摘要；无法取得可信摘要时
  禁用私有缓存读写。元数据只保存摘要，不保存 Cookie 或 localStorage 明文。

## 二进制资产与资源预算

- Springer/Nature 先下载并验收已知原图，失败或无原图候选时才解析图页，最后考虑
  预览降级。两个阶段在同一次资产解析中复用预算、失败来源和落盘；表格页面补齐保留。
- IEEE 浏览器恢复复用已就绪的文章页，按原图 URL 匹配文章入口并提前监听响应。
  图片点击站内查看器；普通表格链接用浏览器原生新标签动作打开，取得原始图像字节后
  关闭临时标签。逐资产串行操作，保留文章页和原有预览降级、失败报告及质量验收。
- 共享图片、附件和 PDF 下载默认先按 URL 走 hostname pool 的 direct stream；Wiley 正文资产的浏览器恢复
  使用 provider 专用的同会话串行导航，详见 [provider 说明](providers.md#wiley-正文资产)。direct
  401/403 最多进入一次真正的 browser-byte recovery；同一 URL/同一会话状态只执行一次 direct 尝试。恢复可使用 browser `response.body()`、page-context
  `arrayBuffer()`、已加载图像 canvas、`bodyB64`、download/file bytes 或 PDF viewer
  response body。
- 同篇正文图和附件共用一个 `AssetBudget`。文件数、单文件字节和累计字节默认不限，并发最多 4，路线可进一步收紧。arXiv 源码包另有 512 MiB 解压预算。
- 原始图片下载保留尺寸与原始字节。文章页和加载完成的图片在创建 Canvas 前检查 64,000,000 像素上限，超限时仍可尝试原始字节路径。单文件超限或单图转换超限只回滚当前候选，释放预留并删除暂存文件。共享文件或累计字节预算耗尽、用户取消会停止后续工作。
- 诊断保留 `asset_file_limit_exceeded`、`asset_bytes_per_asset_exceeded`、`asset_bytes_total_exceeded`、`asset_pixel_limit_exceeded` 与 `asset_content_encoding_unsupported` 等原因码。文件发布仍使用目标同目录排他暂存、flush/fsync 和原子替换。
- 浏览器的 `blob:`、`data:` PDF 下载直接使用浏览器保存的文件，不重放 URL。文件下载与 arXiv 分块读取默认不限大小。浏览器整块响应默认限制为 150 MiB，缺少可信 `Content-Length` 时只能在读取后检查实际字节数。`PAPER_FETCH_PDF_MAX_BYTES` 可统一指定正整数字节上限。
- HTTP 资产复用标准 hostname 连接池。AMS、Annual Reviews 与 Springer 的独立 assets
  route 采用 cap 2；全局仍最多 4 worker，正文 HTML/PDF 的串行约束不降低资产 worker。
- 每个资产或失败项公开 queue、DNS policy validation、connect-to-headers/TTFB、body
  stream、browser recovery、retry wait、conversion、save 和 total 毫秒及终态。报告只
  聚合这些时间，不保存带签名 query 的 URL。
- 显式请求的页面 screenshot 是诊断输出而非远端 asset：普通 browser screenshot 只截
  viewport，PNG 超过 16 MiB 即丢弃；PDF failure screenshot 直接写文件，超过 16 MiB
  即删除。两者不作为论文资产，也不会绕过统一资产预算与发布边界。

## 配置

后端选择、环境变量及状态目录见[浏览器配置](browser-backends.md#选择与配置)，
版本配对、下载缓存和失败重试见[浏览器安装与准备](deployment.md#浏览器安装与准备)。
CLI 和 Python API 入口只建立准备作用域，首次使用后端才准备；批次共享准备
结果，浏览器会话、clients 和认证状态仍按请求隔离。原生 Chrome 本地验证入口见
[测试说明](../tests/README.md)。

## 诊断边界

Solverr Chrome 启动期间提前退出时，保留 `browser_context_create_failed`、provider、阶段和可确认的退出信号。POSIX 上通过受管进程的负返回码确认退出信号。信号只表明退出方式。HTML 失败后成功交付 PDF 时，回执仍保留 HTML 路线的 `failure_details`，紧凑回执不包含启动参数或私有路径。

`paper-fetch doctor`、解析和帮助命令保持静态、只读。`fetch`、`auth` 和
`browser-preflight` 在首次实际启动前准备 runtime。预检随后执行 live 页面访问与可选
原生 profile 更新。Chrome 使用 Solverr 原生 `click_verify` 自动点击验证控件，并等待自动重定向或下载。Byparr 返回页面或下载的原始阻塞结果，由 `auth ams` 人工处理。登录、
付费、entitlement 与不支持的 challenge 仍遵守访问边界，详见
[Solverr Chrome](browser-backends.md#solverr-chrome)。

IEEE preflight 不以初始 HTTP 202 或 `/rest/document/` 请求作为终态：它最多等待
15 秒，直到 `#article` 包含目标文章号。持续的 AWS WAF 页使用
`reason_code=aws_waf_challenge`、`status=challenge`，diagnostics 保留
`challenge_provider=aws_waf` 。

离线包独立打包官方 Node.js 26.15.1，`PLAYWRIGHT_NODEJS_PATH` 默认指向 POSIX 的 `runtime/node/bin/node` 或 Windows 的 `runtime/node/node.exe`，供各平台的 Playwright 使用。`MATHML_TO_LATEX_NODE_BIN` 使用同一路径。显式环境覆盖继续生效，Playwright 包内原始文件保留。pyee 锁定为 13.0.1。

### AMS 正文抓取与认证

AMS 正文及随正文下载的资产使用同一原生 profile，首次抓取会创建目录。正文遇到登录或验证要求时，交互 CLI 先释放当前浏览器占用，再在同一 profile 认证。重开验证通过后重新获取正文一次。批次和跨进程认证按实际 profile 路径协调，等待可取消。非交互、`--control-stdin` 和 Python 入口报告 `auth_required`。缺少 Byparr 运行时依赖时返回 `not_configured`。

独立的附件发现／下载和定向补图联网前检查 provider 归属、原生状态摘要及认证重开验证标记。正常 Cookie 更新可刷新当前摘要。认证标记存放于所选引擎的 profile。兼容缓存及已存在的本地文件可复用。
