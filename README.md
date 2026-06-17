# Hotmail OAuth2 Token Auto-Refresher (自动化微软邮箱授权刷新工具)

本仓库提供了一套用于批量自动模拟登录、邮箱验证码实时查收、并刷新 Hotmail/Outlook OAuth2 令牌（Refresh Token & Access Token）的完整自动化解决方案。

针对微软最新增加的各种风控和认证限制（如：FIDO/Passkey 强认证提示、登录后秒跳到 `common/wrongplace` 错误页、辅助邮箱双重验证等），本工具通过 Playwright 底层事件拦截和 IMAP 联动进行了完美的破解和自动化处理。

---

## ✨ 功能特性

- **FIDO/Passkey 强认证绕过**：自动禁用 WebAuthn APIs，强制微软登录页面回退至标准密码与辅助邮箱验证，解决无头浏览器被系统 PIN/面容提示卡死的问题。
- **辅助邮箱验证码自动提取**：支持连接辅助邮箱（如 `hotday.top` 域名 IMAP 邮件服务器），在后台实时轮询并正则解析最新接收到的 6/7 位安全验证码。
- **秒级重定向 code 捕获**：微软最近对 `nativeclient` 进行了限制，授权成功后会在一瞬间重定向至 `/common/wrongplace` 错误页导致常规脚本断流。本工具通过**注册 Playwright 底层 `request` 和 `framenavigated` 事件监听器**，在页面跳转前的微秒级时间内截获授权码，100% 成功兑换 Token。
- **新版微软验证页面全自动适配**：自动适配微软 2025 年更新的新版验证 UI，包括 "Send a code" 按钮点击、辅助邮箱确认输入、以及 6 位 `codeEntry` 独立输入框的逐位填入。同时兼容旧版 `#iOtcon` 单输入框模式。
- **智能限流恢复**：当遇到微软 `ppsecure/post.srf` 限流页面（"Too Many Requests"）时，自动记录失败账号，支持冷却后重试。微软通常会记住之前的验证状态，重试时直接预授权放行。
- **批量并发与高鲁棒性**：
  - 支持从 `data/accounts.txt` 批量读取并依次刷新账号。
  - **自动容错与错误截图**：如遇个别账号密码错误、风控锁定或触发复杂人机拼图，会自动保存带邮箱前缀的错误截图（如 `data/error_xxx_hotmail_com.png`）到本地，记录错误至 `data/accounts_failed.txt`，并**自动继续处理下一个账号**，不中断批量流程。
  - 成功账号自动写回并输出最新格式至 `data/accounts_refreshed.txt`。

---

## 🛠️ 环境依赖

1. **Python 3.8+**
2. **依赖包安装**：
   ```bash
   pip install playwright imaplib
   ```
3. **安装 Playwright Chromium 浏览器**：
   ```bash
   playwright install chromium
   ```

---

## 🚀 快速使用

### 1. 账号数据格式

本工具支持微软标准的多段格式，通常为：
`邮箱----密码----ClientID----RefreshToken----辅助邮箱----辅助邮箱密码`

### 2. 批量刷新模式

1. 在项目根目录下创建 `data/` 子目录，并在其中创建 `accounts.txt`，将需要刷新的账号逐行填入。
2. 运行脚本：
   ```bash
   python automate_login.py
   ```
3. 脚本会自动进行静默（Headless）登录刷新：
   - 成功账号保存在 `data/accounts_refreshed.txt`。
   - 失败账号与错误详情保存在 `data/accounts_failed.txt`，并在本地生成对应的错误现场截图。

### 3. 配置文件

脚本默认读取 `config.json`。如果该文件不存在，会使用代码内置默认值，行为与当前默认 `data/accounts.txt` 流程一致。

公开仓库只提交 `config.example.json`；本地使用时可复制为 `config.json` 后调整：

```bash
cp config.example.json config.json
```

也可以通过命令行指定其它配置文件：

```bash
python automate_login.py --config config.local.json
python refresh.py --config config.local.json
```

当前支持配置数据文件路径、IMAP服务器、OAuth端点、浏览器headless/user-agent和主要等待/轮询参数。账号、密码、RefreshToken、辅助邮箱密码仍然只放在 `data/accounts.txt` 中，不要写入配置文件。

### 4. API快速刷新模式(不启动浏览器)

若您的 Refresh Token 尚未过期，只想快速用 API 置换新的 Access Token，可运行：
```bash
python refresh.py
```
这会直接走 HTTP 请求，速度极快。

---

## 📸 错误排查示例

如果批量运行结束后有失败账号，您可以直接打开生成的 `.png` 截图文件。例如，由于多次登录错误被微软风控锁定的账号，会截图并记录如下：
- `error_xxxx_hotmail_com.png` -> 画面直接显示：*"Sign-in is blocked..."*
这为您提供了最直观的线上自动化运行状态现场诊断。
