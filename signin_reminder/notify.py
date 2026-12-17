"""通知渠道：终端、邮件（SMTP）、Webhook（企业微信/钉钉/飞书/通用）。

每个渠道发送失败只记录结果、不抛异常中断其他渠道；调用方拿到
[(渠道名, 是否成功, 说明), ...] 后自行汇报。
"""

from __future__ import annotations

import json
import os
import smtplib
import urllib.error
import urllib.request
from email.message import EmailMessage


def build_webhook_payload(kind: str, title: str, message: str) -> dict:
    """按各平台机器人协议组装请求体。"""
    text = f"{title}\n{message}"
    if kind == "wecom":  # 企业微信群机器人
        return {"msgtype": "text", "text": {"content": text}}
    if kind == "dingtalk":  # 钉钉群机器人
        return {"msgtype": "text", "text": {"content": text}}
    if kind == "feishu":  # 飞书群机器人
        return {"msg_type": "text", "content": {"text": text}}
    return {"title": title, "message": message}  # generic


def _send_terminal(title: str, message: str) -> None:
    print(f"\a🔔 {title}\n{message}", flush=True)


def _send_webhook(cfg: dict, title: str, message: str) -> None:
    payload = build_webhook_payload(cfg.get("type", "generic"), title, message)
    request = urllib.request.Request(
        cfg["url"],
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json; charset=utf-8"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=10) as response:
        body = response.read().decode("utf-8", "replace")
        if response.status >= 400:
            raise RuntimeError(f"HTTP {response.status}: {body[:200]}")
        # 企业微信/钉钉/飞书即使 HTTP 200 也可能在 body 里报错码。
        try:
            parsed = json.loads(body) if body else {}
        except json.JSONDecodeError:
            parsed = {}
        errcode = parsed.get("errcode", parsed.get("code", 0))
        if errcode not in (0, None):
            raise RuntimeError(f"机器人返回错误码 {errcode}: {body[:200]}")


def _send_email(cfg: dict, title: str, message: str) -> None:
    password = os.environ.get(cfg.get("password_env") or "SIGNIN_SMTP_PASSWORD", "")
    if not password:
        raise RuntimeError(
            f"环境变量 {cfg.get('password_env')} 未设置，无法登录 SMTP"
            "（QQ/163 邮箱请填授权码，不要填登录密码）"
        )
    email = EmailMessage()
    email["Subject"] = title
    email["From"] = cfg.get("from_addr") or cfg["username"]
    email["To"] = ", ".join(cfg["to_addrs"])
    email.set_content(message)

    host, port = cfg["smtp_host"], int(cfg.get("smtp_port", 465))
    if cfg.get("use_ssl", True):
        server = smtplib.SMTP_SSL(host, port, timeout=15)
    else:
        server = smtplib.SMTP(host, port, timeout=15)
        server.starttls()
    with server:
        server.login(cfg["username"], password)
        server.send_message(email)


_SENDERS = {"terminal": _send_terminal, "email": _send_email, "webhook": _send_webhook}


def notify_all(config: dict, title: str, message: str) -> list[tuple[str, bool, str]]:
    """向所有已启用渠道发送，返回每个渠道的结果。"""
    channels = config.get("channels", {})
    results: list[tuple[str, bool, str]] = []
    for name, sender in _SENDERS.items():
        cfg = channels.get(name, {})
        if not cfg.get("enabled"):
            continue
        try:
            if name == "terminal":
                sender(title, message)
            else:
                sender(cfg, title, message)
            results.append((name, True, "ok"))
        except (OSError, RuntimeError, smtplib.SMTPException, urllib.error.URLError) as exc:
            results.append((name, False, str(exc)))
    if not results:
        results.append(("none", False, "没有启用任何通知渠道"))
    return results
