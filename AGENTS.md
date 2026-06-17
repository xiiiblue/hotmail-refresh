# Hotmail 令牌自动刷新开发者交接与 AI Agent 指南

欢迎，Agent！本指南旨在帮助你快速理解项目结构、关键的安全绕过机制，以及 **Hotmail OAuth2 令牌批量刷新器** 的核心设计规范，以便你能够迅速接手本项目的开发和维护。

---

## 🎯 项目概述与核心使命
本项目用于自动化处理 Hotmail/Outlook 账号的交互式 OAuth2 登录与令牌刷新流程。当账号的 Refresh Token 失效（返回 `invalid_grant`）时，必须通过微软的交互式浏览器登录进行重新授权。

我们的目标是**在无头（Headless）浏览器模式下静默、批量处理**这些账号，通过绕过 Windows Hello 强认证弹窗、自动通过辅助邮箱查收验证码，并实时捕捉重定向过程中的 OAuth `code` 授权码来完成置换。

---

## 📂 项目结构与代码入口

- **`@c:/Users/bluexiii/Documents/code/workspace/hotmail-refresh/automate_login.py`**：
  浏览器自动化模拟登录与刷新核心入口。
  - 读取 `data/accounts.txt` 批量账号。
  - 为每个账号启动 Playwright 执行模拟登录、邮箱双重验证、授权捕获。
  - 刷新成功自动生成 `data/accounts_refreshed.txt`；失败则输出 `data/accounts_failed.txt` 并保存对应的报错现场截图。
- **`@c:/Users/bluexiii/Documents/code/workspace/hotmail-refresh/refresh.py`**：
  基于纯 API（不启动浏览器）的快速 Token 刷新脚本，用于在 Refresh Token 未过期时进行常规刷新。
- **`@c:/Users/bluexiii/Documents/code/workspace/hotmail-refresh/config.py`**：
  共享配置加载模块。`automate_login.py` 和 `refresh.py` 均通过它读取内置默认值、`config.json` 或 `--config` 指定的 JSON 配置文件。
- **`@c:/Users/bluexiii/Documents/code/workspace/hotmail-refresh/config.example.json`**：
  可提交的配置模板，只允许包含路径、IMAP、OAuth、浏览器和等待参数，不允许放真实账号、密码、RefreshToken 或辅助邮箱密码。
- **`@c:/Users/bluexiii/Documents/code/workspace/hotmail-refresh/data/accounts.txt`**：*(已加入 Git 忽略)*
  批量待处理账号列表。每行格式为：
  `邮箱----密码----ClientID----RefreshToken----辅助邮箱----辅助邮箱密码`

---

## ⚙️ 配置文件规范
- 默认读取 `config.json`，也支持通过 `--config path/to/config.json` 指定配置文件。配置文件不存在时必须回退到 `config.py` 中的内置默认值，保持现有 `data/accounts.txt` 流程可用。
- `config.json` 是本地私有配置，必须被 `.gitignore` 忽略；`config.example.json` 可提交，但只能包含示例运行参数。
- 账号、密码、RefreshToken、辅助邮箱密码等敏感数据只能放在被忽略的账号数据文件中，不要写入任何配置模板、README 或 AGENTS。
- 可配置项包括数据文件路径、调试输出目录、IMAP 主机/端口/SSL/超时/轮询节奏、OAuth 端点和 scope、浏览器 headless/user-agent，以及主要等待和重定向 code 轮询参数。
- 不要把 `delete window.PublicKeyCredential;`、`nativeclient` 事件监听、新旧微软验证页面选择器做成可关闭配置；这些是已验证的稳定性和绕过机制。

---

## 🛡️ 核心绕过技术与微软交互规范 (请仔细阅读！)

作为接手本项目的 AI Agent，在修改或扩展代码时，必须严格遵守以下四大经过实战验证的绕过与集成机制：

### 1. 绕过 FIDO / WebAuthn 强认证系统
在登录过程中，微软的前端脚本会强行调用浏览器的凭据 API（拉起 Windows Hello PIN码、指纹或面容识别提示），这在后台/无头浏览器运行中会导致死锁。
- **绕过方案**：我们必须在浏览器上下文初始化时，注入 JS 脚本删除 WebAuthn 相关的 API，强迫微软前端脚本优雅降级至标准的密码和辅助邮箱验证：
  ```python
  page.add_init_script("delete window.PublicKeyCredential;")
  ```
  *绝对不要修改或删除此脚本注入。*

