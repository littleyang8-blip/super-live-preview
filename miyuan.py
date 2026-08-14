import requests
import json
import os
import re
import time
import hashlib
import sqlite3
import threading
import logging
from Crypto.Cipher import AES
from base64 import b64encode

BATCH_SIZE = 1500
BATCH_INTERVAL = 3600

CONFIG_DIR = os.path.join(os.path.dirname(__file__), ".miyuan")
CONFIG_FILE = os.path.join(CONFIG_DIR, "config.json")

convert_progress = {"running": False, "current": 0, "total": 0, "stage": "",
                    "started_at": 0, "batch_index": 1, "batch_total": 1,
                    "batch_waiting": False, "next_batch_at": 0}
_batch_timer = None
convert_progress_lock = threading.Lock()

batch_progress = {"running": False, "current": 0, "total": 0, "ok": 0, "fail": 0, "stage": ""}
batch_progress_lock = threading.Lock()

CHUNK_SIZE = 30
GROUP_SIZE = 30
BATCH_DELAY = 15
TIMEOUT_SECONDS = 600


def load_config():
    if not os.path.exists(CONFIG_FILE):
        return {}
    with open(CONFIG_FILE, "r") as f:
        return json.load(f)


def save_config(config):
    os.makedirs(CONFIG_DIR, exist_ok=True)
    with open(CONFIG_FILE, "w") as f:
        json.dump(config, f)


def get_token():
    config = load_config()
    token = config.get("miyuan_token", "")
    if not token:
        return False, False
    valid = verify_miyuan_token(token)
    return True, valid


def set_token(token):
    config = load_config()
    config["miyuan_token"] = token
    save_config(config)


def aes_encrypt(text, key, iv):
    key = key.encode("utf-8")
    iv = iv.encode("utf-8")
    cipher = AES.new(key, AES.MODE_CBC, iv)
    padded = text + (16 - len(text) % 16) * chr(16 - len(text) % 16)
    encrypted = cipher.encrypt(padded.encode("utf-8"))
    return b64encode(encrypted).decode("utf-8")


def generate_headers(token):
    timestamp = str(int(time.time() * 1000))
    rand_str = str(int(time.time() * 1000) % 1000)
    nonce = hashlib.md5((timestamp + rand_str).encode()).hexdigest()
    key = hashlib.md5((timestamp + nonce).encode()).hexdigest()[:16]
    encrypted_token = aes_encrypt(token, key, "1020304050607080")
    return {
        "token": encrypted_token,
        "timestamp": timestamp,
        "nonce": nonce,
        "rand_str": rand_str,
        "version": "1.0.0",
        "versionCode": "6650",
        "userAgent": "Mozilla/5.0",
        "Content-Type": "application/json; charset=utf-8",
    }


def verify_miyuan_token(token):
    try:
        headers = generate_headers(token)
        resp = requests.post(
            "https://api.gzmiyuan.com/gw/api/goods/turn/batch/extra/additional",
            json={"content": "test", "type": 1, "inviteCode": "DD4C2A"},
            headers=headers,
            timeout=10,
        )
        return resp.status_code == 200
    except requests.RequestException as e:
        logging.warning("蜜源Token验证失败: %s", e)
        return False


def miyuan_extract_urls(text):
    patterns = [
        r"/\s*[A-Za-z0-9]+\s+[A-Za-z0-9]+/",
        r"/\s*[A-Za-z0-9]+/",
        r"[(（]\s*[A-Za-z0-9]+\s+[A-Za-z0-9]+[)）]/",
        r"\d+:/[A-Za-z0-9]+£\s*[A-Za-z0-9]+",
        r"￥[A-Za-z0-9]+￥/\s*[A-Za-z0-9]+",
        r"https?://u\.jd\.com/[A-Za-z0-9]+",
        r"https?://[a-z]+\.my22\.[a-z]+/[A-Za-z0-9]+",
        r"https?://(?:item\.taobao\.com|detail\.tmall\.com|uland\.taobao\.com)/[^\s)）】》]+",
        r"https?://t\.vip\.com/[A-Za-z0-9]+",
        r"https?://p\.pinduoduo\.com/[^\s)）】》]+",
    ]
    exclude_domains = ["jc.my22.info", "gz.my22.fun"]
    urls = []
    for p in patterns:
        matches = re.findall(p, text)
        for m in matches:
            m = m.strip().rstrip("/")
            if any(d in m for d in exclude_domains):
                continue
            if m not in urls:
                urls.append(m)
    return urls


