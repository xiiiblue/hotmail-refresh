import urllib.request
import urllib.parse
import json
import re
import time
import imaplib
import email
import os
from email.header import decode_header

from config import ensure_data_dirs, load_config_from_args


def connect_imap(config):
    imap_config = config["imap"]
    host = imap_config["host"]
    port = imap_config["port"]
    timeout = imap_config["timeout_seconds"]
    if imap_config.get("ssl", True):
        return imaplib.IMAP4_SSL(host, port, timeout=timeout)
    return imaplib.IMAP4(host, port, timeout=timeout)


def debug_path(config, filename):
    return os.path.join(config["data"]["debug_dir"], filename)


def get_highest_mail_id(user, password, config):
    try:
        mail = connect_imap(config)
        mail.login(user, password)
        mail.select("INBOX")
        status, messages = mail.search(None, "ALL")
        if status == "OK" and messages[0].split():
            mail_ids = [int(x) for x in messages[0].split()]
            mail.logout()
            return max(mail_ids)
        mail.logout()
    except Exception as e:
        print(f"[IMAP] 获取初始最大邮件ID失败: {e}")
    return 0

def poll_for_new_code(user, password, initial_max_id, config):
    imap_config = config["imap"]
    print(
        f"[IMAP] 开始轮询新邮件 "
        f"(host: {imap_config['host']}:{imap_config['port']}, 当前最大ID: {initial_max_id})..."
    )
    
    for attempt in range(imap_config["poll_attempts"]):
        time.sleep(imap_config["poll_interval_seconds"])
        try:
            mail = connect_imap(config)
            mail.login(user, password)
            mail.select("INBOX")
            status, messages = mail.search(None, "ALL")
            if status == "OK" and messages[0].split():
                mail_ids = [int(x) for x in messages[0].split()]
                new_ids = [x for x in mail_ids if x > initial_max_id]
                
                if new_ids:
                    latest_new_id = max(new_ids)
                    print(f"[IMAP] 发现新邮件！Mail ID: {latest_new_id}")
                    
                    res, msg_data = mail.fetch(str(latest_new_id).encode(), "(RFC822)")
                    for response_part in msg_data:
                        if isinstance(response_part, tuple):
                            msg = email.message_from_bytes(response_part[1])
                            subject, encoding = decode_header(msg["Subject"])[0]
                            if isinstance(subject, bytes):
                                subject = subject.decode(encoding or "utf-8", errors="ignore")
                            print(f"[IMAP] 邮件主题: {subject}")
                            
                            # 获取邮件文本内容
                            body = ""
                            if msg.is_multipart():
                                for part in msg.walk():
                                    content_type = part.get_content_type()
                                    content_disposition = str(part.get("Content-Disposition"))
                                    if content_type == "text/plain" and "attachment" not in content_disposition:
                                        body = part.get_payload(decode=True).decode(part.get_content_charset() or "utf-8", errors="ignore")
                                        break
                                    elif content_type == "text/html" and "attachment" not in content_disposition:
                                        body = part.get_payload(decode=True).decode(part.get_content_charset() or "utf-8", errors="ignore")
                            else:
                                body = msg.get_payload(decode=True).decode(msg.get_content_charset() or "utf-8", errors="ignore")
                            
                            # 提取 6 或 7 位数字验证码
                            codes = re.findall(r'\b\d{6,7}\b', body)
                            if codes:
                                # 验证码通常是第一个或不等于一些固定多位数
                                # 微软的安全验证码一般是 6 位或 7 位
                                code = codes[0]
                                print(f"[IMAP] 成功提取微软验证码: {code}")
                                mail.logout()
                                return code
            mail.logout()
        except Exception as e:
            print(f"[IMAP] 轮询异常: {e}")
            
    print("[IMAP] 未能轮询到新验证码邮件。")
    return None

