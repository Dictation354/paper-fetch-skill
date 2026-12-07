# 浏览器后端

Linux 和 Windows x86_64 上的 AMS 默认使用 Byparr。macOS 和 ARM 上的 AMS 以及其他出版社使用 Scrapling Chromium。稳定版安装包使用其 Release 标签对应的实现。

`browser` 和 `full` 安装 Scrapling 0.5.3、Patchright 1.64.4 和 Playwright 1.65.3。Linux 和 Windows x86_64 同时安装 `invisible-playwright==0.62.0` 和 `invisible-core==72.86.0`。

## Scrapling Chromium

受管子进程启动 Scrapling 的持久 session，Playwright 在调用线程经本机 CDP 接入同一 Chromium 上下文。准备时调用 `patchright install --no-shell chromium`，复用 `PLAYWRIGHT_BROWSERS_PATH` 或平台默认缓存。可用 `PAPER_FETCH_BROWSER_BINARY_PATH` 指定兼容的 Chromium 可执行文件。运行时将校验后的绝对路径传给受管子进程。

## Byparr

Byparr 使用 Invisible 的原生 Firefox 持久上下文。引擎按锁定版本准备，使用系统用户缓存或 `INVISIBLE_PLAYWRIGHT_CACHE_DIR`。可运行 `python -m invisible_playwright fetch` 预置引擎及 Firefox 证书数据。InvisiblePlaywright 0.62.0 已移除 `INVPW_TRUE_HEADLESS`，启动前需从环境中取消设置该变量。站点要求验证时，页面或下载仍按项目的阻塞规则处理，可通过 `paper-fetch auth ams` 在窗口中人工完成验证。

## 选择与配置

<a id="生命周期"></a>

正文 HTML、浏览器 PDF、图片、附件、认证和预检通过同一运行时入口。Byparr 使用用户数据目录下的 `publisher-browser-profiles/ams/`，Chromium 使用 `publisher-browser-profiles/<provider>/chromium/`。指定 `PAPER_FETCH_BROWSER_PROFILE_DIR`、`PAPER_FETCH_BROWSER_USER_DATA_DIR` 或预检的 `--profile-dir` 时，Byparr 直接使用该目录，Chromium 使用其 `chromium/` 子目录。目录由 provider 独占，批次会话与私有缓存按实际后端和目录隔离，私有缓存还校验可信状态摘要。

可用 `paper-fetch auth <provider>` 在所选引擎的原生 profile 中登录并验证重开。AMS 正文直接使用现有 profile，首次使用时创建。站点要求登录或验证时，交互抓取会认证后重试一次，非交互抓取返回 `auth_required`。缺少 Byparr 运行时依赖时返回 `not_configured`。抓取默认无头，认证使用有头窗口。

## 准备与预检

安装器准备当前平台支持的引擎，运行时也可按需准备。`paper-fetch doctor --catalog --json` 的 `browser_runtime.backend` 和 `browser_runtime.platform_engine` 仍为 `scrapling` 和 `chromium`，`browser_runtime.provider_backends.ams` 报告 AMS 实际后端。`paper-fetch doctor --provider ams` 检查所选引擎的 Python 包与本地状态。`paper-fetch browser-preflight` 使用同一 profile 访问出版社样例页面。
