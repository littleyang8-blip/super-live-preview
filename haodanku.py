import requests
import logging
import time
import re
import os
from urllib.parse import urlencode

CONFIG = {
    "app_id": os.environ.get("HAODANKU_APP_ID", ""),
    "app_secret": os.environ.get("HAODANKU_APP_SECRET", ""),
    "tb_pid": os.environ.get("HAODANKU_TB_PID", ""),
    "tb_name": os.environ.get("HAODANKU_TB_NAME", ""),
    "tb_rid": "0",
    "jd_union_id": os.environ.get("HAODANKU_JD_UNION_ID", ""),
    "jd_pid": os.environ.get("HAODANKU_JD_PID", ""),
    "jd_sub_union_id": os.environ.get("HAODANKU_JD_SUB_UNION_ID", ""),
    "pdd_pid": os.environ.get("HAODANKU_PDD_PID", ""),
    "pdd_union": "0",
    "channel": "wechat",
}

API_URL = "https://publish.haodanku.com/openapi/api_test_v3"

CHUNK_SIZE = 20
GROUP_SIZE = 100


def convert_batch(texts):
    if not texts:
        return {}, []

    result = {}
    failures = []

    for g in range(0, len(texts), GROUP_SIZE):
        group = texts[g:g + GROUP_SIZE]
        for c in range(0, len(group), CHUNK_SIZE):
            chunk = group[c:c + CHUNK_SIZE]
            for text in chunk:
                try:
                    params = {
                        **CONFIG,
                        "api_name": "analyze.clipboard",
                        "content": text,
                        "v": "3.0.1",
                        "is_change": "1",
                        "platform": "0",
                    }
                    resp = requests.post(
                        API_URL,
                        data=params,
                        headers={"Content-Type": "application/x-www-form-urlencoded"},
                        timeout=15,
                    )
                    resp.encoding = "gbk"
                    data = resp.json()

                    if data.get("code") != 200:
                        failures.append({"text": text, "reason": data.get("msg", "API错误")})
                        continue

                    d = data.get("data", {})
                    tp = d.get("trans_tpwd", {})
                    if not tp:
                        items = d.get("items") or []
                        tp = items[0].get("trans_tpwd", {}) if items else {}
                    if not tp:
                        failures.append({"text": text, "reason": "API未返回淘口令"})
                        continue

                    full = (tp.get("model") or "").strip()
                    simple = (tp.get("password_simple") or "").strip()
                    # 优先用 model（完整口令），如果清洗后为空则用简单口令
                    converted = full
                    if converted:
                        clean = re.sub(r'\s*https?://\S+\s*.*$', '', converted).strip()
                        if clean:
                            result[text] = clean
                        elif simple:
                            result[text] = simple
                        else:
                            result[text] = converted
                    elif simple:
                        result[text] = simple
                    else:
                        failures.append({"text": text, "reason": "未返回淘口令"})

                except requests.RequestException as e:
                    logging.error("好单库请求失败: %s", e)
                    failures.append({"text": text, "reason": f"请求异常: {str(e)[:50]}"})
                except Exception as e:
                    logging.error("好单库解析失败: %s", e)
                    failures.append({"text": text, "reason": f"解析异常: {str(e)[:50]}"})

    return result, failures