def exchange_code_for_tokens(client_id, code, config):
    print("\n[OAuth2] 正在向微软服务器兑换 Access Token 和 Refresh Token...")
    oauth_config = config["oauth"]
    
    data = {
        'client_id': client_id,
        'grant_type': 'authorization_code',
        'code': code,
        'redirect_uri': oauth_config["nativeclient_redirect_uri"],
        'scope': oauth_config["scope"]
    }
    
    encoded_data = urllib.parse.urlencode(data).encode('utf-8')
    req = urllib.request.Request(oauth_config["token_url"], data=encoded_data, method='POST')
    req.add_header('Content-Type', 'application/x-www-form-urlencoded')
    
    try:
        with urllib.request.urlopen(req) as response:
            res_body = response.read().decode('utf-8')
            return json.loads(res_body), None
    except urllib.error.HTTPError as e:
        error_body = e.read().decode('utf-8')
        try:
            return None, json.loads(error_body)
        except Exception:
            return None, f"HTTP Error {e.code}: {e.reason}\nBody: {error_body}"
    except Exception as e:
        return None, str(e)

def auto_login_and_refresh(account_line, config):
    from playwright.sync_api import sync_playwright

    parts = account_line.strip().split("----")
    if len(parts) < 6:
        print("错误: 账号格式不正确，缺少辅助邮箱或辅助密码信息！")
        return None, "格式不正确"
        
    email_addr = parts[0]
    password = parts[1]
    client_id = parts[2]
    recovery_email = parts[4]
    recovery_password = parts[5]
    
    print(f"\n==================================================")
    print(f"开始模拟登录账号: {email_addr}")
    print(f"辅助邮箱: {recovery_email}")
    
    # 获取初始的最大邮件ID
    initial_max_id = get_highest_mail_id(recovery_email, recovery_password, config)
    browser_config = config["browser"]
    oauth_config = config["oauth"]
    waits = config["waits"]
    
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=browser_config["headless"])
        context = browser.new_context(
            user_agent=browser_config["user_agent"]
        )
        page = context.new_page()
        page.add_init_script("delete window.PublicKeyCredential;")
        
        captured_urls = []
        
        # 实时拦截 nativeclient 的 URL（防止微软后续秒跳 wrongplace 导致检测不到）
        def on_request(request):
            url = request.url
            if "nativeclient" in url and "code=" in url:
                print(f"[Event] 拦截到请求 URL: {url}")
                captured_urls.append(url)
                
        def on_frame_navigated(frame):
            url = frame.url
            if "nativeclient" in url and "code=" in url:
                print(f"[Event] 拦截到框架跳转 URL: {url}")
                captured_urls.append(url)
                
        page.on("request", on_request)
        page.on("framenavigated", on_frame_navigated)
        
        try:
            # 授权链接
            auth_params = {
                "client_id": client_id,
                "response_type": "code",
                "redirect_uri": oauth_config["nativeclient_redirect_uri"],
                "scope": oauth_config["scope"],
            }
            auth_url = f"{oauth_config['authorize_url']}?{urllib.parse.urlencode(auth_params)}"
            
            print("[Browser] 正在打开授权页面...")
            page.goto(auth_url)
            page.wait_for_load_state("networkidle")
            
            # 输入账号
            print("[Browser] 输入邮箱...")
            page.locator('input[type="email"], input[name="loginfmt"]').fill(email_addr)
            page.keyboard.press("Enter")
            time.sleep(waits["after_email_submit_seconds"])
            
            # 输入密码
            print("[Browser] 输入密码...")
            page.locator('input[type="password"], input[name="passwd"]').fill(password)
            page.keyboard.press("Enter")
            time.sleep(waits["after_password_submit_seconds"])
            
            # ====== 辅助函数：在给定页面上检测并处理验证码 ======
            def handle_otc_page(pg, label=""):
                """在指定页面上检测 OTC 验证码输入框，若存在则自动填入并提交"""
                # 新版选择器: codeEntry-0~5 (6个独立输入框) + 旧版: iOtcon
                otc_selectors = (
                    '#codeEntry-0, input[id="codeEntry-0"], '
                    '#iOtcon, input[name="iOtcon"], input[name="otc"], input[id="iOtcon"], '
                    '#proof-confirmation-otp-input, input[name="otp"], input[id="otp"]'
                )
                otc_input = pg.locator(otc_selectors)
                try:
                    otc_input.wait_for(state="visible", timeout=waits["otc_input_timeout_ms"])
                except Exception:
                    print(f"[Browser] {label}未检测到验证码输入框")
                    # 调试：截图并保存 HTML
                    try:
                        safe_name = re.sub(r'[^a-zA-Z0-9]', '_', email_addr)
                        pg.screenshot(path=debug_path(config, f"debug_otc_not_found_{safe_name}.png"), full_page=True)
                        html = pg.content()
                        with open(debug_path(config, f"debug_otc_{safe_name}.html"), "w", encoding="utf-8") as hf:
                            hf.write(html)
                        # 打印所有可见 input 和 button
                        all_inputs = pg.query_selector_all("input")
                        for inp in all_inputs:
                            if inp.is_visible():
                                print(f"  [DEBUG] visible input: type={inp.get_attribute('type')}, id={inp.get_attribute('id')}, name={inp.get_attribute('name')}")
                        all_btns = pg.query_selector_all("button, [role='button']")
                        for btn in all_btns:
                            if btn.is_visible():
                                txt = btn.inner_text() or ""
                                print(f"  [DEBUG] visible button: id={btn.get_attribute('id')}, text='{txt[:60]}'")
                        body_txt = pg.inner_text("body")
                        print(f"  [DEBUG] page text: {body_txt[:500]}")
                    except Exception as de:
                        print(f"  [DEBUG] 调试输出失败: {de}")
                    return False
            
                print(f"[Browser] {label}已检测到验证码输入框！")
                verification_code = poll_for_new_code(recovery_email, recovery_password, initial_max_id, config)
                if not verification_code:
                    print(f"[Browser] {label}未能从辅助邮箱获取验证码！")
                    return False
            
                print(f"[Browser] {label}正在输入验证码: {verification_code}")
                
                # 判断是否为新版 codeEntry 格式（6个独立输入框）
                code_entry_0 = pg.locator('#codeEntry-0')
                is_code_entry = False
                try:
                    if code_entry_0.first.is_visible():
                        is_code_entry = True
                except Exception:
                    pass
                
                if is_code_entry:
                    # 新版：逐位填入 6 个独立输入框
                    print(f"[Browser] {label}检测到 codeEntry 格式，逐位填入验证码...")
                    digits = str(verification_code).strip()
                    for i, digit in enumerate(digits[:6]):
                        entry = pg.locator(f'#codeEntry-{i}')
                        try:
                            entry.fill(digit)
                            time.sleep(0.3)
                        except Exception:
                            # 备选：用 click + type
                            entry.click()
                            pg.keyboard.type(digit)
                            time.sleep(0.3)
                    time.sleep(2)
                    # codeEntry 格式通常自动提交，但也尝试按 Enter
                    try:
                        pg.keyboard.press("Enter")
                    except Exception:
                        pass
                    time.sleep(6)
                else:
                    # 旧版：单个输入框
                    otc_input.fill(verification_code)
                    time.sleep(1)
                    # 尝试多种提交按钮选择器
                    submit_selectors = (
                        '#iEnterOTCAction, #idSubmit_OTC, '
                        'input[type="submit"][value="Next"], input[type="submit"][value="下一步"], '
                        'input[type="submit"][value="Verify"], input[type="submit"][value="验证"]'
                    )
                    submit_btn = pg.locator(submit_selectors)
                    try:
                        if submit_btn.first.is_visible():
                            print(f"[Browser] {label}点击验证提交...")
                            submit_btn.first.click()
                            time.sleep(6)
                        else:
                            pg.keyboard.press("Enter")
                            time.sleep(6)
                    except Exception:
                        pg.keyboard.press("Enter")
                        time.sleep(6)
                return True
            
            # ====== 辅助函数：触发发送验证码并确认辅助邮箱 ======
            def handle_send_code_flow(pg, label=""):
                """
                新版微软验证流程:
                1. 检测 'Send a code to xxx' 按钮并点击
                2. 在 'Verify your email' 页面填入完整辅助邮箱
                3. 点击 'Send code' 触发发送
                """
                import re as _re
                # Step 1: 查找并点击 "Send a code to xxx" 按钮
                try:
                    send_code_btn = pg.get_by_role("button", name=_re.compile(r"Send a code", _re.IGNORECASE))
                    if send_code_btn.first.is_visible():
                        print(f"[Browser] {label}检测到 'Send a code' 按钮，点击...")
                        send_code_btn.first.click()
                        time.sleep(5)
                except Exception:
                    pass

                # Step 2: 查找 proof-confirmation-email-input（新版选择器）
                confirm_input = pg.locator('#proof-confirmation-email-input, input[id="proof-confirmation-email-input"]')
                try:
                    confirm_input.wait_for(state="visible", timeout=waits["proof_input_timeout_ms"])
                    print(f"[Browser] {label}检测到邮箱确认输入框，填入: {recovery_email}")
                    confirm_input.fill(recovery_email)
                    time.sleep(1)

                    # 点击 "Send code" 按钮
                    send_btn = pg.get_by_role("button", name=_re.compile(r"Send code", _re.IGNORECASE))
                    try:
                        if send_btn.first.is_visible():
                            print(f"[Browser] {label}点击 'Send code' 发送验证码...")
                            send_btn.first.click()
                            time.sleep(5)
                    except Exception:
                        pg.keyboard.press("Enter")
                        time.sleep(5)
                    return True
                except Exception:
                    print(f"[Browser] {label}未检测到邮箱确认输入框")

                # Step 3: 旧版选择器回退 (#iProofEmail)
                proof_selectors = '#iProofEmail, input[name="iProofEmail"], input[id="iProofEmail"]'
                proof_input = pg.locator(proof_selectors)
                try:
                    proof_input.wait_for(state="visible", timeout=waits["legacy_proof_input_timeout_ms"])
                    print(f"[Browser] {label}检测到旧版辅助邮箱输入框，填入: {recovery_email}")
                    proof_input.fill(recovery_email)
                    time.sleep(1)

                    next_btn = pg.locator('#iSelectProofAction, input[type="submit"][value="Next"], input[type="submit"][value="下一步"], #idSubmit_Proof')
                    try:
                        if next_btn.first.is_visible():
                            print(f"[Browser] {label}点击下一步...")
                            next_btn.first.click()
                        else:
                            pg.keyboard.press("Enter")
                    except Exception:
                        pg.keyboard.press("Enter")

                    # 等待页面跳转
                    print(f"[Browser] {label}等待页面跳转...")
                    try:
                        pg.wait_for_url("**/identity/confirm**", timeout=waits["identity_confirm_timeout_ms"])
                        print(f"[Browser] {label}成功跳转到 identity/confirm 页面")
                    except Exception:
                        print(f"[Browser] {label}页面跳转后 URL: {pg.url}")
                    return True
                except Exception:
                    print(f"[Browser] {label}未检测到任何辅助邮箱输入框")
                    return False
            
            # 检查登录后的页面状态
            current_url = page.url
            print(f"[Browser] 登录后 URL: {current_url}")
            
            # === 阶段1：处理 oauth20_authorize.srf 上的安全验证页面 ===
            if "oauth20_authorize.srf" in current_url:
                print("[Browser] 检测到 oauth20_authorize.srf 安全验证页面...")
                # 等待页面完全加载
                try:
                    page.wait_for_load_state("networkidle", timeout=waits["networkidle_timeout_ms"])
                except Exception:
                    pass
            
                # 尝试填入辅助邮箱
                proof_submitted = handle_send_code_flow(page, "[authorize.srf] ")
                if proof_submitted:
                    # 触发发送验证码后，等待 OTC 输入框出现
                    print("[Browser] 等待验证码输入框...")
                    try:
                        page.wait_for_load_state("networkidle", timeout=waits["networkidle_timeout_ms"])
                    except Exception:
                        pass
                    handle_otc_page(page, "[post-send-code] ")
                else:
                    # 没有任何输入框，截图记录
                    safe_name = re.sub(r'[^a-zA-Z0-9]', '_', email_addr)
                    page.screenshot(path=debug_path(config, f"debug_no_proof_{safe_name}.png"), full_page=True)
                    print(f"[Browser] 警告: 未找到辅助邮箱输入框，截图已保存")
            
            # === 阶段2：处理 identity/confirm 页面（密码登录后直接跳转） ===
            elif "identity/confirm" in current_url:
                print("[Browser] 直接进入 identity/confirm 页面...")
                try:
                    page.wait_for_load_state("networkidle", timeout=waits["networkidle_timeout_ms"])
                except Exception:
                    pass
                # 可能需要先填辅助邮箱，也可能直接是 OTC
                proof_submitted = handle_send_code_flow(page, "[identity/confirm-direct] ")
                if proof_submitted:
                    handle_otc_page(page, "[identity/confirm-after-proof] ")
                else:
                    handle_otc_page(page, "[identity/confirm-direct] ")
            
            # === 阶段3：处理 ppsecure/post.srf 页面（异常重定向） ===
            elif "ppsecure/post.srf" in current_url:
                print("[Browser] 检测到 ppsecure/post.srf 页面（可能是验证中间页）...")
                try:
                    page.wait_for_load_state("networkidle", timeout=waits["networkidle_timeout_ms"])
                except Exception:
                    pass
                # 尝试在这个页面上找辅助邮箱或验证码输入框
                proof_submitted = handle_send_code_flow(page, "[ppsecure] ")
                if proof_submitted:
                    try:
                        page.wait_for_load_state("networkidle", timeout=waits["networkidle_timeout_ms"])
                    except Exception:
                        pass
                    handle_otc_page(page, "[ppsecure-post] ")
                else:
                    handle_otc_page(page, "[ppsecure-direct] ")
            
            # 处理可能出现的常规"保持登录状态"页面
            try:
                kmsi_btn = page.locator('#idSIButton9, input[type="submit"][value="Yes"], input[type="submit"][value="是"]')
                if kmsi_btn.is_visible():
                    print("[Browser] 点击保持登录状态...")
                    kmsi_btn.click()
                    time.sleep(3)
            except Exception:
                pass
            
            # 处理可能出现的"同意授权/App Consent"页面
            try:
                accept_btn = page.locator('#idBtn_Accept, input[type="submit"][value="Yes"], input[type="submit"][value="Accept"]')
                if accept_btn.is_visible():
                    print("[Browser] 检测到 App 授权同意页面，点击同意...")
                    accept_btn.click()
                    time.sleep(4)
            except Exception:
                pass
                
            # 监控重定向 URL，寻找 code 
            print("[Browser] 正在等待重定向到 nativeclient 以获取授权 code...")
            
            code = None
            for _ in range(waits["redirect_code_attempts"]):
                if captured_urls:
                    print("[Browser] 成功通过实时事件拦截到授权 URL!")
                    parsed = urllib.parse.urlparse(captured_urls[0])
                    params = urllib.parse.parse_qs(parsed.query)
                    if 'code' in params:
                        code = params['code'][0]
                        break
                current_url = page.url
                if "nativeclient" in current_url and "code=" in current_url:
                    print(f"[Browser] 成功拦截到重定向 URL!")
                    parsed = urllib.parse.urlparse(current_url)
                    params = urllib.parse.parse_qs(parsed.query)
                    if 'code' in params:
                        code = params['code'][0]
                        break
                time.sleep(waits["redirect_code_interval_seconds"])
                
            if not code and captured_urls:
                parsed = urllib.parse.urlparse(captured_urls[0])
                params = urllib.parse.parse_qs(parsed.query)
                if 'code' in params:
                    code = params['code'][0]
                    print(f"[Browser] 最终保底：从事件列表中成功提取 code")
                    
            if not code:
                # 正则表达式
                current_url = page.url
                match = re.search(r'code=([^&]+)', current_url)
                if match:
                    code = match.group(1)
                    print(f"[Browser] 成功通过正则提取到 code")
                    
            browser.close()
            
            if not code:
                print(f"[Browser] 失败: 未能获取到授权 code。最终页面 URL 为: {current_url}")
                return None, f"未能在最终页面拦截到 code (URL: {current_url})"
                
            # 3. 兑换 tokens
            res, error = exchange_code_for_tokens(client_id, code, config)
            if error:
                return None, error
            else:
                return res, None
        except Exception as e:
            error_msg = str(e)
            print(f"[Browser Error] 出现异常: {error_msg}")
            try:
                os.makedirs(config["data"]["debug_dir"], exist_ok=True)
                safe_email = re.sub(r'[^a-zA-Z0-9]', '_', email_addr)
                screenshot_path = debug_path(config, f"error_{safe_email}.png")
                page.screenshot(path=screenshot_path)
                print(f"[Browser Error] 错误截图已保存至: {screenshot_path}")
            except Exception as se:
                print(f"[Browser Error] 保存截图失败: {se}")
            browser.close()
            return None, f"浏览器自动登录发生异常: {error_msg}"

