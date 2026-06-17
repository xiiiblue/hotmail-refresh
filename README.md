# Hotmail OAuth2 Token Auto-Refresher

用于批量刷新Hotmail/Outlook账号OAuth2令牌的自动化工具。它优先使用RefreshToken通过API快速刷新；当RefreshToken失效时，可通过Playwright启动浏览器完成交互式登录、辅助邮箱验证码验证，并在授权跳转过程中捕获OAuth授权码后换取新Token。

> 仅用于你拥有或已获授权管理的账号。公开仓库不应包含任何账号、密码、RefreshToken、验证码、截图或本地配置。

---

## 功能概览

- **API快速刷新**：`refresh.py` 在RefreshToken仍有效时直接调用微软OAuth端点刷新Token。
- **浏览器交互式刷新**：`automate_login.py` 处理RefreshToken失效后的登录、辅助邮箱验证、授权码捕获和Token置换。
- **辅助邮箱验证码轮询**：通过IMAP连接辅助邮箱，轮询并解析微软发送的6/7位验证码。
- **授权码瞬时捕获**：监听Playwright的 `request` 和 `framenavigated` 事件，捕获跳转到 `nativeclient` 时出现的 `code` 参数。
- **新版验证页面兼容**：支持新版 `Send a code`、`proof-confirmation-email-input`、`codeEntry-0` 到 `codeEntry-5`，并保留旧版 `iProofEmail`/`iOtcon` 回退。
- **批量容错**：单个账号失败不会终止批量流程；失败账号会写入失败文件，并尽量保存现场截图。
- **JSON配置化**：数据路径、IMAP、OAuth端点、浏览器参数和主要等待/轮询参数可通过配置文件调整。

---

## 环境要求

- Python 3.8+
- Playwright
- Playwright Chromium浏览器

安装依赖：

```bash
pip install playwright
playwright install chromium
```

`imaplib`、`email`、`urllib` 等为Python标准库，不需要额外安装。

---

## 快速开始

### 1. 准备账号数据

在项目根目录创建 `data/accounts.txt`。每行一个账号，格式为：

```text
邮箱----密码----ClientID----RefreshToken----辅助邮箱----辅助邮箱密码
```

示例中不要使用真实数据提交到Git。`data/` 下的账号、结果和截图文件已被忽略。

### 2. 先尝试API快速刷新

RefreshToken仍有效时，优先使用：

```bash
python refresh.py
```

默认读取 `data/accounts.txt`，成功结果写入 `data/accounts_refreshed.txt`，失败结果写入 `data/accounts_failed.txt`。

### 3. RefreshToken失效后使用浏览器流程

当API返回 `invalid_grant` 或RefreshToken无法刷新时，使用：

```bash
python automate_login.py
```

脚本会启动无头Chromium，尝试完成微软登录、辅助邮箱验证和授权码捕获。失败时会把失败账号写入 `data/accounts_failed.txt`，并在配置的调试目录中保存错误截图。

---

## 配置文件

脚本默认读取 `config.json`。如果文件不存在，会使用 `config.py` 内置默认值，默认行为仍是读取 `data/accounts.txt`。

公开仓库只提交 `config.example.json`。本地使用时复制一份：

```bash
cp config.example.json config.json
```

也可以通过命令行指定配置文件：

```bash
python refresh.py --config config.local.json
python automate_login.py --config config.local.json
```

可配置内容包括：

- `data`：输入文件、成功文件、失败文件、调试输出目录
- `imap`：主机、端口、SSL、连接超时、轮询次数、轮询间隔
- `oauth`：授权端点、Token端点、redirect_uri、scope
- `browser`：headless模式、user_agent
- `waits`：主要页面等待、验证码等待和授权码轮询参数

不要把账号、密码、RefreshToken、辅助邮箱密码写入 `config.json` 或 `config.example.json`。这些敏感数据只应放在被Git忽略的账号数据文件中。

---

## 文件结构

```text
.
├── automate_login.py      # 浏览器交互式登录与Token刷新
├── refresh.py             # API快速Token刷新
├── config.py              # 默认配置、JSON加载和参数合并
├── config.example.json    # 可提交的配置模板
├── data/.gitignore        # 忽略data目录内的敏感运行数据
└── AGENTS.md              # 项目交接与Agent维护说明
```

---

## 安全与公开前检查

设为public前建议确认：

```bash
git status --short
git log --oneline --all
git check-ignore -v config.json data/accounts.txt data/accounts_refreshed.txt data/accounts_failed.txt data/error_test.png
```

同时用你确认曾使用过的真实邮箱、Token片段、密码片段或辅助邮箱域名扫描历史：

```bash
git grep -n -I -F "替换成真实敏感片段" $(git rev-list --all)
```

必须满足：

- `config.json` 被忽略，且未提交
- `data/accounts.txt`、刷新结果、失败结果和截图被忽略，且未提交
- Git历史中没有真实邮箱、密码、RefreshToken、辅助邮箱密码或截图
- 如果历史曾经暴露过凭据，应先轮换凭据并重建干净历史

---

## 故障排查

- **未检测到账号文件**：确认 `data/accounts.txt` 存在，或检查配置文件中的 `data.input_file`。
- **Playwright缺失**：运行 `pip install playwright` 和 `playwright install chromium`。
- **收不到验证码**：检查 `imap.host`、`imap.port`、辅助邮箱账号密码和服务器SSL设置。
- **被微软限流**：遇到 `ppsecure/post.srf` 或TooManyRequests时，建议冷却约5分钟后重试失败账号。
- **授权码未捕获**：保留 `nativeclient` 事件监听逻辑，查看调试截图和失败文件中的最终URL。

---

## 维护约定

- 不要提交真实账号数据、私有配置、运行结果或截图。
- 不要移除WebAuthn禁用脚本和 `nativeclient` 事件监听，它们是浏览器流程稳定性的关键。
- 新增配置项时同步更新 `config.py`、`config.example.json`、README和AGENTS。
