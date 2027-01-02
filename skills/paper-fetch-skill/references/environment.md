# 配置与权限

默认环境文件为 `~/.config/paper-fetch/.env`，`PAPER_FETCH_ENV_FILE` 可指定现有配置。`paper-fetch doctor` 提供静态诊断，`paper-fetch browser-preflight` 实际启动浏览器。

Linux 和 Windows x86_64 上的 AMS 使用 Byparr，其余浏览器路线使用 Solverr Chrome。相同实际 profile 的浏览器任务共用可取消队列。页面预算自取得使用权起计算。

`paper-fetch auth PROVIDER` 提供人工认证。凭据、验证码和付费内容受授权会话的访问权限限制。AMS 正文可使用现有 profile，交互认证后可重试一次。非交互或 `--control-stdin` 遇到认证要求时返回 `auth_required`。AMS 独立附件及定向补图要求通过验证的 profile。

Solverr 使用各出版社独立的 `solverr/` 持久目录。首次使用需要准备 Solverr 1.11.0、Chrome for Testing 和 ChromeDriver 159.0.8154.112。离线时预置同平台的完整缓存，可用 `PLAYWRIGHT_BROWSERS_PATH` 指定位置。`PAPER_FETCH_BROWSER_BINARY_PATH` 与 `PAPER_FETCH_BROWSER_DRIVER_PATH` 可指定版本匹配的浏览器和驱动。缺少兼容组件时报告配置失败。