def main():
    config, config_path = load_config_from_args("Hotmail OAuth2 浏览器自动登录刷新工具")
    ensure_data_dirs(config)
    data_config = config["data"]
    input_file = data_config["input_file"]
    success_file = data_config["success_file"]
    failed_file = data_config["failed_file"]
    print(f"配置文件: {config_path if os.path.exists(config_path) else '未找到，使用内置默认值'}")
    
    if os.path.exists(input_file):
        print(f"检测到 {input_file} 文件，开启自动化模拟登录批量刷新模式...")
        with open(input_file, "r", encoding="utf-8") as f:
            lines = [l.strip() for l in f if l.strip()]
            
        print(f"共加载了 {len(lines)} 个账号，开始依次通过浏览器模拟登录刷新...")
        
        success_count = 0
        failed_count = 0
        
        with open(success_file, "w", encoding="utf-8") as sf, open(failed_file, "w", encoding="utf-8") as ff:
            for i, line in enumerate(lines, 1):
                print(f"\n批量进度: {i}/{len(lines)}")
                parts = line.split("----")
                email_addr = parts[0] if len(parts) > 0 else "Unknown"
                
                res, error = auto_login_and_refresh(line, config)
                if not error and res:
                    new_refresh_token = res.get("refresh_token")
                    new_parts = list(parts)
                    new_parts[3] = new_refresh_token
                    new_line = "----".join(new_parts)
                    
                    sf.write(new_line + "\n")
                    sf.flush()
                    success_count += 1
                    print(f"账号 {email_addr} 批量刷新成功，已写入 {success_file}！")
                else:
                    ff.write(f"{line} ---- Error: {json.dumps(error, ensure_ascii=False)}\n")
                    ff.flush()
                    failed_count += 1
                    print(f"账号 {email_addr} 批量刷新失败，已写入 {failed_file}。原因: {error}")
                    
        print(f"\n==================================================")
        print(f"批量模拟登录刷新结束！")
        print(f"成功: {success_count} 个 (已写入 {success_file})")
        print(f"失败: {failed_count} 个 (已写入 {failed_file})")
    else:
        print(f"未检测到 {input_file}，请创建账号数据文件后再运行。")
        print("账号格式: 邮箱----密码----ClientID----RefreshToken----辅助邮箱----辅助邮箱密码")

if __name__ == "__main__":
    main()