def match_source(source, original):
    s = source.strip()
    o = original.strip()
    if s == o:
        return True
    if s == o.rstrip("/"):
        return True
    if s.lstrip("/") == o.lstrip("/"):
        return True
    if s.strip("/ ") == o.strip("/ "):
        return True
    if s in o:
        return True
    if o.strip("/ ") and s in o.strip("/ "):
        return True
    return False


def miyuan_call_api(content, token):
    headers = generate_headers(token)
    try:
        resp = requests.post(
            "https://api.gzmiyuan.com/gw/api/goods/turn/batch/extra/additional",
            json={"content": content, "type": 1, "inviteCode": "DD4C2A"},
            headers=headers,
            timeout=15,
        )
        if resp.status_code == 200:
            data = resp.json()
            api_code = data.get("code", "")
            if api_code == "05000":
                return {"token_expired": True, "result": {}, "failures": []}
            details = data.get("data", {}).get("singleDetails") or []
            result = {}
            failures = []
            for d in details:
                src = (d.get("sourceContent") or "").strip()
                tgt = d.get("targetContent") or ""
                rcode = d.get("resultCode", "")
                if rcode == "success" and src and tgt:
                    result[src] = tgt
                elif rcode != "success" and src:
                    reason = d.get("handleResult", {}) or {}
                    if reason.get("results") is None and reason.get("children") is None:
                        reason_str = "API无法识别此淘口令"
                    elif isinstance(reason, dict) and reason:
                        reason_str = json.dumps(reason, ensure_ascii=False)[:100]
                    else:
                        reason_str = "API无结果"
                    failures.append({"text": src, "reason": reason_str})
            return {"token_expired": False, "result": result, "failures": failures}
        else:
            logging.warning("蜜源API返回非200: %d", resp.status_code)
    except requests.RequestException as e:
        logging.error("蜜源API请求失败: %s", e)
    return {"token_expired": False, "result": {}, "failures": []}


def miyuan_convert_batch(texts, token, check_running=True):
    if not texts or not token:
        return {}, False, []

    result = {}
    all_failures = []

    for g in range(0, len(texts), GROUP_SIZE):
        group = texts[g:g + GROUP_SIZE]
        for c in range(0, len(group), CHUNK_SIZE):
            if check_running:
                with convert_progress_lock:
                    if not convert_progress["running"]:
                        return result, False, all_failures
            chunk = group[c:c + CHUNK_SIZE]
            content = "\n".join(chunk)
            api_result = miyuan_call_api(content, token)
            if api_result["token_expired"]:
                logging.error("蜜源Token已过期，停止转链")
                return result, True, all_failures
            for src, tgt in api_result["result"].items():
                result[src] = tgt
            all_failures.extend(api_result.get("failures", []))
        if g + GROUP_SIZE < len(texts):
            time.sleep(BATCH_DELAY)

    return result, False, all_failures


