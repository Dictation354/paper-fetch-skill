# 浏览器后端

Linux 和 Windows x86_64 上的 AMS 默认使用 Byparr。macOS 和 ARM 上的 AMS 以及其他出版社使用 Solverr 原生服务。稳定版安装包使用其 Release 标签对应的实现。

`browser` 和 `full` 安装 Selenium 4.55.0、func-timeout 4.3.5 和 Playwright 1.66.1。Linux 和 Windows x86_64 同时安装 `invisible-playwright==79.67.0` 和 `invisible-core==79.93.0`。

<a id="solverr-chrome"></a>

## Solverr 原生服务

受管子进程启动 [Solverr 1.11.0](https://github.com/unseensnick/Solverr/releases/tag/v1.11.0) 原生 loopback 服务，导航经过 `/v1`，会话、启动、验证与回退由上游负责。Linux/Windows x86_64 准备 Chrome 与 Stealth 双引擎，其余现有平台提供 Chrome。服务内通过异步 CDP 或 Stealth 原有事件循环展开论文内容、读取图表和采集附件；主进程接收业务结果。无需用户部署服务或 Docker。浏览器保留证书校验，遇到人工授权时仍需登录。

服务依赖由 `solverr-requirements.lock` 完整锁定并安装到独立目录，不覆盖 AMS 的 Invisible 依赖。Solverr 的 Invisible 版本为 0.64.1/core 74.88.0，AMS 保持 79.67.0/core 79.93.0。离线包分别携带主环境和服务依赖；离线依赖快照单独记录 `solverr-wheels` 的版本与哈希。
首次准备从[固定清单](../src/paper_fetch/providers/browser_runtime/solverr-manifest.json)下载源码与 Chrome for Testing、ChromeDriver 159.0.8154.112，锁内验证 SHA-256 并分组件原子安装。支持 Linux 和 macOS 的 x86_64、ARM64 以及 Windows x86_64。默认使用系统用户缓存中的 paper-fetch，可通过 `PLAYWRIGHT_BROWSERS_PATH` 指定缓存根目录。离线运行前应先联网准备或复制同平台的完整缓存，包含源码、许可及完成标记。离线包携带 Python 依赖和下载清单。

`PAPER_FETCH_BROWSER_BINARY_PATH` 和 `PAPER_FETCH_BROWSER_DRIVER_PATH` 分别覆盖浏览器与驱动。版本的前三段必须相同。Windows ARM64 需同时指定兼容组合。准备失败时保留核心功能并报告缺失项。原有 `chromium/` 登录目录不迁移，请在新目录中重新认证。

离线依赖证据的 `browser.on_demand` 按目标平台记录来源、版本、SHA-256 和许可文件。Solverr 源码包保留 GPL-3.0 的 `LICENSE` 与上游 `NOTICE`，Chrome 保留 `ABOUT`（条款见 `chrome://terms`，第三方声明见 `chrome://credits`），ChromeDriver 保留 `LICENSE.chromedriver` 和 `THIRD_PARTY_NOTICES.chromedriver`。这三个组件均在使用时单独准备，未随离线包分发。

## Byparr

Byparr 使用 Invisible 的原生 Firefox 持久上下文。引擎按锁定版本准备，使用系统用户缓存或 `INVISIBLE_PLAYWRIGHT_CACHE_DIR`。可运行 `python -m invisible_playwright fetch` 预置引擎及 Firefox 证书数据。InvisiblePlaywright 已移除 `INVPW_TRUE_HEADLESS`，启动前需从环境中取消设置该变量。站点要求验证时，页面或下载仍按项目的阻塞规则处理，可通过 `paper-fetch auth ams` 在窗口中人工完成验证。

## 选择与配置

<a id="生命周期"></a>

正文 HTML、浏览器 PDF、图片、附件、认证和预检通过同一运行时入口。Byparr 使用用户数据目录下的 `publisher-browser-profiles/ams/`，Chromium 使用 `publisher-browser-profiles/<provider>/solverr/`。指定 `PAPER_FETCH_BROWSER_PROFILE_DIR`、`PAPER_FETCH_BROWSER_USER_DATA_DIR` 或预检的 `--profile-dir` 时，Byparr 直接使用该目录，Chrome 使用其 `solverr/` 子目录，Stealth 使用同级 `solverr-stealth/`。目录由 provider 独占，批次会话与私有缓存按实际后端和目录隔离，私有缓存还校验包含实际引擎及各引擎状态的可信摘要；旧元数据缺少引擎字段时解释为 Chrome。

可用 `paper-fetch auth <provider>` 在所选引擎的原生 profile 中登录并验证重开。AMS 正文直接使用现有 profile，首次使用时创建。站点要求登录或验证时，交互抓取会认证后重试一次，非交互抓取返回 `auth_required`。缺少 Byparr 运行时依赖时返回 `not_configured`。抓取默认无头，认证使用有头窗口。

## 准备与预检

安装器准备当前平台支持的引擎，运行时也可按需准备。`paper-fetch doctor --catalog --json` 的 `browser_runtime.backend` 和 `browser_runtime.platform_engine` 分别为 `solverr` 和 `chrome`，`browser_runtime.provider_backends.ams` 报告 AMS 实际后端。`paper-fetch doctor --provider ams` 检查所选引擎的 Python 包与本地状态。`paper-fetch browser-preflight` 使用同一 profile 访问出版社样例页面。
