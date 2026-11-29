# 浏览器后端

`main` 根据系统和架构选择浏览器后端。稳定版安装包使用其 Release 标签对应的实现。

| 平台 | 后端 | 默认原生 profile |
| --- | --- | --- |
| Linux 和 Windows x86_64 | Byparr 3.1.1 + InvisiblePlaywright 0.59.0、invisible-core 69.82.0 | `publisher-browser-profiles/<provider>/` |
| macOS Intel、Apple Silicon，以及 Linux 和 Windows ARM64 | Scrapling 0.5.1 + Patchright 1.64.4 Chromium | `publisher-browser-profiles/<provider>/chromium/` |

`browser` 和 `full` 安装当前平台的依赖，两种后端均使用 Playwright 1.65.2。Chromium 快照保留在 `feat/Scrapling`，历史 Byparr 和 Camoufox 实现保留在 `feat/byparr`。

## Scrapling Chromium

受管子进程启动 Scrapling 的持久 session，Playwright 在调用线程经本机 CDP 接入同一 Chromium 上下文。准备时调用 `patchright install --no-shell chromium`，复用 `PLAYWRIGHT_BROWSERS_PATH` 或平台默认缓存。

## Byparr 与 Invisible

Byparr 在所属线程使用 Invisible 的原生 Firefox 上下文。离线安装包内置经 SHA-256 校验的 Byparr 源码和私有依赖。在线安装在首次准备时获取相同组件。Invisible 按固定 release seal 下载并验证 Firefox 引擎，已验证的缓存可复用。

## 选择与配置

<a id="生命周期"></a>

正文 HTML、浏览器 PDF、图片、附件、认证和预检通过同一运行时入口。指定 `PAPER_FETCH_BROWSER_PROFILE_DIR`、`PAPER_FETCH_BROWSER_USER_DATA_DIR` 或预检的 `--profile-dir` 时，Byparr 使用指定目录，Chromium 使用指定目录下的 `chromium/`。目录由 provider 独占，私有缓存 scope 绑定实际后端、目录与可信状态摘要。

Linux 和 Windows x86_64 可复用历史 Firefox profile。切换到 Chromium 的平台通过 `paper-fetch auth <provider>` 在 Chromium 中登录。抓取默认无头，认证使用有头窗口。可用 `PAPER_FETCH_BROWSER_BINARY_PATH` 指定所选引擎的兼容 executable。

## 准备与预检

安装器与首次使用按相同平台策略准备浏览器。 `paper-fetch doctor --catalog --json` 的 `browser_runtime.backend` 和 `browser_runtime.platform_engine` 显示当前后端和引擎。 `paper-fetch doctor` 检查所选后端的 Python 包和本地引擎状态。 `paper-fetch browser-preflight` 使用同一 profile 访问出版社样例页面。