def start_convert(db_path, category=None):
    with convert_progress_lock:
        if convert_progress["running"]:
            now = time.time()
            if now - convert_progress.get("started_at", 0) > TIMEOUT_SECONDS:
                logging.warning("转链任务超时%s秒，自动重置", TIMEOUT_SECONDS)
                convert_progress["running"] = False
            else:
                return {"success": False, "message": "转链任务已在运行中"}

    def get_provider_and_token(conn):
        provider_row = conn.execute(
            "SELECT value FROM settings WHERE key=?", ("convert_provider",)
        ).fetchone()
        provider = (provider_row["value"] or "miyuan") if provider_row else "miyuan"
        token = ""
        if provider == "miyuan":
            config = load_config()
            token = config.get("miyuan_token", "")
        return provider, token

    def get_group_size(conn):
        row = conn.execute(
            "SELECT value FROM settings WHERE key=?", ("miyuan_group_size",)
        ).fetchone()
        return int(row["value"]) if row else 20

    def build_query(category):
        base = ("SELECT id, name, word FROM goods WHERE word IS NOT NULL AND word != '' "
                "AND (converted_word IS NULL OR converted_word = '') "
                "AND (convert_error IS NULL OR convert_error = '')")
        if category and category not in ("__pending__", "__detect__"):
            return base + " AND category_name=?", (category,)
        return base, ()

    def process_batch(batch_num, num_batches, offset=0):
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row
        try:
            provider, token = get_provider_and_token(conn)
            if provider == "miyuan" and not token:
                conn.close()
                with convert_progress_lock:
                    convert_progress["running"] = False
                    convert_progress["stage"] = "请先配置蜜源Token"
                return

            group_size = get_group_size(conn)
            query, params = build_query(category)
            rows = conn.execute(query + " LIMIT ? OFFSET ?", params + (BATCH_SIZE, offset)).fetchall()

            if not rows:
                with convert_progress_lock:
                    convert_progress["running"] = False
                    convert_progress["stage"] = "转链完成，无待处理商品"
                    convert_progress["batch_waiting"] = False
                return

            batch_total = len(rows)
            is_first = batch_num == 1

            if is_first:
                total_pending = conn.execute(
                    "SELECT COUNT(*) FROM goods WHERE word IS NOT NULL AND word != '' "
                    "AND (converted_word IS NULL OR converted_word = '') "
                    "AND (convert_error IS NULL OR convert_error = '')"
                ).fetchone()[0]
                if category and category not in ("__pending__", "__detect__"):
                    total_pending = conn.execute(
                        "SELECT COUNT(*) FROM goods WHERE category_name=? AND word IS NOT NULL AND word != '' "
                        "AND (converted_word IS NULL OR converted_word = '') "
                        "AND (convert_error IS NULL OR convert_error = '')",
                        (category,)
                    ).fetchone()[0]
                num_batches = (total_pending + BATCH_SIZE - 1) // BATCH_SIZE
                with convert_progress_lock:
                    convert_progress["running"] = True
                    convert_progress["total"] = total_pending
                    convert_progress["current"] = 0
                    convert_progress["batch_index"] = batch_num
                    convert_progress["batch_total"] = num_batches
                    convert_progress["batch_waiting"] = False
                    convert_progress["started_at"] = time.time()
                    stage = f"第{batch_num}/{num_batches}批 转链中 0/{batch_total}"
                    convert_progress["stage"] = stage
            else:
                with convert_progress_lock:
                    convert_progress["batch_index"] = batch_num
                    convert_progress["batch_waiting"] = False
                    convert_progress["stage"] = f"第{batch_num}/{num_batches}批 转链中 0/{batch_total}"

            from logs import add_log
            label = f"[{category}]" if category and category not in ("__pending__", "__detect__") else ("全部" if is_first else "")
            batch_label = f"第{batch_num}/{num_batches}批"
            add_log("convert", f"开始{batch_label}转链（{label}），共{batch_total}条，供应商={provider}")

            success_count = 0
            for i in range(0, batch_total, group_size):
                with convert_progress_lock:
                    if not convert_progress["running"]:
                        break
                chunk = rows[i:i + group_size]
                texts = [r["word"].strip().rstrip("/") for r in chunk if r["word"].strip()]
                if not texts:
                    with convert_progress_lock:
                        convert_progress["current"] += len(chunk)
                    continue

                if provider == "miyuan":
                    mapping, token_expired, failures = miyuan_convert_batch(texts, token)
                else:
                    from haodanku import convert_batch as hdk_convert
                    mapping, failures = hdk_convert(texts)
                    token_expired = False

                fail_map = {}
                for f in failures:
                    fail_map[f["text"]] = f["reason"]

                for r in chunk:
                    key = r["word"].strip().rstrip("/")
                    converted = mapping.get(key, "")
                    if not converted:
                        for src, tgt in mapping.items():
                            if match_source(src, key):
                                converted = tgt
                                break
                    if converted:
                        conn.execute(
                            "UPDATE goods SET converted_word=?, convert_error=NULL WHERE id=?",
                            (converted, r["id"])
                        )
                        success_count += 1
                    elif key in fail_map:
                        conn.execute(
                            "UPDATE goods SET convert_error=? WHERE id=?",
                            (fail_map[key][:200], r["id"])
                        )
                    with convert_progress_lock:
                        convert_progress["current"] += 1

                conn.commit()

                if failures:
                    for f in failures:
                        add_log("convert", f"转链失败: {f['text'][:40]}... 原因: {f['reason']}", "WARNING")

                if token_expired:
                    with convert_progress_lock:
                        convert_progress["stage"] = f"Token已过期，转链终止（{batch_label}）"
                    add_log("convert", f"Token已过期，终止转链（{batch_label}）", "ERROR")
                    return

            # This batch is done
            with convert_progress_lock:
                processed_so_far = convert_progress["current"]

            # Check if more batches remain
            with convert_progress_lock:
                still_running = convert_progress["running"]
            if batch_num < num_batches and still_running:
                next_offset = offset + batch_total
                next_time = time.time() + BATCH_INTERVAL
                with convert_progress_lock:
                    convert_progress["batch_waiting"] = True
                    convert_progress["next_batch_at"] = next_time
                    convert_progress["stage"] = (f"第{batch_num}/{num_batches}批完成，成功{success_count}条。"
                                                f"等待1小时后继续第{batch_num+1}/{num_batches}批...")
                add_log("convert", f"{batch_label}转链完成，成功{success_count}条，1小时后继续下一批")
                global _batch_timer
                _batch_timer = threading.Timer(BATCH_INTERVAL, process_batch,
                                               args=[batch_num + 1, num_batches, next_offset])
                _batch_timer.start()
            else:
                with convert_progress_lock:
                    convert_progress["stage"] = f"转链完成，共处理{convert_progress['total']}条"
                    convert_progress["running"] = False
                    convert_progress["batch_waiting"] = False
                add_log("convert", f"转链全部完成{'[' + category + ']' if category and category not in ('__pending__', '__detect__') else '全部'}，总计{convert_progress['total']}条，成功{success_count}条")
                from webhook import send_feishu
                total_all = convert_progress["total"]
                label = f"[{category}]" if category and category not in ("__pending__", "__detect__") else "全部"
                color = "green" if success_count > 0 else "yellow"
                send_feishu("🔄 转链任务完成", f"范围：{label}\n总计：{total_all}条\n成功：{success_count}条", color=color)

        except Exception as e:
            logging.error("转链出错: %s", e)
            with convert_progress_lock:
                convert_progress["stage"] = f"转链出错: {str(e)}"
                convert_progress["running"] = False
                convert_progress["batch_waiting"] = False
            from logs import add_log
            add_log("convert", f"转链出错: {str(e)}", "ERROR")
            from webhook import notify_error
            notify_error("转链任务", str(e))
        finally:
            conn.close()
            with convert_progress_lock:
                if not convert_progress["batch_waiting"] and convert_progress["batch_index"] >= convert_progress["batch_total"]:
                    convert_progress["running"] = False

    threading.Thread(target=process_batch, args=(1, 1, 0), daemon=True).start()
    return {"success": True, "message": "转链任务已启动"}


