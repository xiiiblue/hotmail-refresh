import argparse
import copy
import json
import os


DEFAULT_SCOPE = (
    "offline_access "
    "https://outlook.office.com/IMAP.AccessAsUser.All "
    "https://outlook.office.com/POP.AccessAsUser.All "
    "https://outlook.office.com/SMTP.Send"
)


DEFAULT_CONFIG = {
    "data": {
        "input_file": "data/accounts.txt",
        "success_file": "data/accounts_refreshed.txt",
        "failed_file": "data/accounts_failed.txt",
        "debug_dir": "data",
    },
    "imap": {
        "host": "mail.hotday.top",
        "port": 993,
        "ssl": True,
        "timeout_seconds": 15,
        "poll_attempts": 15,
        "poll_interval_seconds": 4,
    },
    "oauth": {
        "authorize_url": "https://login.microsoftonline.com/common/oauth2/v2.0/authorize",
        "token_url": "https://login.microsoftonline.com/common/oauth2/v2.0/token",
        "live_token_url": "https://login.live.com/oauth20_token.srf",
        "nativeclient_redirect_uri": "https://login.microsoftonline.com/common/oauth2/nativeclient",
        "desktop_redirect_uri": "https://login.live.com/oauth20_desktop.srf",
        "scope": DEFAULT_SCOPE,
    },
    "browser": {
        "headless": True,
        "user_agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/120.0.0.0 Safari/537.36"
        ),
    },
    "waits": {
        "after_email_submit_seconds": 3,
        "after_password_submit_seconds": 6,
        "otc_input_timeout_ms": 15000,
        "proof_input_timeout_ms": 10000,
        "legacy_proof_input_timeout_ms": 8000,
        "identity_confirm_timeout_ms": 15000,
        "networkidle_timeout_ms": 10000,
        "redirect_code_attempts": 15,
        "redirect_code_interval_seconds": 1,
    },
}


def _deep_merge(base, override):
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            _deep_merge(base[key], value)
        else:
            base[key] = value
    return base


def load_config(config_path="config.json"):
    config = copy.deepcopy(DEFAULT_CONFIG)
    if not config_path:
        return config

    if not os.path.exists(config_path):
        return config

    with open(config_path, "r", encoding="utf-8") as f:
        user_config = json.load(f)

    if not isinstance(user_config, dict):
        raise ValueError(f"配置文件必须是 JSON 对象: {config_path}")

    return _deep_merge(config, user_config)


def load_config_from_args(description):
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument(
        "--config",
        default="config.json",
        help="配置文件路径，默认读取 config.json；文件不存在时使用内置默认值。",
    )
    args = parser.parse_args()
    return load_config(args.config), args.config


def ensure_parent_dir(path):
    directory = os.path.dirname(path)
    if directory:
        os.makedirs(directory, exist_ok=True)


def ensure_data_dirs(config):
    data = config["data"]
    os.makedirs(data["debug_dir"], exist_ok=True)
    ensure_parent_dir(data["input_file"])
    ensure_parent_dir(data["success_file"])
    ensure_parent_dir(data["failed_file"])


def build_refresh_attempts(config):
    oauth = config["oauth"]
    return [
        {
            "name": "Microsoft Common Endpoint (with scope)",
            "url": oauth["token_url"],
            "scope": oauth["scope"],
            "redirect_uri": oauth["nativeclient_redirect_uri"],
        },
        {
            "name": "Live.com Endpoint (with desktop redirect)",
            "url": oauth["live_token_url"],
            "scope": oauth["scope"],
            "redirect_uri": oauth["desktop_redirect_uri"],
        },
        {
            "name": "Live.com Endpoint (with nativeclient redirect)",
            "url": oauth["live_token_url"],
            "scope": oauth["scope"],
            "redirect_uri": oauth["nativeclient_redirect_uri"],
        },
        {
            "name": "Microsoft Common Endpoint (no scope)",
            "url": oauth["token_url"],
            "scope": None,
            "redirect_uri": oauth["nativeclient_redirect_uri"],
        },
        {
            "name": "Live.com Endpoint (no scope, desktop redirect)",
            "url": oauth["live_token_url"],
            "scope": None,
            "redirect_uri": oauth["desktop_redirect_uri"],
        },
    ]
