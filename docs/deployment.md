# 部署指南

安装、配置、Skill 安装和升级见下文。
provider 差异见 [providers.md](providers.md)，浏览器组件与状态见 [browser-backends.md](browser-backends.md)，
原生 macOS 证据边界见 [适配说明](#macos-适配与证据边界)。已安装 skill 的独立说明位于
[environment.md](../skills/paper-fetch-skill/references/environment.md) 和
[cli-workflow.md](../skills/paper-fetch-skill/references/cli-workflow.md)。

## 1. 安装 Python 包

安装器在核心安装完成后默认准备当前平台的浏览器，首次安装、升级与重装均复用匹配的浏览器缓存，准备失败保留核心安装。跳过选项、离线预置和重试入口见
[浏览器安装与准备](#浏览器安装与准备)。后续可选配置只处理凭据、Ghostscript 和
libvips，图片工具默认不选，不会再次启动浏览器。

默认 `pip install .` 只安装轻量 core。按需要选择 `.[browser]`（浏览器/HTML）、
`.[pdf]`（PDF 转换）或 `.[full]`（两者）。本地开发使用 conda 和 uv，从已提交的锁文件恢复 Python 3.14 环境中的 `dev` 和 `full` 依赖：

```bash
scripts/dev-bootstrap.sh
```

如果目标是把本仓库的完整本地运行环境一次性准备好，推荐先使用顶层一键安装脚本：

```bash
./install.sh
```

默认行为：

- 创建仓库内 `.venv`
- 安装当前 Python 包
- 如果存在 `.env.example` 且用户配置文件还不存在，按 `platformdirs` 创建配置：
  Linux 常见路径是 `~/.config/paper-fetch/.env`，macOS 是
  `~/Library/Application Support/paper-fetch/.env`
- 安装 Python 依赖、外部公式后端和图片转换后端；源码在线安装默认准备支持的浏览器，可用 `--skip-browser-prepare` 跳过；运行时首次使用后端时自动准备
- 安装结束时提示 Elsevier 官方 API key 的申请入口和配置位置；使用 Elsevier API 路线时从 <https://dev.elsevier.com/> 申请并设置 `ELSEVIER_API_KEY`

补充说明：

- 这是在线一键安装入口：用户不需要手动准备公式后端；浏览器路径通过统一后端接口执行。CLI/library 在首次实际使用后端时自动准备组件；进入受限网络前可按 [预置说明](#浏览器安装与准备) 准备所选引擎，再用 `paper-fetch browser-preflight` 验证
- 如果只想安装 Python 包和配置骨架，不准备外部公式或图片转换后端，使用 `./install.sh --lite`
- 如果要装进当前 `python3` 环境而不是 `.venv`，使用 `./install.sh --system`
- arXiv 的摘要页、HTML、备用 PDF 和资产下载均使用平台浏览器。官方 HTML 缺失或正文不足时，浏览器下载 PDF 后交给现有 PDF 转换器。
- 如果只想跳过公式 Node fallback，可使用 `--no-node`

### 浏览器安装与准备

core 不包含浏览器依赖；pip 安装可选择：

```bash
python -m pip install "paper-fetch-skill[browser]"
python -m pip install "paper-fetch-skill[full]"
```

`full` 同时包含 PDF 能力。各平台离线包内置 Selenium 4.55.0、func-timeout 4.3.5 和 Playwright 1.66.1。依赖快照构建时先为仅发布源码包的 func-timeout 构建 wheel，离线安装使用已构建的 wheel。Linux 和 Windows x86_64 离线包还内置 `invisible-playwright==79.67.0` 和 `invisible-core==79.93.0`，供 AMS 的 Byparr 后端使用。首次准备按[浏览器后端说明](browser-backends.md)下载并验证 Solverr 1.11.0 与 Chrome for Testing、ChromeDriver 159.0.8154.112。可通过 `PLAYWRIGHT_BROWSERS_PATH` 预置完整缓存，或使用 `PAPER_FETCH_BROWSER_BINARY_PATH` 与 `PAPER_FETCH_BROWSER_DRIVER_PATH` 指定匹配的可执行文件。显式指定仍需已缓存的 Solverr 源码。

在线 `--lite`、POSIX `--skip-browser-prepare` 或 Windows `/SKIPBROWSERPREPARE` 可跳过安装时的准备。进入受限网络前，在联网环境运行以下命令，也可用于准备失败后的重试。

```bash
python -m paper_fetch.offline_setup --install-root <install-dir> --env-file <config.env> --prepare-browsers
```

`--non-interactive` 允许用户级下载。Debian/Ubuntu 缺共享库时显示 APT 指引，交互模式经确认后安装。`--prepare-browsers` 在 Linux 和 Windows x86_64 准备 Solverr 的 Chrome、Stealth 双引擎及 Byparr，在 macOS 和 ARM 准备 Solverr Chrome。安装器使用临时 profile 验证原生服务默认 Chrome 会话和适用平台的 Byparr 会话，结果写入 `browser-setup-results.txt`。失败或取消保留核心安装。

持久 profile 位于各使用 Solverr 的 provider 状态目录下的 `solverr/`，可用 `paper-fetch auth <provider>` 登录。

### 离线包

离线发布支持 Linux x86_64、macOS 15+ arm64 和 Windows x86_64。Linux 按 CPython ABI 提供 3.11、3.12、3.13、3.14 自解压 `.sh` 安装器，内部 payload 是预安装 runtime 包；macOS 也按 CPython ABI 提供 3.11、3.12、3.13、3.14 tarball，由固定 `macos-15` runner 原生构建 arm64 产物，并在 manifest 声明最低 macOS 15.0；Windows 提供一个内置 CPython 3.14 x64 的 Inno Setup 安装器：

```text
paper-fetch-skill-offline-linux-x86_64-cp311.sh
paper-fetch-skill-offline-linux-x86_64-cp312.sh
paper-fetch-skill-offline-linux-x86_64-cp313.sh
paper-fetch-skill-offline-linux-x86_64-cp314.sh
paper-fetch-skill-offline-macos-arm64-cp311.tar.gz
paper-fetch-skill-offline-macos-arm64-cp312.tar.gz
paper-fetch-skill-offline-macos-arm64-cp313.tar.gz
paper-fetch-skill-offline-macos-arm64-cp314.tar.gz
paper-fetch-skill-windows-x86_64-setup.exe
```

构建和发布流程统一见 [CI / GitHub Actions](#ci--github-actions) 与
[发布前检查](#release-checklist)。离线包按对应原生平台构建和验证，Linux/WSL 不能
替代 macOS 或 Windows 安装证据。

在 GitHub Actions 的 macOS 验证中，安装、升级和卸载使用临时 HOME。仅两次浏览器准备命令使用运行器原有的 HOME，避免 Chrome 在临时用户目录下初始化会话超时。两次检查使用同一临时浏览器缓存，各自使用独立的临时 profile。

#### 锁定依赖与更新

`browser` 与 `full` 依据平台安装[浏览器依赖](browser-backends.md)。Linux arm64 通过在线安装使用 Solverr Chrome。

`uv.lock` 固定开发和 CI 版本。离线构建核对目标 wheelhouse 和实际安装的包，`offline-manifest.json` 的 `components.browser.package_versions` 记录随包分发的浏览器 Python 包，`components.browser.provider_backends.ams` 记录 AMS 后端。浏览器可执行文件由准备流程下载。
SBOM 与依赖快照从实际目标安装生成。quality job 在其它静态门禁之前通过独立的 `Check lockfile freshness` 步骤执行 `uv lock --check`，项目版本、依赖声明或 lock metadata 的陈旧状态会直接令 CI 失败；后续 `uv sync --frozen` 只消费已验证的锁文件，不会在常规运行中重新选择版本。Dependabot 每周为 pip、npm 和 GitHub Actions 更新创建可跟进的 PR；普通 PR 继续由 `verify.yml` 对锁定依赖执行全 extras 漏洞审计。离线 wheelhouse/hash manifest 继续负责跨平台离线资产，不替代开发锁文件。

PDF 的 `pdf/full` extras 协调使用 `PyMuPDF>=2,<3` 与 `pymupdf4llm>=2,<3`，
开发环境将这两个包及 `pymupdf-layout` 锁定为 2.3，继续维护 2.x。
转换调用、上游输出透传及资产落盘语义保持不变。

HTML 提取使用项目内的发布方适配器和共享结构化阅读器。部署验证覆盖字符集解码、原始公式及表格锚点。
普通方括号在 Markdown 源文中可转义，表格引用的可见文本与链接目标按 CommonMark 渲染结果验收。

原生 macOS 门禁验证受管 Solverr Chrome 的启动、页面响应、持久 profile 重开和清理。浏览器生命周期用例使用一个 pytest worker，每个用例按需启动多个 Solverr Chrome 进程。Linux 与 macOS 发布矩阵从各自的安装包验证安装后的引擎首次准备、启动和缓存复用。Windows 在原生安装生命周期门禁执行对应检查。

版本以 `pyproject.toml` 的 `[project].version` 为准，CLI 和 User-Agent 从元数据派生。
`scripts/sync_version.py --write` 同步 Inno `AppVersion`；`--check` 验证安装器及人工维护的
中英文 changelog 版本章节。发布命令见[发布前检查](#release-checklist)。

Linux 目标机直接运行与 Python ABI 匹配的 `.sh`。默认安装到 `~/.local/share/paper-fetch-skill`：

```bash
chmod +x paper-fetch-skill-offline-linux-x86_64-cp312.sh
./paper-fetch-skill-offline-linux-x86_64-cp312.sh --preset=headless --no-user-config
source ~/.local/share/paper-fetch-skill/activate-offline.sh
```

桌面显示环境可用：

```bash
./paper-fetch-skill-offline-linux-x86_64-cp312.sh --preset=headful --no-user-config
```

如需固定到自定义目录：

```bash
./paper-fetch-skill-offline-linux-x86_64-cp312.sh --install-dir "$HOME/tools/paper-fetch-skill" --preset=headless --no-user-config
source "$HOME/tools/paper-fetch-skill/activate-offline.sh"
```

macOS 目标机必须是 macOS 15+ Apple Silicon，并使用与本机 CPython ABI 匹配的
arm64 tarball。`scripts/verify-offline-package.sh` 在解包前检查全部成员，只接受同一顶层目录内的普通文件和目录。拒绝路径穿越、重复路径、符号链接、硬链接和特殊文件，包括指向包内的链接。安装时继续核验校验和、完整文件清单和 quarantine。解压后运行包内安装脚本：

```bash
tar -xzf paper-fetch-skill-offline-macos-arm64-cp312.tar.gz
cd paper-fetch-skill-offline-macos-arm64-cp312
./install-offline.sh --preset=headful --no-user-config
source ~/.local/share/paper-fetch-skill/activate-offline.sh
```

安装器在任何用户级写入前验证 manifest、checksum、Darwin/arm64、CPython ABI、
最低 macOS 15.0 和 quarantine。若 bundle 带
`com.apple.quarantine`，安装器会 fail closed；先核验 Release 来源和
`SHA256SUMS`，再由用户显式清除解压目录的 quarantine 后重试：

```bash
xattr -dr com.apple.quarantine \
  ./paper-fetch-skill-offline-macos-arm64-cp312
```

安装器不会自行移除 quarantine。包内 texmath 使用 ad-hoc codesign；这验证
Mach-O 结构，不等同于 Developer ID 签名或 Apple notarization。

进入离线环境前，在联网阶段按[浏览器预置说明](#浏览器安装与准备)准备
当前平台浏览器及所需模型，并运行 `paper-fetch browser-preflight` 检查实际启动和站点访问。
离线安装使用激活后的 `python`，或 `<install>/runtime/paper-fetch-python`。

Preset 选项：

- `headless` 面向服务器或无桌面环境。
- `headful` 面向 macOS 或常规桌面显示环境。

Shell rc 写入策略：

- Linux / macOS 安装脚本会把 payload 复制到固定安装目录，使用该目录下的 `bin/` 启动器和 `runtime/site-packages/` 已安装 Python 包，并复制 Codex / Claude Code / Antigravity skill。
- Bash 写 `~/.bashrc`，Zsh 写 `~/.zshrc`，Fish 写 `~/.config/fish/conf.d/paper-fetch-offline.fish`。
- `~/.zshrc` 是符号链接时，安装和卸载修改链接目标并保留符号链接本身；不会用临时文件 `mv` 覆盖成普通文件。
- 无法识别 `$SHELL` 时写 `~/.profile` 并打印提示。

`activate-offline.sh` 入口：

- 安装后新开 shell，或临时执行 `source ~/.local/share/paper-fetch-skill/activate-offline.sh`；自定义安装目录时使用该目录下的 `activate-offline.sh`。
- `activate-offline.sh` 会用包内 Python 和 `python-dotenv` 按 dotenv 语法解析本安装目录的 `offline.env`，或安装时通过 `--reuse-env-file` 绑定的外部文件，再逐个导出合法 env key；不会 `source` 该文件或执行其中的命令替换、函数定义、普通 shell 命令。默认 activate 使用安装时绑定的配置，不受外层 `PAPER_FETCH_ENV_FILE` 覆盖。

Windows 目标机运行安装器即可：

```powershell
.\paper-fetch-skill-windows-x86_64-setup.exe
```

Windows 安装器复制 runtime 与 Skill，配置用户 PATH，并保留用户其他服务配置。

核心安装及 smoke 检查成功后，三平台提供可选配置向导。Linux/macOS 使用终端，`--non-interactive`、无可交互终端或 `--skip-smoke` 时跳过；Windows 使用 Inno 密码输入框和默认未选中的组件选项，`/SILENT`、`/VERYSILENT` 不进入可选阶段。可选配置只处理凭据和图片工具，图片工具下载、安装默认关闭，各组件独立选择；可选阶段断网、拒绝、取消、sudo/UAC 或功能验证失败不会回滚核心安装。

- Elsevier API Key 与 Wiley TDM Token 隐藏输入，留空保留旧值，只更新明确填写的 `ELSEVIER_API_KEY` / `WILEY_TDM_CLIENT_TOKEN`。凭据按 dotenv 转义、去重并原子保存，POSIX 文件权限为 `0600`，Windows 使用用户专属 DACL；不会进入命令行、日志或宿主注册参数。`--reuse-env-file` 的外部文件保持只读，向导提供手动配置说明。
- Linux 实际加载 GTK、X11/XCB、音频等共享库；不能确认时报告“未验证”。Debian/Ubuntu 根据当前 APT sources 的候选解析 `t64` 包名，先显示确切清单和命令，在自动准备阶段询问浏览器系统依赖安装，在可选阶段分别询问 Ghostscript 和 libvips 安装。仅 APT 子进程使用 sudo（由 sudo 收取密码），不刷新软件源、不全系统升级。缺包时给出建议，包锁/权限失败保留现有结果并重新检测；其它发行版仅检测和提示。
- macOS 保持 15+ arm64、CPython ABI、quarantine 和原生验证边界。已有 Homebrew 时可分别安装 `ghostscript`、`vips`，使用实际 prefix 下的绝对路径，无 `sudo brew`；无 Homebrew 时仅提供 [官方说明](https://brew.sh/)，不安装 Homebrew/Xcode/CLT，不清除 quarantine。
- Windows 图片工具固定于 `installer/manifest.json`：已从官方 release 下载并核验 [Ghostscript 10.08.1 x64 EXE](https://github.com/ArtifexSoftware/ghostpdl-downloads/releases/tag/gs10081)、[libvips 8.19.0 x64 all ZIP](https://github.com/libvips/build-win64-mxe/releases/tag/v8.19.0) 的 SHA-256；用户安装时不查询 latest。下载先进入临时目录，摘要通过后才执行或解压；ZIP 拒绝路径逃逸、链接、重复路径及特殊文件，保留完整 DLL 和资源。
- Ghostscript 使用 [官方安装器](https://github.com/ArtifexSoftware/ghostpdl/blob/master/psi/nsisinst.nsi)，可见运行，使用末尾 `/D=<install-dir>\image-tools\ghostscript\<version>`；官方安装器要求管理员权限并写系统注册表。检测 PATH、配置和官方注册位置，优先复用有效工具；目标版本已注册但失效时仅给出修复提示。用户在官方向导更改目录时，以注册及转换验证确认的位置为准，外部目录不归 paper-fetch 清理。libvips 完整解压到 `image-tools\libvips\<version>`。
- 图片工具必须完成真实 EPS/TIFF → PNG 转换、PNG 解码与像素检查，才将绝对路径保存到既有 `PAPER_FETCH_GHOSTSCRIPT_BIN` / `PAPER_FETCH_VIPS_BIN`。版本探测成功不等于转换就绪。Windows 用独立 `optional-tools.json` 记录版本、来源、目录、归属、文件摘要及验证状态，与 release payload 清单分开。
自动浏览器准备以普通用户使用既有 channel/pin/cache 和成功检查记录；随后只启动本地 `about:blank` 验证，不访问出版社、不登录、不保存 provider state。浏览器结果单独保存到 `browser-setup-results.txt`，可选配置不会再次启动浏览器。

Windows 耗时步骤有进度窗口和控制台结果，可用 Ctrl+C 取消当前可选步骤；官方 Ghostscript 向导及 UAC 可直接取消。完成后显示汇总，并写入不含凭据的 `optional-setup-results.txt`。Unix 汇总输出到终端。重启已运行的宿主后配置生效。需要重试时可使用安装目录绝对运行时执行 `-m paper_fetch.offline_setup --install-root <install-dir>`（Unix）；Windows 重新运行 EXE 向导。

离线更新：已安装官方包且命令支持 `update` 时，运行 `paper-fetch update`。命令通过 [GitHub latest release API](https://docs.github.com/en/rest/releases/releases#get-the-latest-release) 查询固定仓库 `Dictation354/paper-fetch-skill` 的最新正式 Release，仅升级到更高版本。按当前平台、架构和标准 CPython ABI 选择安装包，安装包与 `SHA256SUMS` 均取自本次 Release；流式下载至临时目录并核验 SHA256 后才执行。

Linux/macOS 自动把当前安装目录、当前 Python、现有配置解析得到的 headless/headful 和外部 env 路径传给安装器，以 `--non-interactive` 跳过可选配置。macOS 在解包前拒绝越界路径、符号/硬链接、特殊文件及路径冲突，随后执行包内 `install-offline.sh`，保留原 ABI、payload inventory 和 quarantine 检查。Unix 下载临时文件在命令结束后清理。

Windows 下载校验后以 `/DIR=<当前安装目录>` 启动图形安装向导，CLI 随即返回 `0` 释放 runtime，并输出“已启动安装向导”和保留的安装包路径；升级结果由向导报告。Linux/macOS 完成升级或当前版本相同/更新时返回 `0`；不支持的安装方式或查询、下载、校验、安装失败返回 `1`，错误写 stderr。升级的配置、论文、认证状态和宿主集成保留行为仍由原安装器负责。

手动下载安装包更新：

- Windows：下载新版 `paper-fetch-skill-windows-x86_64-setup.exe` 并直接运行。安装路径和 `AppId` 固定；安装器先备份 `offline.env`，再通过固定版本与摘要的 UninsIS 1.7.0 静默运行同 `AppId` 的既有卸载器，并等待 Inno 的 TEMP 第二阶段删除原卸载器 EXE 后才覆盖新版 runtime-only payload。启动旧卸载器前，安装器会检查原安装目录的卸载脚本，将已知会误读 Codex 配置的语句修正为显式读取 UTF-8。修正失败时中止升级。既有卸载器只移除自身管理的文件，不递归清空目录，因此 `offline.env`、`downloads/` 和其它用户自建文件会保留；UninsIS 的 LGPL 与 provenance notice 随安装器分发，新版 helper 只替换 managed runtime block，并重新写入 PATH、skill 和 Skill 安装。
- Linux：下载与目标机 CPython ABI 匹配的新 `.sh` 后直接运行。默认安装目录固定为 `~/.local/share/paper-fetch-skill`，升级时先在目标文件系统的独立临时目录复制新版 payload，重新验证 checksum、精确 inventory、入口和 skill。随后备份并逐项替换受管组件；写入 runtime marker、验证已安装 skill，并执行原有开关控制的 smoke（含浏览器 Python 包检查）后才提交。提交前失败会恢复旧组件并保留原退出码；回滚失败会报告并保留备份目录。成功后清理备份、临时目录和源码/构建残留，再刷新配置、已安装 skill 与 shell 启动文件中的 managed block。论文目录、用户自建文件和环境文件不参与运行时替换。若希望更新时不改动外部 `offline.env`，用 `--reuse-env-file` 指向现有文件；安装脚本不会写入该文件，会更新 shell 启动文件中的 managed block 与 CLI 的默认配置路径。
- macOS：在 macOS 15+ arm64 目标机下载或构建与 CPython ABI 匹配的新 tarball，核验 checksum / quarantine 后运行 `install-offline.sh`；更新语义与 Linux 相同，默认固定安装目录同样是 `~/.local/share/paper-fetch-skill`。

```bash
./paper-fetch-skill-offline-linux-x86_64-cp312.sh --preset=headless --no-user-config
./paper-fetch-skill-offline-linux-x86_64-cp312.sh --preset=headless --no-user-config --reuse-env-file /path/to/shared/offline.env
source ~/.local/share/paper-fetch-skill/activate-offline.sh
```

被复用的 `offline.env` 可以保留原 managed block；运行时路径会通过 shell / activate / 宿主进程环境覆盖为新安装目录路径，文件内容只按 dotenv 解析，不当 shell 执行。更新后重启 Codex / Claude Code / Antigravity。

离线卸载：

Windows 正式卸载默认保留可选工具，交互窗口提供默认关闭的清理复选框，静默卸载（包括升级先卸载）始终保留。清理仅接受 `optional-tools.json` 中本向导拥有的版本目录：Ghostscript 校对注册路径和官方卸载器摘要后调用对应可见卸载器；UAC 取消、路径不符或失败时保留并报告位置。libvips 仅删除清单内摘要未变的文件，新增/修改文件保留。清理报告保存为 `optional-cleanup-results.txt`。Linux/macOS 不卸载 APT/Homebrew 工具；三平台卸载保留共享浏览器缓存与用户 profile。

- Windows：在“设置 > 应用 > 已安装的应用”中卸载 `Paper Fetch Skill`，或运行 `%LOCALAPPDATA%\PaperFetchSkill\unins000.exe`。卸载器会删除其管理的 runtime、wrapper、bundled skill 和元数据，删除安装器复制的 Codex / Claude Code / Antigravity skill、用户 PATH 中的安装目录 `bin`，并移除安装器管理的 Skill 安装；`offline.env`、`downloads/` 内用户文件、其它安装根用户内容及用户手写的其它 Codex / Claude / Antigravity 配置会保留。
- Linux：运行 `~/.local/share/paper-fetch-skill/install-offline.sh --uninstall`，自定义目录则运行该目录下的 `install-offline.sh --install-dir <path> --uninstall`。该路径不做 checksum、Python ABI 或 bundle asset 检查，只删除 Codex skill 的当前路径 `~/.agents/skills/paper-fetch-skill`、`~/.claude/skills/paper-fetch-skill`、`~/.gemini/antigravity-cli/skills/paper-fetch-skill`，并清理 shell 启动文件和用户配置中的 installer managed block；不会删除固定安装目录、`bin/`、`runtime/`、`offline.env`、`downloads/`，也不会删除用户配置中的非 managed 内容。需要删除固定安装目录时显式运行 `install-offline.sh --purge`。
- macOS：卸载命令与 Linux 相同；如果使用自定义安装目录，运行该目录下的 `install-offline.sh --install-dir <path> --uninstall`。卸载只清理 `~/Library/Application Support/paper-fetch/.env` 的 managed block，保留用户自写内容。`--purge` 会在删除任何用户集成之前拒绝 `/`、HOME 及其祖先、尚未安装的当前 bundle root 等危险目标，并要求目标目录中的 schema 3 `offline-manifest.json` 证明 project / entrypoint 所有权且存在 `runtime/python-bin` 安装标记；校验失败时不会做部分卸载。

离线安装约束：

- Linux / macOS 必须使用标准 GIL CPython，版本、`SOABI` 和架构均须与包名及 `offline-manifest.json` 目标完全匹配。`cp311` 包要求 CPython 3.11.5 或更新的 3.11 补丁版本。macOS `cp313` arm64 包要求原生 arm64 CPython `3.13.x`。安装器会在写入前拒绝 Rosetta x86_64 Python 和 free-threaded/debug ABI
- Linux / macOS 安装器会校验 `offline-manifest.json` 的 `target.platform` 和 `target.arch`；macOS 离线包只支持 arm64
- macOS manifest 额外声明 `target.minimum_os_version = "15.0"`；安装器通过系统版本检查确认目标机满足最低版本，并在 shell、skill 和用户配置写入前完成所有平台、ABI、checksum 与整个 bundle 的递归 quarantine 预检
- Linux 离线安装默认使用 `/usr/bin/python3`，不受 PATH 中 Miniforge、Conda 或 virtualenv 的优先级影响；macOS 默认仍使用 PATH 中的 `python3`。可通过 `--python /path/to/python3.14` 或 `--python=/path/to/python3.14` 自选解释器，也接受命令名和相对路径。安装时选择顺序为 `--python` → `PAPER_FETCH_OFFLINE_PYTHON_BIN` → 平台默认值；例如 `bash paper-fetch-skill-offline-linux-x86_64-cp314.sh --python /usr/bin/python3.14`。所选解释器必须匹配包的 ABI，缺失或不匹配时安装停止，可用 `--python` 指定兼容解释器
- Linux / macOS 安装时把选中解释器的绝对路径写入 `runtime/python-bin`，并在安装结果中显示；后续 `runtime/paper-fetch-python` 私有 launcher 和 CLI wrapper 都复用该解释器。运行时仍允许 `PAPER_FETCH_OFFLINE_PYTHON_BIN` 显式覆盖绑定；`paper-fetch update` 沿用当前解释器。离线包包含 Python 依赖，不包含独立解释器；`bin/` 不暴露通用 `python` wrapper
- Windows 安装器内置 CPython 3.14.11 x64。构建器按 `installer/manifest.json` 中的版本和 python.org URL 下载，并在解压前校验官方 SHA-256 `52b9775fe08eb7344068fb2ea161482cd78fdccbbe921603271cd60aaaec5964`。目标机无需预装 Python
- Linux 构建阶段用临时 wheelhouse 把项目和依赖安装进 `runtime/site-packages`，然后只把安装后的 runtime、`bin/` 启动器、公式工具和 skill 放进自解压 `.sh` payload；目标机安装阶段不运行 pip，不包含源码树、`dist/` 或 `wheelhouse/`
- browser/full 的 Python 依赖随离线 runtime 分发；当前平台浏览器 binary 和所需模型由[准备流程](#浏览器安装与准备)管理。离线使用需提前预置；现有安装验证不覆盖完全断网的浏览器启动。
- Linux `.sh` payload 不包含仓库源码快照和 `tests/` 目录；离线安装目标是运行已打包工具，不在目标机执行项目测试
- Linux、macOS、Windows 离线包都携带原生 texmath 0.13.5，分别位于 `formula-tools/bin/texmath` 和 `formula-tools/bin/texmath.exe`，并将它作为首选公式后端；`mathml-to-latex>=1.8.0,<2.0.0` 和独立打包在 `runtime/node` 的 Node 作为二级转换回退。公式工具和离线包同时携带固定为 4.1.3 的 MathJax、TeX 字库、mhchem 与 bbm 字形扩展，预载 `bbm`、`textcomp` 及既有扩展，供源 TeX 与 MathML 转换结果的编译／排版校验使用。LitRoot 提交由 `scripts/sync_mathjax_engine.py /path/to/LitRoot` 生成的引擎副本；`--check`、副本摘要测试和独立检查器阻止内容漂移。`src/paper_fetch/resources/formula` 是 Node manifest、lockfile 和转换脚本的唯一源码位置；checkout runtime 直接引用它，Python 安装器和离线构建将它暂存到 `formula-tools`。目标机不编译 texmath，也不运行 `npm install`。CI / release 公式构建固定使用 `haskell-actions/setup` v2.13.1 的完整 SHA、GHC 9.14.2 和 Cabal 3.18.2.0。工作流固定 GHCup 上游 vanilla 目录的提交，以解析这两个版本的官方二进制包。macOS 构建会把非系统 Mach-O dylib 复制到 `formula-tools/lib`，用 `@rpath` / `@loader_path` 重写引用，并对 texmath 与随包 dylib 做 ad-hoc codesign
- Linux / macOS 会配置安装目录内 `image-tools` 作为图片转换工具查找目录；离线构建不会把构建机 PATH 上的 Ghostscript/libvips 符号链接固化进包内。运行时找到 Ghostscript 时可转 EPS，找到 libvips 时可转 TIFF；缺少对应工具时只影响 AMS `Download Figure` 源图转换，网页 JPG/PNG 候选仍可回退
- Linux / macOS 默认写固定安装目录内的 `offline.env`、生成可在 bash/zsh 中 `source` 的 `activate-offline.sh`、复制三份 host skill，并把离线 CLI PATH、工具路径、`PAPER_FETCH_ENV_FILE`、`PYTHONUTF8`、`PYTHONIOENCODING` 等写入当前 shell 启动文件；`offline.env` 的 managed block 写入 `PAPER_FETCH_BROWSER_HEADLESS=true`，浏览器使用引擎自己的 UA。只有显式传 `--user-config` 才会把受标记管理的运行时块合并到用户配置；Linux 目标是 `~/.config/paper-fetch/.env`，macOS 目标是 `~/Library/Application Support/paper-fetch/.env`
- Linux / macOS 离线安装创建受管的 `~/.local/bin/paper-fetch`。可在未激活环境的 shell 中直接调用这个文件或安装目录的 `bin/paper-fetch`，启动器会把随包工具目录加入 PATH。遇到符号链接或已有用户启动器时保留原路径。`--uninstall` 只移除受管启动器
- Linux / macOS `--install-dir <path>` 只接受不存在、空目录，或同时带 schema 3 ownership manifest 与 `runtime/python-bin` marker 的既有安装目录；拒绝 HOME/祖先、非空未拥有目录及指向它的 symlink。合法升级会清理 `src/`、`tests/`、`wheelhouse/`、`dist/`、`.github/` 等残留，保留安装目录内 `offline.env`，并保留用户配置中非 managed 内容
- Linux / macOS `--reuse-env-file <path>` 会把 `PAPER_FETCH_ENV_FILE` 指向现有文件且不修改该文件；其它 runtime 路径仍由新安装目录写入 shell / activate / 运行环境，未激活时两个 CLI 入口也默认读取该外部文件，可用显式 `PAPER_FETCH_ENV_FILE` 覆盖。后续常规升级恢复默认 `offline.env`。activate 时只做安全 dotenv 解析
- Linux / macOS 写入 shell 启动文件时会先替换既有受管理 block，重复安装不会重复追加；不修改 `/etc/profile`。macOS 的 `.zshrc` 即使是 symlink 也保持 symlink
- Windows 首次安装会写安装目录内 `offline.env`；升级安装会保留用户已有内容，只替换 managed runtime block。Skill 安装环境固定指向安装目录内 runtime 路径，并设置 `PYTHONUTF8=1`、`PYTHONIOENCODING=utf-8`、`PAPER_FETCH_BROWSER_HEADLESS=true`，不注入 Chrome UA。全部平台将 `MATHML_TO_LATEX_NODE_BIN` 和 `PLAYWRIGHT_NODEJS_PATH` 默认指向独立打包的官方 Node 26.15.1（POSIX：`runtime/node/bin/node`；Windows：`runtime/node/node.exe`），公式工具、Playwright 共用该运行时，并保留显式环境覆盖。Node 版本、下载 URL 和官方 SHA-256 由 `installer/manifest.json` 管理，许可证随包分发，离线 manifest、dependency evidence 和 SBOM 记录来源、归档摘要与实际可执行文件摘要
- Windows 安装、升级或手工修改 `offline.env` 后，需要重启 Codex Desktop / Claude Code / Antigravity；已启动的 宿主进程不会自动继承新写入的 env。
- Windows GUI 安装完成页会提示 Elsevier API key 申请入口和包内 `offline.env` 位置，并提供可选的 Notepad 打开项；silent 安装不会弹出该提示。使用 Elsevier API 路线时从 <https://dev.elsevier.com/> 申请 key，并在该文件中填写 `ELSEVIER_API_KEY`
- `--preset=headless` / `--preset=headful` 设置当前平台引擎的 headed/headless 行为

构建离线包：

```bash
scripts/build-offline-package.sh --output-dir dist
```

Windows 构建在 PowerShell 中执行：

```powershell
.\scripts\build-offline-package-windows.ps1 -OutputDir dist
```

**包命名与路径安全。** Linux / macOS 构建脚本会从当前平台、架构和 Python 推导包名；例如 Linux x86_64 上 `PYTHON_BIN=python3.13 scripts/build-offline-package.sh` 会默认生成 `paper-fetch-skill-offline-linux-x86_64-cp313.sh`，原生 Darwin arm64 上会生成 `paper-fetch-skill-offline-macos-arm64-cp313.tar.gz`。显式和 manifest 派生的包名都只能是安全单路径组件。构建根会 canonicalize 并拒绝 `/`、HOME、仓库及其祖先；非空 staging 只有携带匹配仓库、canonical 路径和包名的 `.paper-fetch-offline-staging-owner` 才可清理。临时 wheelhouse/project wheel 位于 owned staging，marker 与临时目录均不进入产物；output dir 不得位于 staging，正式 artifact 先写同目录临时文件再原子 rename，失败不会覆盖已有正式文件。

公式 workspace 要求 Node ≥22.12.0；在线安装遇到旧版本会提示升级，并保留核心安装。已有 workspace 按 `package-lock.json` 核对全部依赖版本，传递依赖变更时重新执行 `npm ci`。

**平台构建范围。** 构建解释器必须是标准 GIL CPython，架构须与宿主目标一致。`cp311` 构建要求至少使用 CPython 3.11.5。正式发布的 Linux x86_64 `cp311`、`cp312`、`cp313` 离线包在 Ubuntu 24.04（glibc 2.39）上解析依赖、构建和验证，安装时须使用对应 ABI 的 CPython。macOS 构建只接受 Darwin arm64，并把最低 deployment target 固定为 15.0；Linux / WSL 交叉构建不能充当发布证据。Windows 构建必须在 CPython 3.14 x64 上运行，并按 manifest 下载和校验官方 CPython 3.14.11 embeddable x64 runtime。

**Payload 所有权。** Linux 产物是 shell stub 与压缩 payload 组成的单文件 `.sh` 安装器，macOS 产物是 `.tar.gz` bundle；两者都把项目和依赖安装进 `runtime/site-packages`，预编译 bytecode，并写入私有 launcher 与 paper-fetch 命令启动器。`bin/` 不包含通用 `python` wrapper，payload 不携带源码树或 wheelhouse。离线构建只从 repo-local 可重定位 runtime 暂存 Ghostscript/libvips；macOS 还会实体化 texmath、收集非系统动态库、重写 Mach-O install name 并执行 ad-hoc codesign。Windows 把 Python 包安装进 `runtime/Lib/site-packages`，Inno Setup 安装器只包含 embedded runtime、命令启动器、静态 skill、formula tools、image-tools、installer manifest、Windows helper 和离线元数据；安装后不携带顶层 `src/`、`tests/`、`.github/`、`wheelhouse/`、`dist/` 或 `pyproject.toml`。

**Evidence 所有权。** GitHub Actions 中 POSIX builder 使用 `.venv/bin/python`，Windows builder 使用 `.venv/Scripts/python.exe`，使 evidence generator 复用已锁定并安装 CycloneDX CLI 的开发环境；该控制解释器不进入目标 runtime。三个平台都从最终 staging 生成 `dependency-manifest.json`、经 CycloneDX 工具校验的 `paper-fetch-sbom.cdx.json` 和目标唯一的 `dist/paper-fetch-evidence-<target>.*` sidecar，盘点实际安装的 Python distribution、Node、Playwright 驱动、公式/图像/native 文件及 Windows embedded runtime digest。

**可选配置向导的原生验证。** 使用正式发行包，在目标平台分别验证全部跳过、各组件独立选择、
断网或取消、升级和卸载。macOS 覆盖 Homebrew 选择、quarantine 拒绝与 Solverr Chrome 本地启动；
Windows 覆盖凭据输入及实际 DACL、Ghostscript 安装/卸载与 UAC 取消、安装目录变更和注册冲突。
临时 payload、mock 或 Linux portable 检查不能替代对应平台的正式包验证。

图片工具真实转换与原生 Solverr Chrome 的验证入口见[测试说明](../tests/README.md)。

**Release 终验。** 操作顺序见 [发布前检查](#release-checklist)。构建、安装、证据与发布
必须对应同一不可变 source SHA，平台和验证器限制如下。

Unix 和 Windows 安装器从 `installer/manifest.json` 读取技能名称、受管标记和 `runtime.env_keys`。Unix 的 shell 配置、激活脚本和运行时共用这份变量清单。两端写入 `offline.env` 时排除指向配置文件自身的 `PAPER_FETCH_ENV_FILE`。Unix 卸载时若缺少 Python 或安装清单，仍可通过内置标记清理用户集成。

当前发布脚本统一使用 `TARGET_ARTIFACTS` 中的九个目标。`matrix --posix` 只输出 Linux 和 macOS 的八个目标，工作流先校验源码版本。Python 3.11 运行完整 unit，3.14 另跑六个边界测试文件，两者均验证 core/full wheel 安装。`matrix` 直接输出完整矩阵，`prepare-stable --version` 继续校验发布版本。

验证离线包：

```bash
scripts/verify-offline-package.sh dist/paper-fetch-skill-offline-linux-x86_64-cp311.sh
scripts/verify-offline-package.sh dist/paper-fetch-skill-offline-macos-arm64-cp311.tar.gz
```

上面的验证路径按实际构建出的 `cp311`、`cp312`、`cp313` 或 `cp314` 包名替换。

POSIX verifier 在临时 HOME 中检查解包、精确 checksum/inventory、runtime-only 布局、
CLI/skill、配置、公式与图片工具、升级和卸载。启用浏览器验证时，Linux x86_64 检查 Solverr Chrome 和 Byparr 的首次准备与缓存复用。macOS 额外验证 quarantine、原生
arm64 Mach-O 依赖闭包与签名、独立 Node 和 Playwright 驱动启动及 Zsh 集成；Linux/WSL 不替代这些证据。
这不等同于完全断网的浏览器启动验证。

Windows offline job 对最终 EXE 执行原生安装、CLI/doctor/provider status 与运行时 smoke，
再验证覆盖升级、用户内容保留、卸载完成与残留树。Inno/HKCU 和实际安装状态必须由
原生 Windows 提供证据。

Windows 原生 lifecycle gate 验证 cp314 全新安装，以及 Solverr Chrome 和 Byparr 的首次准备和缓存复用。随后校验并安装 v7.4.2 的 cp313 基线安装器，再升级至 cp314，核对用户配置、downloads、可选工具、独立 Node 路径和非受管内容保留，并继续验证 cp314 覆盖升级与卸载。基线 URL 和 SHA-256 固定在 `.github/workflows/offline.yml`；本地可通过 `scripts/verify-windows-installer-lifecycle.ps1 -PreviousSetupPath <已校验的旧安装器>` 复用同一验证。

只需要复核 Windows 安装器时，可手动触发 `Offline packages` workflow，并在运行记录中只重跑 Windows job。

### 手动安装

先把包安装到目标环境：

```bash
python3 -m pip install .
```

安装完成后，当前环境会提供这些命令：

## 2. 准备配置文件

默认主配置文件由 `platformdirs` 决定：

```text
Linux: ~/.config/paper-fetch/.env
macOS: ~/Library/Application Support/paper-fetch/.env
```

如果你需要 provider API key、自定义下载目录或自定义 `User-Agent`，Linux 可以先
这样准备：

```bash
mkdir -p ~/.config/paper-fetch
cp .env.example ~/.config/paper-fetch/.env
```

macOS 可以向
`~/Library/Application Support/paper-fetch/.env` 写入相同 dotenv 内容；
离线安装时只有显式传 `--user-config` 才会创建或合并该文件，
`--no-user-config` 是默认值。

Elsevier 官方 XML/API 与 API PDF 路线需要从 <https://dev.elsevier.com/> 申请并配置：

```bash
ELSEVIER_API_KEY="..."
```

补充说明：

- 运行时默认读取 `platformdirs` 解析出的用户配置目录下的 `.env`；常见 Linux/XDG 布局为 `~/.config/paper-fetch/.env`，macOS 布局为 `~/Library/Application Support/paper-fetch/.env`
- 仓库内的 `.env` 不会自动加载
- 配置覆盖优先级从高到低为：进程环境、调用方显式 `env_file`（CLI doctor 对应 `--env-file`）、`PAPER_FETCH_ENV_FILE` 指向的文件、platformdirs 用户配置、代码默认值。同一个文件同时由显式参数和环境变量指定时只读取一次，并按显式层报告。
- 如果要显式指定配置文件，请设置：

```bash
PAPER_FETCH_ENV_FILE=/path/to/.env
```

完整变量说明见 [`providers.md`](providers.md)。

## 3. 可选：安装公式后端

公式后端用于源 TeX 校验和 MathML 转换；缺失时主抓取链路仍可运行。

公式工具提供 MathJax 校验与本地字形；源 TeX 保真、转换及失败回退语义见
[提取规则](extraction-rules.md#rule-formula-latex-normalization)。

### 独立 Markdown 公式审阅

公式审阅使用显式指定的 LitRoot checkout 及其已安装依赖，从 `src/shared/markdown-math.mjs` 加载与阅读器相同的同步 MathJax 4.1.3 引擎、本地 SVG 字形和扩展，不访问 CDN：

```bash
node scripts/review_markdown_math.mjs --modules-root /path/to/LitRoot --output report.json paper.md
```

可传多个 Markdown 文件；省略 `--output` 时向 stdout 输出 JSON。报告顶层 `mathjax` 是引擎版本，`extensions` 列出预载扩展；每篇文档独立维护宏和诊断，保留公式计数、位置、源表达式、相对资产和定界符候选。`warnings` 保留为空数组；解析、编译或排版失败时每条公式只记录一次错误，退出码为 1，无错误时为 0。阅读器只在失败公式处显示源 TeX 和错误提示，其余正文继续渲染。

### 已安装环境

如果你已经 `pip install .`，推荐直接执行：

```bash
paper-fetch-install-formula-tools
```

### 当前仓库里的 repo-local 开发

如果你只是在当前仓库里开发：

```bash
./install-formula-tools.sh
```

补充说明：

- `paper-fetch-install-formula-tools` 会把工具装到用户数据目录，更适合部署环境
- `./install-formula-tools.sh` 会把工具装到当前仓库的 `./.formula-tools/`
- 如果只想安装公式工具但跳过 Node fallback，可给仓库脚本加 `--no-node`
- 运行时可用 `PAPER_FETCH_FORMULA_TOOLS_DIR` 覆盖公式工具查找目录；默认会考虑 repo-local `.formula-tools` 和用户数据目录下的 `formula-tools`
- `src/paper_fetch/resources/formula/package.json` / `package-lock.json` 是公式 Node 依赖的唯一 manifest 与 lockfile；直接依赖包括 `mathml-to-latex` 和固定 4.1.3 的 MathJax／字体包。安装器检查完整 Node 依赖，离线构建执行转换及 bbm/textcomp 排版 smoke test。

### 可选图片转换后端

AMS 页面 `Download Figure` 常提供 EPS 或 TIFF 源图；运行时会优先保存这些源图，并用 Ghostscript/libvips 转成 PNG 供 Markdown 本地图片使用。缺少后端时，资产下载会继续尝试网页 full-size JPG/PNG 候选。

已安装环境推荐执行：

```bash
paper-fetch-install-image-tools
```

当前仓库 repo-local 开发可执行：

```bash
./install-image-tools.sh
```

补充说明：

- `paper-fetch-install-image-tools` 会把可用工具装到用户数据目录，更适合部署环境
- `./install-image-tools.sh` 会把工具装到当前仓库的 `./.image-tools/`
- 运行时可用 `PAPER_FETCH_IMAGE_TOOLS_DIR` 覆盖图片工具查找目录；默认会考虑 repo-local `.image-tools` 和用户数据目录下的 `image-tools`
- `PAPER_FETCH_GHOSTSCRIPT_BIN` 可显式指定 Ghostscript 可执行文件；`PAPER_FETCH_VIPS_BIN` 可显式指定 libvips `vips` 可执行文件
- `PAPER_FETCH_EPS_DPI` 控制 EPS 转 PNG 的 Ghostscript 输出 DPI，默认 `600`
- `PAPER_FETCH_IMAGE_TOOL_TIMEOUT_SECONDS` 控制 Ghostscript/libvips 探测与转换子进程超时，默认 `120`
- 运行时会按相关 env、目录和候选文件指纹缓存 Ghostscript/libvips 候选与 `--version` 探测结果；批量下载多张 EPS/TIFF 源图时不会为每张图重复探测同一工具

### 静态诊断与 live 边界

安装或修改配置后，可以先运行无网络诊断：

```bash
paper-fetch doctor --json
paper-fetch doctor --provider elsevier --detail full --json
paper-fetch doctor --group browser --detail compact
```

`doctor` 提供静态诊断：检查 provider 配置、配置来源、所选后端的 Python 依赖、引擎缓存和 Ghostscript/libvips，但不启动浏览器、不请求出版社页面，也不自动安装依赖。配置部分只输出变量名、来源层和是否存在，不输出 token、cookie、endpoint、文件路径或其它值；可保存 JSON 供部署排查。

`full` 保留 provider checks 和本地能力；`compact` 只保留路由所需的状态、关键 reason 与建议动作。

离线 manifest 记录项目版本、source SHA、目标平台与 ABI，并以 skill bundle schema 2
记录完整文件列表、逐文件 SHA-256 与内容摘要。安装器在复制前后校验安装根与三个
宿主 skill，缺失、多余、链接或摘要不符均无法通过完整性验收。

Codex 用户级 skill 安装到 `~/.agents/skills/paper-fetch-skill`，项目级安装到项目 `.agents/skills/paper-fetch-skill`；Windows 用户级对应 `%USERPROFILE%\.agents\skills\paper-fetch-skill`。安装目录遵循 [OpenAI skill 指导](https://learn.chatgpt.com/docs/build-skills)，不由 `CODEX_HOME` 决定。安装和卸载仅处理当前 skill 路径，user/project scope 不互相清理。离线安装器仅处理其既有用户 scope。

源码安装或升级后可运行 `./scripts/install-codex-skill.sh --check` 检查 Codex user scope，或加 `--project --check` 检查仓库 `.agents/skills/paper-fetch-skill`。该模式严格只读，不安装包、不复制/建目录、不写配置/日志；`0` 表示精确同步，`1` 表示缺失或漂移，`2` 表示参数用法冲突。离线安装器会在复制前后及三个宿主目标上 fail closed 验证 Skill，完成后重启 Codex、Claude Code 和 Antigravity 使宿主重新扫描已验证的 skill。

运行 `paper-fetch doctor` 排查本地配置，运行 `paper-fetch browser-preflight` 检查站点访问。需要登录或人工验证时运行 `paper-fetch auth <provider>`。live 步骤会访问网络，并复用[原生 profile](browser-backends.md)，与 auth、fetch 共用持久目录。preflight 入口共用 HTML 核心，均在实际启动前自动准备 managed runtime，不运行 PDF fallback 或自动 auth。静态 `ready` 只表示本地能力可用。站点访问由实际请求验收。

### CI / GitHub Actions

| 入口 | 验证与产物 |
| --- | --- |
| `ci.yml` → `verify.yml` | 锁文件新鲜度、全 extras 漏洞审计、Ruff/mypy/版本、完整 unit/integration、Python 3.11/3.14 的 core/full 安装、原生 macOS 15 / CPython 3.14 gate |
| `package.yml` | 同一不可变 SHA 的 wheel/sdist exact archive 检查，以及各自在独立环境中的 CLI/import/resource/skill smoke |
| `offline.yml` | Linux x86_64 和 macOS arm64 的 CPython 3.11–3.14、Windows x86_64 CPython 3.14；原生 build/install/upgrade/uninstall 验证 |
| `release.yml` | 与项目版本一致的 `v*` tag 或明确手动发布；按版本冻结发布目标依赖、构建并核验 staging manifest/SBOM/evidence，再发布对应的安装包及 `SHA256SUMS` |

[v8.0.0 Release](https://github.com/Dictation354/paper-fetch-skill/releases/tag/v8.0.0) 提供九个离线安装包，覆盖 Linux x86_64 和 macOS 15+ Apple Silicon 的 CPython 3.11–3.14，以及 Windows x86_64 的 CPython 3.14。四个 macOS 安装包从同一 v8.0.0 标签提交原生构建并补发，Release 的 `SHA256SUMS` 覆盖全部九个安装包。

Release 不运行或等待普通 CI。wheel、sdist、merged dependency manifest、SBOM 和
sidecar evidence 只用于构建期验证，不进入稳定版公开下载集合；资产集合由 workflow、
installer manifest 和 `prepare_release_assets.py` 维护，拒绝缺失、多余和 basename collision。
中文 Release Notes 只取 `CHANGELOG_CN.md` 对应版本章节。

普通 CI 使用 `uv.lock` 和共享 setup action；Dependabot 是兼容依赖更新入口。
发布解析工具范围为 `pip>=26.1.2,<27`、`packaging>=26.2,<27`。第三方 actions 固定
完整 SHA；artifact 上传和 attestation/publication 前必须通过各步骤指定凭据的
`scan_artifacts_for_secrets.py` 扫描，覆盖 raw/URL-encoded 值，只报告变量名和路径。

Live publisher 和完整 golden 仅在本地显式执行。普通 unit/integration/golden
沿用 pytest 并行配置；只有 live 或依赖共享外部状态的检查按其契约串行。
Linux/WSL 先用项目 Python 执行 `scripts/validate_macos_adaptation.py`，再执行
`scripts/test-macos-contract.sh`；Windows 对应 `.ps1`。`/mnt/*` 仅可作静态验证，
Mach-O、Zsh、xattr、Gatekeeper 与原生安装须由相应平台提供证据。

Integration CI 使用现有公式安装器准备 texmath 与 Node 后端，再运行真实进程契约测试。
CI setup、工具链版本和重试细节分别以 `.github/actions/`、workflow 与安装脚本为准。

<a id="release-checklist"></a>
### 发布前检查

1. 在 `pyproject.toml` 定稿版本，更新中英文 changelog。运行
   `uv lock`、`.venv/bin/python scripts/sync_version.py --write` 和 `--check`；提取语义变化时
   更新现有 extraction revision，并验证缓存修订号检查，保留 fixture 的采集记录。
2. 对候选运行 `scripts/dev-preflight.sh --with-golden`，覆盖完整并行 unit、integration、
   golden、格式、lint、mypy 和版本同步；另执行 `uv lock --check` 与锁定依赖审计。
3. `uv build` 后用 `scripts/verify_python_distribution.py --wheel ... --sdist ...`
   检查归档；分别安装 wheel/sdist，验证 core/full、CLI 版本、CLI、资源和 skill。
4. 把已验证内容固定到一个提交。候选分支可手动运行现有 `ci.yml`、`offline.yml`，
   完成上表原生门禁；这两个 workflow 不发布稳定 Release。候选准备提交使用 `[skip ci]`，
   需要这些远端验证时显式执行 workflow。修复后必须以新的同一 SHA 重新验证受影响产物。
5. 仅在发布操作已获授权、前置验证通过后创建 `v<version>`。`release.yml` 将 lightweight
   或 annotated tag peel 到完整 SHA，构建/attestation/最终 checkout/发布全部使用该 SHA，
   发布前再次确认远端 tag 未移动。候选验证成功本身不等于已公开发布。

平台安装验证的具体安全边界见 [离线包](#离线包)；Windows 必须验证最终 EXE 的
覆盖升级、用户内容保留及卸载残留树，包含 macOS 安装包的版本必须验证四个 ABI 的原生 tarball。

本地清理构建、测试缓存和 rollout 日志时可以用：

```bash
scripts/clean-local-artifacts.sh --dry-run
scripts/clean-local-artifacts.sh --days 7
```

默认会清理 `src/`、`tests/` 和 `scripts/` 下的 `__pycache__/`。清理历史抓取结果需显式传入目录，例如 `scripts/clean-local-artifacts.sh .paper-fetch-runs`。该脚本只删除 `git check-ignore` 确认为 ignored 的目标；未被 `.gitignore` 覆盖的路径会跳过。

## 4. Provider 接入入口与本地运行时

provider 路由、付费墙终态、browser readiness、PDF 恢复与环境变量统一见
[providers.md](providers.md)。静态 `ready` 仅证明本地能力，不能代替真实获取验收。
浏览器 runtime、显式准备和人工认证命令见 [browser-backends.md](browser-backends.md)。

安装器和离线包不会内置浏览器 binary；首次 browser launch 保留 managed
runtime 自动准备机制。进入受限网络前需显式预置并验证。Ghostscript/libvips 的原生
依赖和 macOS 验证范围见 [macOS 适配说明](#macos-适配与证据边界)。

## 5. 安装 Skill

```bash
./scripts/install-codex-skill.sh
./scripts/install-claude-skill.sh
./scripts/install-antigravity-skill.sh
```

支持 `--project`/`--user`、`--uninstall` 与只读 `--check`。Skill 使用 CLI JSON 文件回执后读取本地正文；无需常驻进程。安装、升级及卸载仅管理当前版本的静态 Skill 目录，保留其他服务和用户数据；`--check` 严格只读。

## 8. 更新方式

官方 release 包运行 `paper-fetch update`，具体行为见“离线包”小节。源码或 pip 安装环境运行该命令时只提示原有更新命令，返回 `1`。源码或在线安装的更新方式如下。

更新当前仓库版本时，进入原来的 Python 环境后重新安装即可：

```bash
python3 -m pip install --upgrade .
```

如果你还在使用 Codex、Claude Code 或 Antigravity，推荐顺手重跑对应安装脚本同步静态 skill：

## 9. 最小验证步骤

需要验证实际获取时可运行（会访问网络）：

```bash
paper-fetch fetch --query "10.1186/1471-2105-11-421"
```

CLI 默认采用 `temporary_read`，将完整 Markdown、逐篇 manifest、章节与图片索引保存到独立临时目录，并向 stdout 输出一行 JSON 回执；指定 `--output -` 显式导出正文到终端，指定 `--output-dir` 将主输出与结果快照写入该目录。完整输出、artifact、资产下载和错误码语义见 [`cli.md`](cli.md)。

源码 checkout 使用锁定的开发与完整依赖，再运行本地门禁：

```bash
scripts/dev-bootstrap.sh
bash scripts/dev-preflight.sh
```

源码检查使用上述项目环境。
preflight 默认使用 `.venv/bin/python`，可通过
`PYTHON_BIN=/path/to/python` 显式选择已准备好的解释器。它检查格式、lint、完整生产包
mypy、版本一致性及完整 unit＋integration。`--fast` / `--skip-integration` 跳过
integration，`--skip-typecheck` 跳过 mypy。发布前使用 `--with-golden`，它与
`--fast` / `--skip-integration` 互斥。

独立测试命令、默认并行配置和证据分层统一见 [测试说明](../tests/README.md)，
CI 平台门禁见 [CI / GitHub Actions](#ci--github-actions)，发布终验见
[发布前检查](#release-checklist)。live 检查只在本地显式执行。

出版社 live 入口及其网络、凭据和结果保存约定见[测试说明](../tests/README.md)。

## 相关文档

- [`../README.md`](../README.md)
- [`docs/README.md`](README.md)
- [`providers.md`](providers.md)
- [`architecture/overview.md`](architecture/overview.md)

## macOS 适配与证据边界

macOS 的机器合同见 [`macos-adaptation-contract.toml`](macos-adaptation-contract.toml)。它只记录长期支持矩阵、安全不变量和原生证据要求；全平台 release 事实继续由 workflow、installer manifest 与 release asset owner 维护。

### 支持范围

- 在线安装遵循 `pyproject.toml` 的 Python 版本范围。
- 离线安装包只面向 Apple Silicon；具体 CPython 矩阵和 runner 由 `.github/workflows/offline.yml` 定义。
- 安装包命名来自 `installer/manifest.json`，公开资产集合由 `scripts/prepare_release_assets.py` 定义。macOS 合同不复制全平台资产数量或依赖清单。
- 稳定发布的源码、离线构建与依赖快照验证工具来自同一个已验证 commit SHA，不支持跨 revision tooling overlay。

### 安全不变量

macOS 使用统一的 Solverr Chrome。准备阶段可能下载源码、Chrome 和 ChromeDriver，失败保留核心安装，见[浏览器安装与准备](#浏览器安装与准备)。

### 证据等级

- `scripts/validate_macos_adaptation.py` 从项目元数据、workflow、installer manifest 和 release asset owner 读取当前事实并校验合同。
- Windows 与 Linux/WSL contract 入口只提供本地静态和纯 Python 预检查，不属于 CI 平台证据，也不证明 Mach-O、codesign、quarantine、文件模式、大小写或原生浏览器 bundle。
- `.github/workflows/verify.yml` 的原生 macOS gate 提供 CPython 3.14 与浏览器 bundle 证据；`.github/workflows/offline.yml` 覆盖发布矩阵。静态校验检查 POSIX 任务是否接收仅排除 Windows 的发布矩阵，并核对矩阵生成、输出与任务之间的连接。

本地修改涉及上述边界时，先运行 `python scripts/validate_macos_adaptation.py`，再在当前平台运行对应 contract 入口。原生发布证据只能由 macOS runner 提供。

Codex skill 的 `.agents/skills` 当前路径安装与卸载同样适用于 macOS；Linux portable 验证不替代原生 macOS 安装证据。

macOS 出版社状态使用原生持久目录；升级保留状态与现有路径覆盖。备份应在浏览器
关闭后执行，若 Solverr Chrome 占用目录，先正常关闭浏览器，不删除原生锁。状态导入、认证重放和
缓存摘要见[浏览器生命周期](browser-backends.md#生命周期)，机器合同仍由
`macos-adaptation-contract.toml` 维护。

### 统一浏览器准备

macOS 的浏览器预置与重试使用[浏览器安装与准备](#浏览器安装与准备)的统一入口；
浏览器运行时与安装缓存的边界见[Solverr Chrome](browser-backends.md#solverr-chrome)。

### Solverr 私有服务依赖

发布流程按完整哈希锁在独立的 `solverr-wheels` 目录中准备服务依赖。快照校验通过后，构建任务通过 `PAPER_FETCH_FROZEN_SOLVERR_WHEELS` 将该目录传给 `scripts/bundle_solverr_dependencies.py`。未使用快照的本地构建仍按锁下载和构建。两种路径均安装到包内 `paper_fetch/_solverr_dependencies/`。运行时优先检查该目录，避免覆盖 AMS 依赖。依赖快照 schema 2 的 `solverr_dependencies` 与主环境分开校验，其版本和 wheel 哈希参与依赖集合摘要。服务仍按需准备已校验的上游源码、Chrome/ChromeDriver 和受支持平台的 Stealth 浏览器；完全离线使用须预置相应浏览器缓存。
