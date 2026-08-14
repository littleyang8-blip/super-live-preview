import requests
import logging
import json
import sqlite3
import os

DB_PATH = os.path.join(os.path.dirname(__file__), "zhibohk.db")
DEFAULT_URL = "https://open.feishu.cn/open-apis/bot/v2/hook/YOUR_WEBHOOK_TOKEN"


def get_webhook_config():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    enabled = conn.execute(
        "SELECT value FROM settings WHERE key=?", ("webhook_enabled",)
    ).fetchone()
    url = conn.execute(
        "SELECT value FROM settings WHERE key=?", ("webhook_url",)
    ).fetchone()
    events = conn.execute(
        "SELECT value FROM settings WHERE key=?", ("webhook_events",)
    ).fetchone()
    conn.close()
    try:
        ev = json.loads(events["value"]) if events else {"category": True, "scrape": True, "convert": True}
    except (json.JSONDecodeError, TypeError):
        ev = {"category": True, "scrape": True, "convert": True}
    return {
        "enabled": (enabled and enabled["value"] == "1") or False,
        "url": (url and url["value"]) or DEFAULT_URL,
        "events": ev,
    }


EVENT_MAP = {
    "📂": "category",
    "📦": "scrape",
    "🔄": "convert",
    "❌": None,
    "✅": "token",
    "🔔": None,
}


def send_feishu(title, content, color="blue"):
    cfg = get_webhook_config()
    if not cfg["enabled"]:
        return
    for prefix, ev in EVENT_MAP.items():
        if title.startswith(prefix) and ev and not cfg["events"].get(ev):
            return
    try:
        payload = {
            "msg_type": "interactive",
            "card": {
                "header": {
                    "title": {"tag": "plain_text", "content": title},
                    "template": color,
                },
                "elements": [
                    {"tag": "markdown", "content": content},
                    {"tag": "note", "elements": [
                        {"tag": "plain_text", "content": "直播预告系统自动通知"}
                    ]},
                ],
            },
        }
        resp = requests.post(cfg["url"], json=payload, timeout=10)
        if resp.status_code != 200:
            logging.warning("飞书通知发送失败: %d %s", resp.status_code, resp.text[:200])
    except requests.RequestException as e:
        logging.error("飞书通知请求异常: %s", e)


def notify_auto_task_report(report):
    cfg = get_webhook_config()
    if not cfg["events"].get("category") and not cfg["events"].get("scrape"):
        return
    send_feishu(
        "⏰ 自动任务执行报告",
        f"**执行时间**：{report.get('time', '')}\n"
        f"**分类**：{report.get('cats_before', 0)} → {report.get('cats_after', 0)}\n"
        f"**采集商品**：{report.get('goods_count', 0)} 条\n"
        f"**转链状态**：{report.get('convert_status', '未触发')}\n"
        f"**执行结果**：{report.get('result', '成功')}",
        color="blue",
    )


def notify_error(action, message):
    send_feishu(
        "❌ 系统错误",
        f"**操作**：{action}\n**错误信息**：{message}",
        color="red",
    )