def stop_convert():
    global _batch_timer
    if _batch_timer:
        _batch_timer.cancel()
        _batch_timer = None
    with convert_progress_lock:
        convert_progress["running"] = False
        convert_progress["batch_waiting"] = False
        convert_progress["stage"] = "用户终止"
    from logs import add_log
    add_log("convert", "转链被用户终止", "WARNING")
    return {"success": True, "message": "转链已终止"}


def get_convert_status(db_path, category=None):
    try:
        conn = sqlite3.connect(db_path)
        w = " WHERE category_name=?" if category else ""
        p = (category,) if category else ()
        total = conn.execute(
            f"SELECT COUNT(*) FROM goods{ w } AND word IS NOT NULL AND word != ''" if w else
            "SELECT COUNT(*) FROM goods WHERE word IS NOT NULL AND word != ''", p
        ).fetchone()[0]
        converted = conn.execute(
            f"SELECT COUNT(*) FROM goods{ w } AND converted_word IS NOT NULL AND converted_word != ''" if w else
            "SELECT COUNT(*) FROM goods WHERE converted_word IS NOT NULL AND converted_word != ''", p
        ).fetchone()[0]
        failed = conn.execute(
            f"SELECT COUNT(*) FROM goods{ w } AND convert_error IS NOT NULL AND convert_error != ''" if w else
            "SELECT COUNT(*) FROM goods WHERE convert_error IS NOT NULL AND convert_error != ''", p
        ).fetchone()[0]
        skipped = conn.execute(
            f"SELECT COUNT(*) FROM goods{ w } AND skip_reason IS NOT NULL AND skip_reason != ''" if w else
            "SELECT COUNT(*) FROM goods WHERE skip_reason IS NOT NULL AND skip_reason != ''", p
        ).fetchone()[0]
        uncleared = total - converted - failed - skipped
        conn.close()
        return {"total": total, "converted": converted, "pending": max(0, uncleared), "failed": failed, "skipped": skipped}
    except Exception as e:
        logging.error("查询转链状态失败: %s", e)
        return {"total": 0, "converted": 0, "pending": 0, "failed": 0, "skipped": 0}
