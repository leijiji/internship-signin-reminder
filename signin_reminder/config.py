"""配置加载与校验。配置文件为 JSON，默认路径 ~/.signin-reminder/config.json。"""

from __future__ import annotations

import copy
import json
import re
from datetime import date, time
from pathlib import Path

DEFAULT_CONFIG_PATH = Path.home() / ".signin-reminder" / "config.json"

_TIME_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")

DEFAULT_CONFIG: dict = {
    "internship": {
        # 实习起止日期（含当天）；end_date 之后自动停止提醒。留空表示不限制。
        "start_date": "",
        "end_date": "",
    },
    "reminders": [
        {"time": "13:50", "label": "下午签到"},
        {"time": "20:00", "label": "晚上签到"},
    ],
    # 超过提醒时间多少分钟仍未打卡，发送一次补提醒。
    "grace_minutes": 30,
    # 打卡记录文件；相对路径相对于配置文件所在目录。
    "data_file": "checkins.json",
    "channels": {
        "terminal": {"enabled": True},
        "email": {
            "enabled": False,
            "smtp_host": "smtp.qq.com",
            "smtp_port": 465,
            "use_ssl": True,
            "username": "",
            # 密码不写进配置文件，从这个环境变量读取（QQ/163 邮箱请用授权码）。
            "password_env": "SIGNIN_SMTP_PASSWORD",
            "from_addr": "",
            "to_addrs": [],
        },
        "webhook": {
            "enabled": False,
            # wecom（企业微信）/ dingtalk（钉钉）/ feishu（飞书）/ generic
            "type": "wecom",
            "url": "",
        },
    },
}


class ConfigError(ValueError):
    """配置不合法时抛出，错误信息可直接展示给用户。"""


def parse_time(value: str) -> time:
    """把 'HH:MM' 解析为 time，不合法则抛 ConfigError。"""
    match = _TIME_RE.match(value.strip()) if isinstance(value, str) else None
    if not match:
        raise ConfigError(f"提醒时间格式应为 HH:MM（24 小时制），收到：{value!r}")
    return time(int(match.group(1)), int(match.group(2)))


def parse_date(value: str, field: str) -> date | None:
    """把 'YYYY-MM-DD' 解析为 date；空字符串返回 None。"""
    if value in ("", None):
        return None
    try:
        return date.fromisoformat(value)
    except (ValueError, TypeError):
        raise ConfigError(f"{field} 日期格式应为 YYYY-MM-DD，收到：{value!r}") from None


def _deep_merge(base: dict, override: dict) -> dict:
    merged = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _deep_merge(merged[key], value)
        else:
            merged[key] = copy.deepcopy(value)
    return merged


def validate_config(config: dict) -> dict:
    """校验并规范化配置，返回新 dict；不合法抛 ConfigError。"""
    if not isinstance(config, dict):
        raise ConfigError("配置文件顶层应为 JSON 对象")

    internship = config.get("internship", {})
    start = parse_date(internship.get("start_date", ""), "internship.start_date")
    end = parse_date(internship.get("end_date", ""), "internship.end_date")
    if start and end and end < start:
        raise ConfigError("internship.end_date 不能早于 start_date")

    reminders = config.get("reminders")
    if not isinstance(reminders, list) or not reminders:
        raise ConfigError("reminders 至少需要一个提醒时间")
    seen: set[str] = set()
    normalized = []
    for item in reminders:
        if not isinstance(item, dict) or "time" not in item:
            raise ConfigError(f"每个提醒应为 {{\"time\": \"HH:MM\", \"label\": \"...\"}}，收到：{item!r}")
        parsed = parse_time(item["time"])
        key = parsed.strftime("%H:%M")
        if key in seen:
            raise ConfigError(f"提醒时间重复：{key}")
        seen.add(key)
        label = str(item.get("label") or f"{key} 签到").strip()
        normalized.append({"time": key, "label": label})
    normalized.sort(key=lambda r: r["time"])
    config = dict(config)
    config["reminders"] = normalized

    grace = config.get("grace_minutes", 30)
    if not isinstance(grace, int) or grace < 0:
        raise ConfigError("grace_minutes 应为非负整数")

    webhook = config.get("channels", {}).get("webhook", {})
    if webhook.get("enabled"):
        if webhook.get("type") not in ("wecom", "dingtalk", "feishu", "generic"):
            raise ConfigError("webhook.type 应为 wecom / dingtalk / feishu / generic 之一")
        if not str(webhook.get("url", "")).startswith(("http://", "https://")):
            raise ConfigError("webhook 已启用但 url 不是有效的 http(s) 地址")

    email = config.get("channels", {}).get("email", {})
    if email.get("enabled"):
        if not email.get("smtp_host") or not email.get("username"):
            raise ConfigError("email 已启用但缺少 smtp_host 或 username")
        if not email.get("to_addrs"):
            raise ConfigError("email 已启用但 to_addrs 为空")
    return config


def load_config(path: Path | None = None) -> tuple[dict, Path]:
    """读取配置（与默认值深合并后校验），返回 (config, 配置文件路径)。"""
    config_path = Path(path).expanduser() if path else DEFAULT_CONFIG_PATH
    if not config_path.exists():
        raise ConfigError(
            f"配置文件不存在：{config_path}\n先运行 `signin-reminder init` 生成一份。"
        )
    try:
        raw = json.loads(config_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ConfigError(f"配置文件不是合法 JSON：{config_path}（{exc}）") from None
    return validate_config(_deep_merge(DEFAULT_CONFIG, raw)), config_path


def write_default_config(path: Path | None = None, force: bool = False) -> Path:
    """把默认配置写到 path（已存在且未 force 时抛 ConfigError）。"""
    config_path = Path(path).expanduser() if path else DEFAULT_CONFIG_PATH
    if config_path.exists() and not force:
        raise ConfigError(f"配置文件已存在：{config_path}（加 --force 覆盖）")
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(
        json.dumps(DEFAULT_CONFIG, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return config_path


def resolve_data_file(config: dict, config_path: Path) -> Path:
    data_file = Path(str(config.get("data_file") or "checkins.json")).expanduser()
    if not data_file.is_absolute():
        data_file = config_path.parent / data_file
    return data_file
