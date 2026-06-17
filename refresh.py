import urllib.request
import urllib.parse
import json
import os

from config import build_refresh_attempts, ensure_data_dirs, load_config_from_args


def refresh_token(client_id, refresh_token_val, config):
    attempts = build_refresh_attempts(config)
    
    last_error = None
    for attempt in attempts:
        print(f"正在尝试使用 {attempt['name']} 刷新...")
        data = {
            "client_id": client_id,
            "grant_type": "refresh_token",
            "refresh_token": refresh_token_val,
        }
        if attempt["scope"]:
            data["scope"] = attempt["scope"]
        if attempt["redirect_uri"]:
            data["redirect_uri"] = attempt["redirect_uri"]
            
        encoded_data = urllib.parse.urlencode(data).encode("utf-8")
        req = urllib.request.Request(attempt["url"], data=encoded_data, method="POST")
        req.add_header("Content-Type", "application/x-www-form-urlencoded")
        
        try:
            with urllib.request.urlopen(req) as response:
                res_body = response.read().decode("utf-8")
                return json.loads(res_body), None
        except urllib.error.HTTPError as e:
            error_body = e.read().decode("utf-8")
            try:
                err_json = json.loads(error_body)
                print(f"  失败原因: {err_json.get('error')} - {err_json.get('error_description')}")
                last_error = err_json
            except Exception:
                print(f"  失败原因 (HTTP {e.code}): {error_body}")
                last_error = f"HTTP Error {e.code}: {e.reason}\nBody: {error_body}"
        except Exception as e:
            print(f"  失败原因 (异常): {str(e)}")
            last_error = str(e)
            
    return None, last_error


def process_single_line(line, config):
    parts = line.strip().split("----")
    if len(parts) < 4:
        return None, "账号数据格式不正确，分割后少于4个部分"
        
    email = parts[0]
    password = parts[1]
    client_id = parts[2]
    old_refresh_token = parts[3]
    
    print(f"\n==================================================")
    print(f"正在尝试刷新账号: {email}")
    print(f"Client ID: {client_id}")
    
    res, error = refresh_token(client_id, old_refresh_token, config)
    if error:
        print(f"账号 {email} 刷新失败。")
        return None, error
    else:
        new_refresh_token = res.get("refresh_token") or old_refresh_token
        new_parts = list(parts)
        new_parts[3] = new_refresh_token
        new_line = "----".join(new_parts)
        print(f"账号 {email} 刷新成功！")
        return new_line, None

def main():
    config, config_path = load_config_from_args("Hotmail OAuth2 API 快速刷新工具")
    ensure_data_dirs(config)
    data_config = config["data"]
    input_file = data_config["input_file"]
    success_file = data_config["success_file"]
    failed_file = data_config["failed_file"]
    print(f"配置文件: {config_path if os.path.exists(config_path) else '未找到，使用内置默认值'}")
    
    if os.path.exists(input_file):
        print(f"检测到 {input_file} 文件，开启批量刷新模式...")
        with open(input_file, "r", encoding="utf-8") as f:
            lines = [l.strip() for l in f if l.strip()]
            
        print(f"共加载了 {len(lines)} 个账号，开始依次刷新...")
        
        success_count = 0
        failed_count = 0
        
        with open(success_file, "w", encoding="utf-8") as sf, open(failed_file, "w", encoding="utf-8") as ff:
            for i, line in enumerate(lines, 1):
                print(f"\n进度: {i}/{len(lines)}")
                new_line, error = process_single_line(line, config)
                if new_line:
                    sf.write(new_line + "\n")
                    sf.flush()
                    success_count += 1
                else:
                    parts = line.strip().split("----")
                    email = parts[0] if len(parts) > 0 else "Unknown"
                    ff.write(f"{line} ---- Error: {json.dumps(error, ensure_ascii=False)}\n")
                    ff.flush()
                    failed_count += 1
                    
        print(f"\n批量刷新结束！")
        print(f"成功: {success_count} 个 (已写入 {success_file})")
        print(f"失败: {failed_count} 个 (已写入 {failed_file})")
        
    else:
        print(f"未检测到 {input_file}，请创建账号数据文件后再运行。")
        print("账号格式: 邮箱----密码----ClientID----RefreshToken----辅助邮箱----辅助邮箱密码")

if __name__ == "__main__":
    main()