### 2. `/common/wrongplace` 重定向瞬时捕获
当微软成功完成授权跳转时，会重定向至：
`https://login.microsoftonline.com/common/oauth2/nativeclient?code=M.C539...`
然而，微软的服务器端代码会在几毫秒内将 `nativeclient` 强行 302 重定向到 `/common/wrongplace`（一个提示“reached the wrong page”的报错页面），以此干扰自动化脚本捕获授权码。
- **绕过方案**：如果依赖传统的 `time.sleep` 后检测 `page.url` 必将失败（因为此时页面已跳转至 wrongplace）。我们必须**通过监听 Chromium 底层的网络请求和导航帧事件**，实现微秒级瞬时捕获：
  ```python
  captured_urls = []
  def on_request(request):
      if "nativeclient" in request.url and "code=" in request.url:
          captured_urls.append(request.url)
  page.on("request", on_request)
  ```
  该事件驱动模型能确保在重定向飞越过程中精准拦截授权码。请确保该监听始终处于启用状态。

### 3. 安全验证页面与辅助邮箱验证码自动提取
微软近期更新了验证页面 UI，当前的完整交互流程为：

**新版流程（2025 年起）**：
1. 在 `oauth20_authorize.srf` 页面，检测并点击 **"Send a code"** 按钮（通过 `get_by_role("button", name=re.compile("Send a code"))`）。
2. 页面跳转至 **"Verify your email"** 确认页，输入框 ID 为 `#proof-confirmation-email-input`。填入完整的 `recovery_email`。
3. 点击 **"Send code"** 按钮触发验证码发送。
4. 验证码输入页面使用 **6 个独立的 `codeEntry` 输入框**（`#codeEntry-0` 到 `#codeEntry-5`），需要逐位填入 6 位验证码，填完后自动提交。

**旧版流程（作为兼容回退）**：
- 辅助邮箱输入框 ID 为 `#iProofEmail`，下一步按钮为 `#iSelectProofAction`。
- 验证码单输入框 ID 为 `#iOtcon`，提交按钮为 `#iEnterOTCAction`。

代码中的 `handle_send_code_flow()` 和 `handle_otc_page()` 函数已同时支持新旧两套选择器，会自动检测并切换。

**动态验证码收取**：本项目的辅助邮箱（如 `hotday.top`）托管在自定义域名服务器上。我们需要通过 `mail.hotday.top:993` 安全建立 SSL IMAP 链接，实时轮询、解码并正则解析出微软发送的最新验证代码。

### 4. `ppsecure/post.srf` 限流页面处理
当同一 IP 在短时间内对同一账号发起多次登录尝试时，微软会返回 `ppsecure/post.srf` 页面，内容为 **"Too Many Requests"**（HTTP 429 限流）。
- **应对方案**：等待约 **5 分钟**冷却后重试。微软通常会记住之前的验证状态，重试时直接预授权放行，无需再次走完整验证流程。
- 在批量运行中，如遇某账号限流失败，应先继续处理后续账号，最后再单独重试失败账号。

---

## ⚠️ 批量运行的高鲁棒性与异常隔离规范

为保证工业级批量流转稳定性，后续开发必须遵循以下红线：
1. **绝对不要因为单号失败终止批量流程**：在 `main()` 批量循环中，必须对单个账号的 `auto_login_and_refresh` 调用包裹在 `try...except` 中，并将失败写进 `data/accounts_failed.txt`，自动跳转处理下一个账号。
2. **失败自动截图保存现场**：任何超时或交互异常被捕获时，在关闭浏览器前必须对当前页面截图：
   ```python
   safe_email = re.sub(r'[^a-zA-Z0-9]', '_', email_addr)
   page.screenshot(path=f"data/error_{safe_email}.png")
   ```
3. **防止控制台编码崩溃**：在 Windows 中文控制台下（默认 GBK 编码），**绝对不要使用无法在 GBK 下正常显示的特殊字符或 emoji（如 🎉）**，否则会触发 Python 控制台的 `UnicodeEncodeError` 报错。

---

## 🔄 Git 与敏感数据安全红线
- **数据隐私警报**：**绝对不可 commit 并推送 `data/` 子目录下的 `accounts.txt`、`accounts_refreshed.txt`、`accounts_failed.txt` 以及任何带有 `error_*.png` 后缀的截图文件**。这些均已通过 `data/.gitignore` 与根目录 `.gitignore` 规则进行安全忽略，请严格遵守！
- 远程 GitHub 仓库已设置为**私有库**：`https://github.com/xiiiblue/hotmail-refresh`。请确保其私有性。

---

## 🛠️ 后续功能拓展方向
如果你（接手的 AI Agent）需要为此项目增加新功能，可以从以下方向入手：
- **高并发并发提速**：引入 Python 多线程或 `asyncio` 异步模型，将 Playwright 切换为异步 API（`async_playwright`），实现多账号并行登录。但需要对 IMAP 轮询提取进行线程级隔离，避免多账号交叉读取错误的验证码。
- **支持更多辅助邮箱后缀**：如果后续引入其他自定义域名的辅助邮箱，需要设计动态解析 MX 记录和自动寻址 IMAP 端点的模块，取代目前写死的 `mail.hotday.top`。
