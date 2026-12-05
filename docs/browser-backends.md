# 浏览器后端

当前源码在各受支持的平台使用 Scrapling Chromium。稳定版安装包使用其 Release 标签对应的实现。历史浏览器实现保留在 `feat/byparr` 和 `feat/FlareSolverr`。

`browser` 和 `full` 安装 Scrapling 0.5.2、Patchright 1.64.4 和 Playwright 1.65.3。

## Scrapling Chromium

受管子进程启动 Scrapling 的持久 session，Playwright 在调用线程经本机 CDP 接入同一 Chromium 上下文。准备时调用 `patchright install --no-shell chromium`，复用 `PLAYWRIGHT_BROWSERS_PATH` 或平台默认缓存。可用 `PAPER_FETCH_BROWSER_BINARY_PATH` 指定兼容的 Chromium 可执行文件。运行时将校验后的绝对路径传给受管子进程。

## 选择与配置

<a id="生命周期"></a>

正文 HTML、浏览器 PDF、图片、附件、认证和预检通过同一运行时入口。默认原生 profile 为用户数据目录下的 `publisher-browser-profiles/<provider>/chromium/`。指定 `PAPER_FETCH_BROWSER_PROFILE_DIR`、`PAPER_FETCH_BROWSER_USER_DATA_DIR` 或预检的 `--profile-dir` 时，使用指定目录下的 `chromium/`。目录由 provider 独占，私有缓存 scope 绑定实际后端、目录与可信状态摘要。

可用 `paper-fetch auth <provider>` 在 Chromium 的原生 profile 中登录并验证重开。抓取默认无头，认证使用有头窗口。

## 准备与预检

安装器与首次使用按相同规则准备 Chromium。`paper-fetch doctor --catalog --json` 的 `browser_runtime.backend` 和 `browser_runtime.platform_engine` 分别为 `scrapling` 和 `chromium`。`paper-fetch doctor` 检查 Python 包和本地引擎状态。`paper-fetch browser-preflight` 使用同一 profile 访问出版社样例页面。
