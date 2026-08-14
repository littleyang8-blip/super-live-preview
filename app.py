import sqlite3
import os
import json
import threading
import time
import logging
from functools import wraps
from flask import Flask, jsonify, request, render_template, session, redirect, make_response

from scraper import GoodsScraper
from config import ensure_config, save_config, verify_password
from logs import init_logs_table, add_log, get_logs, clean_logs

app = Flask(__name__)
app.config["TEMPLATES_AUTO_RELOAD"] = True
auto_task_busy = False

cfg = ensure_config()
app.secret_key = cfg["session_secret"]

DB_PATH = os.path.join(os.path.dirname(__file__), "zhibohk.db")
MAX_ATTEMPTS = 3
LOCK_MINUTES = 24 * 60

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")

login_attempts = {}
login_lock = threading.Lock()
scrape_progress = {"running": False, "current": 0, "total": 0, "stage": ""}
scrape_lock = threading.Lock()
stop_event = threading.Event()          # 用于可中断的定时等待


def get_client_ip():
    forwarded = request.headers.get("X-Forwarded-For", "")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.remote_addr or "unknown"


def login_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if not session.get("admin_logged_in"):
            return redirect("/admin/login")
        return f(*args, **kwargs)
    return decorated


def api_login_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if not session.get("admin_logged_in"):
            return jsonify({"success": False, "message": "未登录"}), 401
        return f(*args, **kwargs)
    return decorated


def check_locked():
    ip = get_client_ip()
    with login_lock:
        record = login_attempts.get(ip, {})
        if record.get("locked_until", 0) > time.time():
            return int(record["locked_until"] - time.time())
        return 0


def safe_int(val, default=1):
    try:
        return int(val)
    except (ValueError, TypeError):
        return default


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_db()
    conn.execute("""
        CREATE TABLE IF NOT EXISTS categories (
            id INTEGER PRIMARY KEY,
            name TEXT NOT NULL UNIQUE,
            pid TEXT,
            tips TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS goods (
            id INTEGER PRIMARY KEY,
            category_name TEXT NOT NULL,
            name TEXT NOT NULL,
            pic_url TEXT,
            word TEXT,
            jump_link TEXT,
            wb_short_url TEXT,
            sclick TEXT,
            converted_word TEXT,
            convert_error TEXT,
            skip_reason TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    try:
        conn.execute("ALTER TABLE goods ADD COLUMN convert_error TEXT")
    except Exception:
        pass
    try:
        conn.execute("ALTER TABLE goods ADD COLUMN skip_reason TEXT")
    except Exception:
        pass
    conn.execute("""
        CREATE INDEX IF NOT EXISTS idx_goods_category ON goods(category_name)
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS settings (
            key TEXT PRIMARY KEY,
            value TEXT
        )
    """)
    conn.execute(
        "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
        ("notice", "欢迎来到直播预告")
    )
    conn.execute(
        "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
        ("miyuan_group_size", "20")
    )
    conn.execute(
        "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
        ("miyuan_batch_delay", "3")
    )
    conn.execute(
        "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
        ("auto_task_enabled", "0")
    )
    conn.execute(
        "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
        ("auto_task_interval", "60")
    )
    conn.execute(
        "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
        ("auto_task_scope", "all")
    )
    conn.execute(
        "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
        ("auto_task_selected_cats", "[]")
    )
    conn.execute(
        "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
        ("auto_task_mode", "full")
    )
    conn.execute(
        "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
        ("auto_task_convert", "1")
    )
    conn.execute(
        "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
        ("auto_task_schedule", "interval")
    )
    conn.execute(
        "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
        ("auto_task_fixed_time", "03:00")
    )
    conn.execute(
        "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
        ("auto_task_last_run", "0")
    )
    conn.execute(
        "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
        ("auto_task_last_result", "")
    )
    conn.execute(
        "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
        ("webhook_enabled", "0")
    )
    conn.execute(
        "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
        ("webhook_url", "")
    )
    conn.execute(
        "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
        ("scrape_keywords", "")
    )
    conn.execute(
        "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
        ("quick_buttons", json.dumps([
            {"title":"红包","content":"","color":"red"},
            {"title":"会场券","content":"","color":"yellow"},
            {"title":"消费券","content":"","color":"orange"}
        ]))
    )
    conn.execute(
        "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
        ("title_rules", json.dumps([
            {"separator":"、","direction":"before","include_sep":True},
            {"separator":"】","direction":"before","include_sep":True}
        ]))
    )
    conn.execute(
        "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
        ("hot_search_words", json.dumps(["面膜","29号宠物节","李佳琦","618大促","洗面奶","精华液","防晒霜","口红"]))
    )
    conn.execute(
        "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
        ("live_site_title", "直播预告")
    )
    conn.execute(
        "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
        ("live_browser_title", "直播预告")
    )
    conn.execute(
        "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
        ("super_site_title", "超级搜索")
    )
    conn.execute(
        "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
        ("super_browser_title", "超级搜索")
    )
    conn.execute(
        "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
        ("convert_provider", "miyuan")
    )
    conn.commit()
    conn.close()


init_db()
init_logs_table()


def _run_auto_task():
    global auto_task_busy
    conn = None
    try:
        conn = get_db()
        scope = (conn.execute("SELECT value FROM settings WHERE key=?", ("auto_task_scope",)).fetchone() or {}).get("value", "all")
        mode = (conn.execute("SELECT value FROM settings WHERE key=?", ("auto_task_mode",)).fetchone() or {}).get("value", "full")
        do_convert = (conn.execute("SELECT value FROM settings WHERE key=?", ("auto_task_convert",)).fetchone() or {}).get("value", "1") == "1"
        selected_cats_raw = (conn.execute("SELECT value FROM settings WHERE key=?", ("auto_task_selected_cats",)).fetchone() or {}).get("value", "[]")
        try: selected_cats = json.loads(selected_cats_raw)
        except: selected_cats = []

        cats_before = conn.execute("SELECT COUNT(*) FROM categories").fetchone()[0]

        scraper = GoodsScraper()
        new_cats = scraper.get_categories()[:6]
        cats_after = len(new_cats)

        has_new = cats_after != cats_before
        if not has_new:
            for cat in new_cats:
                old = conn.execute("SELECT name FROM categories WHERE id=?", (cat["id"],)).fetchone()
                if not old or old["name"] != cat["name"]:
                    has_new = True
                    break
            if not has_new:
                for cat in new_cats:
                    goods = scraper.get_goods_by_category(cat["name"])
                    api_count = len(goods)
                    db_count = conn.execute("SELECT COUNT(*) FROM goods WHERE category_name=?", (cat["name"],)).fetchone()[0]
                    if api_count != db_count:
                        has_new = True
                        add_log("auto_task", f"分类[{cat['name']}]商品数变化: {db_count}→{api_count}")
                        break
            conn.execute("DELETE FROM categories")
            for cat in new_cats:
                conn.execute("INSERT INTO categories (id, name, pid, tips) VALUES (?, ?, ?, ?)", (cat["id"], cat["name"], cat.get("p"), cat.get("tips")))
            conn.commit()
            if cats_after != cats_before:
                add_log("auto_task", f"分类更新: {cats_before}→{cats_after}")
            else:
                add_log("auto_task", "分类名称有更新")

        if not has_new:
            add_log("auto_task", "无新增分类/商品，跳过本次执行")
            conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", ("auto_task_last_run", str(time.time())))
            conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", ("auto_task_last_result", "无变化，跳过"))
            conn.commit()
            auto_task_busy = False
            return

        add_log("auto_task", "检测到新数据，开始采集")
        total_goods = 0

        if scope == "selected" and selected_cats:
            cats_to_scrape = [{"name": n} for n in selected_cats]
        else:
            local_rows = conn.execute("SELECT name FROM categories").fetchall()
            cats_to_scrape = [{"name": r["name"]} for r in local_rows]

        for cat in cats_to_scrape:
            cat_name = cat["name"]
            old_converted = {}
            for r in conn.execute("SELECT word, converted_word FROM goods WHERE category_name=? AND converted_word IS NOT NULL AND converted_word != ''", (cat_name,)).fetchall():
                old_converted[r["word"]] = r["converted_word"]
            goods = scraper.get_goods_by_category(cat_name)
            info = scraper.extract_goods_info(goods, cat_name)
            total_goods += len(info)

            if mode == "incremental":
                existing = set(r[0] for r in conn.execute("SELECT word FROM goods WHERE category_name=?", (cat_name,)).fetchall())
                info = [i for i in info if i["淘口令"] not in existing]
            else:
                conn.execute("DELETE FROM goods WHERE category_name=?", (cat_name,))

            for item in info:
                word = item["淘口令"]
                saved = old_converted.get(word, "")
                conn.execute(
                    "INSERT INTO goods (category_name, name, pic_url, word, jump_link, wb_short_url, sclick, converted_word) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (item["分类"], item["商品标题"], item["图片链接"], word,
                     item["跳转链接"], item["微博短链"], "", saved))
            conn.commit()
            time.sleep(0.3)

        add_log("auto_task", f"采集完成，共{len(cats_to_scrape)}个分类{total_goods}个商品")

        if do_convert:
            add_log("auto_task", "开始自动转链")
            from miyuan import start_convert as sc
            sc(DB_PATH)

        result_text = f"分类{cats_before}→{cats_after}，采集{total_goods}条" + ("，转链已启动" if do_convert else "，跳过转链")
        conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", ("auto_task_last_run", str(time.time())))
        conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", ("auto_task_last_result", result_text))
        conn.commit()
        from webhook import notify_auto_task_report
        notify_auto_task_report({
            "time": time.strftime("%Y-%m-%d %H:%M:%S"),
            "cats_before": cats_before,
            "cats_after": cats_after,
            "goods_count": total_goods,
            "convert_status": "已启动",
            "result": "成功",
        })
        add_log("auto_task", f"自动任务执行完毕：分类{cats_before}→{cats_after}，采集{total_goods}条，转链已启动")
        auto_task_busy = False
    except Exception as e:
        logging.error("自动任务出错: %s", e)
        add_log("auto_task", f"自动任务出错: {str(e)}", "ERROR")
        from webhook import notify_error
        notify_error("自动任务", str(e))
    finally:
        if conn:
            try: conn.close()
            except: pass


def auto_task_runner():
    global auto_task_busy
    while not stop_event.is_set():
        conn = get_db()
        r1 = conn.execute("SELECT value FROM settings WHERE key=?", ("auto_task_enabled",)).fetchone()
        enabled = r1 and r1["value"] == "1"
        r2 = conn.execute("SELECT value FROM settings WHERE key=?", ("auto_task_interval",)).fetchone()
        interval = int(r2["value"]) if r2 else 60
        r3 = conn.execute("SELECT value FROM settings WHERE key=?", ("auto_task_schedule",)).fetchone()
        schedule = r3["value"] if r3 else "interval"
        r4 = conn.execute("SELECT value FROM settings WHERE key=?", ("auto_task_fixed_time",)).fetchone()
        fixed_time = r4["value"] if r4 else "03:00"
        conn.close()

        if not enabled:
            # 【修复】任务未启用时，必须 sleep，否则 while True 变成死循环吃满 CPU
            stop_event.wait(timeout=60)
            continue

        auto_task_busy = True
        _run_auto_task()
        auto_task_busy = False

        if schedule == "fixed":
            try:
                fh, fm = int(fixed_time.split(":")[0]), int(fixed_time.split(":")[1])
            except:
                fh, fm = 3, 0
            while not stop_event.is_set():
                conn = get_db()
                r5 = conn.execute("SELECT value FROM settings WHERE key=?", ("auto_task_enabled",)).fetchone()
                en = r5 and r5["value"] == "1"
                conn.close()
                if not en:
                    break
                lt = time.localtime()
                if lt.tm_hour == fh and lt.tm_min == fm:
                    break
                stop_event.wait(timeout=30)
        else:
            # 【修复】用 stop_event.wait 替代每秒开关数据库的低效轮询
            # 每 interval 分钟检查一次是否仍然启用
            remaining = interval * 60
            while remaining > 0 and not stop_event.is_set():
                stop_event.wait(timeout=min(60, remaining))
                remaining -= 60
                conn = get_db()
                r5 = conn.execute("SELECT value FROM settings WHERE key=?", ("auto_task_enabled",)).fetchone()
                en = r5 and r5["value"] == "1"
                conn.close()
                if not en:
                    break


threading.Thread(target=auto_task_runner, daemon=True).start()


def token_monitor():
    last_valid = None
    cleanup_count = 0
    while True:
        time.sleep(600)
        cleanup_count += 1
        if cleanup_count % 72 == 0:
            clean_logs(30)
        try:
            from miyuan import load_config, verify_miyuan_token
            cfg = load_config()
            token = cfg.get("miyuan_token", "")
            if not token:
                if last_valid is not False:
                    last_valid = False
                continue
            valid = verify_miyuan_token(token)
            if last_valid is True and not valid:
                from webhook import send_feishu
                send_feishu("❌ 蜜源Token已失效", "Token 验证失败，请前往后台重新设置", color="red")
                add_log("miyuan", "Token 监测：Token 已失效，已发送飞书通知", "WARNING")
            elif last_valid is False and valid:
                from webhook import send_feishu
                send_feishu("✅ 蜜源Token已恢复", "Token 验证通过，服务正常", color="green")
                add_log("miyuan", "Token 监测：Token 已恢复")
            last_valid = valid
        except Exception as e:
            logging.error("Token监测出错: %s", e)


threading.Thread(target=token_monitor, daemon=True).start()


@app.route("/")
def index():
    return redirect("/super-search")


@app.route("/live")
def live():
    conn = get_db()
    r1 = conn.execute("SELECT value FROM settings WHERE key=?", ("live_site_title",)).fetchone()
    st = r1["value"] if r1 else "直播预告"
    r2 = conn.execute("SELECT value FROM settings WHERE key=?", ("live_browser_title",)).fetchone()
    bt = r2["value"] if r2 else "直播预告"
    conn.close()
    resp = make_response(render_template("index.html", site_title=st, browser_title=bt))
    resp.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
    resp.headers["Pragma"] = "no-cache"
    resp.headers["Expires"] = "0"
    return resp


@app.route("/admin/login")
def yang_login():
    locked = check_locked()
    return render_template("login.html", locked=locked)


@app.route("/admin/login", methods=["POST"])
def yang_login_post():
    ip = get_client_ip()
    locked = check_locked()
    if locked:
        return jsonify({"success": False, "message": f"密码连续输错，请在 {locked//60} 分钟后重试"})

    data = request.get_json() or {}
    pwd = data.get("password", "")
    if verify_password(pwd):
        session["admin_logged_in"] = True
        with login_lock:
            login_attempts.pop(ip, None)
        add_log("login", "管理员登录成功")
        return jsonify({"success": True, "message": "登录成功"})

    with login_lock:
        record = login_attempts.setdefault(ip, {"count": 0, "locked_until": 0})
        record["count"] += 1
        remain = MAX_ATTEMPTS - record["count"]
        if record["count"] >= MAX_ATTEMPTS:
            record["locked_until"] = time.time() + LOCK_MINUTES * 60
            add_log("login", f"登录锁定: IP {ip} 连续输错{MAX_ATTEMPTS}次", "WARNING")
            return jsonify({"success": False, "message": f"密码已连续输错{MAX_ATTEMPTS}次，账号已锁定24小时"})
    add_log("login", f"登录失败: 密码错误，还剩{remain}次", "WARNING")
    return jsonify({"success": False, "message": f"密码错误，还剩{remain}次机会"})


@app.route("/admin/logout")
def yang_logout():
    session.pop("admin_logged_in", None)
    return redirect("/admin/login")


@app.route("/admin")
@login_required
def yang_admin():
    return render_template("admin.html")


@app.route("/admin/products")
@login_required
def yang_products():
    return render_template("products.html")


@app.route("/admin/logs")
@login_required
def yang_logs():
    return render_template("logs.html")


@app.route("/super-search")
def super_search():
    conn = get_db()
    r1 = conn.execute("SELECT value FROM settings WHERE key=?", ("super_site_title",)).fetchone()
    st = r1["value"] if r1 else "超级搜索"
    r2 = conn.execute("SELECT value FROM settings WHERE key=?", ("super_browser_title",)).fetchone()
    bt = r2["value"] if r2 else "超级搜索"
    conn.close()
    return render_template("super_search.html", site_title=st, browser_title=bt)


@app.route("/api/hot-search")
def api_hot_search():
    conn = get_db()
    row = conn.execute("SELECT value FROM settings WHERE key=?", ("hot_search_words",)).fetchone()
    conn.close()
    try:
        words = json.loads(row["value"]) if row else []
    except:
        words = []
    return jsonify({"words": words})


@app.route("/api/hot-search", methods=["POST"])
@api_login_required
def api_hot_search_save():
    data = request.get_json() or {}
    words = data.get("words", [])
    conn = get_db()
    conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", ("hot_search_words", json.dumps(words)))
    conn.commit()
    conn.close()
    return jsonify({"success": True, "message": "已保存"})


@app.route("/api/settings/site", methods=["GET", "POST"])
@api_login_required
def api_settings_site():
    if request.method == "POST":
        data = request.get_json() or {}
        conn = get_db()
        for prefix in ("live", "super"):
            site_key = prefix + "_site_title"
            browser_key = prefix + "_browser_title"
            if site_key in data:
                conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (site_key, data[site_key]))
            if browser_key in data:
                conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (browser_key, data[browser_key]))
        conn.commit()
        conn.close()
        return jsonify({"success": True, "message": "已保存"})
    conn = get_db()
    l1 = conn.execute("SELECT value FROM settings WHERE key=?", ("live_site_title",)).fetchone()
    l2 = conn.execute("SELECT value FROM settings WHERE key=?", ("live_browser_title",)).fetchone()
    s1 = conn.execute("SELECT value FROM settings WHERE key=?", ("super_site_title",)).fetchone()
    s2 = conn.execute("SELECT value FROM settings WHERE key=?", ("super_browser_title",)).fetchone()
    conn.close()
    return jsonify({
        "live_site_title": l1["value"] if l1 else "直播预告",
        "live_browser_title": l2["value"] if l2 else "直播预告",
        "super_site_title": s1["value"] if s1 else "超级搜索",
        "super_browser_title": s2["value"] if s2 else "超级搜索",
    })

@app.route("/api/categories/fetch", methods=["GET"])
@api_login_required
def api_categories_fetch():
    """抓取目标网站全部分类，供用户勾选"""
    scraper = GoodsScraper()
    try:
        cats = scraper.get_categories()
        return jsonify({"success": True, "categories": cats})
    except Exception as e:
        logging.error("抓取分类失败: %s", e)
        return jsonify({"success": False, "message": f"抓取失败: {str(e)}"})


@app.route("/api/categories/save", methods=["POST"])
@api_login_required
def api_categories_save():
    """保存用户勾选的分类"""
    data = request.get_json() or {}
    selected = data.get("ids", [])
    if not selected:
        return jsonify({"success": False, "message": "请选择至少一个分类"})
    conn = get_db()
    conn.execute("DELETE FROM categories")
    scraper = GoodsScraper()
    all_cats = scraper.get_categories()
    for cat in all_cats:
        if cat["id"] in selected:
            conn.execute(
                "INSERT INTO categories (id, name, pid, tips) VALUES (?, ?, ?, ?)",
                (cat["id"], cat["name"], cat.get("p"), cat.get("tips"))
            )
    conn.commit()
    rows = conn.execute("SELECT * FROM categories ORDER BY id DESC").fetchall()
    conn.close()
    add_log("category", f"分类已保存，共{len(rows)}个")
    return jsonify({"success": True, "message": f"已保存{len(rows)}个分类", "categories": [dict(r) for r in rows]})


@app.route("/api/categories/<int:cat_id>", methods=["PUT"])
@api_login_required
def api_category_update(cat_id):
    data = request.get_json() or {}
    name = data.get("name", "").strip()
    if not name:
        return jsonify({"success": False, "message": "分类名称不能为空"})
    conn = get_db()
    old = conn.execute("SELECT name FROM categories WHERE id=?", (cat_id,)).fetchone()
    if not old:
        conn.close()
        return jsonify({"success": False, "message": "分类不存在"})
    old_name = old["name"]
    conn.execute("UPDATE categories SET name=? WHERE id=?", (name, cat_id))
    conn.execute("UPDATE goods SET category_name=? WHERE category_name=?", (name, old_name))
    conn.commit()
    conn.close()
    add_log("category", f"分类[{old_name}]已重命名为[{name}]")
    return jsonify({"success": True, "message": "已更新"})


@app.route("/api/categories")
def api_categories():
    conn = get_db()
    rows = conn.execute("SELECT * FROM categories ORDER BY id DESC").fetchall()
    conn.close()
    return jsonify([dict(r) for r in rows])


@app.route("/api/goods")
def api_goods():
    category = request.args.get("category", "")
    page = int(request.args.get("page", 1))
    page_size = int(request.args.get("page_size", 100))
    offset = (page - 1) * page_size
    conn = get_db()
    try:
        where = "(skip_reason IS NULL OR skip_reason = '')"
        params = []
        if category:
            where += " AND category_name=?"
            params.append(category)
        rows = conn.execute(
            f"SELECT * FROM goods WHERE {where} ORDER BY id DESC LIMIT ? OFFSET ?",
            params + [page_size, offset]
        ).fetchall()
        total = conn.execute(
            f"SELECT COUNT(*) FROM goods WHERE {where}", params
        ).fetchone()[0]
        conn.close()
        result = []
        for r in rows:
            result.append({
                "分类": r["category_name"],
                "商品标题": r["name"],
                "图片链接": r["pic_url"],
                "淘口令": r["word"],
                "跳转链接": r["jump_link"],
                "微博短链": r["wb_short_url"],
                "转链后": r["converted_word"] or "",
                "convert_error": r["convert_error"] or "",
            })
        return jsonify({"items": result, "total": total, "page": page})
    except Exception as e:
        logging.error("获取商品失败: %s", e)
        if conn:
            conn.close()
        return jsonify({"items": [], "total": 0, "page": 1})


@app.route("/api/scrape", methods=["POST"])
@api_login_required
def api_scrape():
    with scrape_lock:
        if scrape_progress["running"]:
            return jsonify({"success": False, "message": "采集中，请勿重复启动"})

        data = request.get_json() or {}
        single_category = data.get("category", "")
        scrape_mode = data.get("mode", "")
        is_partial = scrape_mode == "partial"

        def task():
            global scrape_progress
            with scrape_lock:
                scrape_progress["running"] = True
            scraper = GoodsScraper()
            conn = get_db()
            try:
                if single_category:
                    with scrape_lock:
                        scrape_progress["stage"] = f"采集 {single_category}..."
                        scrape_progress["total"] = 1
                    goods = scraper.get_goods_by_category(single_category)
                    info = scraper.extract_goods_info(goods, single_category)
                    if is_partial:
                        existing = set(r[0] for r in conn.execute("SELECT word FROM goods WHERE category_name=?", (single_category,)).fetchall())
                        info = [i for i in info if i["淘口令"] not in existing]
                    else:
                        conn.execute("DELETE FROM goods WHERE category_name=?", (single_category,))
                    for item in info:
                        conn.execute(
                            "INSERT INTO goods (category_name, name, pic_url, word, jump_link, wb_short_url, sclick) "
                            "VALUES (?, ?, ?, ?, ?, ?, ?)",
                            (item["分类"], item["商品标题"], item["图片链接"], item["淘口令"],
                             item["跳转链接"], item["微博短链"], "")
                        )
                    conn.commit()
                    with scrape_lock:
                        scrape_progress["current"] = 1
                        scrape_progress["stage"] = f"采集完成：{single_category}，共{len(info)}个商品"
                    add_log("scrape", f"采集[{single_category}]完成，共{len(info)}个商品")
                    from webhook import send_feishu
                    send_feishu("📦 数据采集完成", f"范围：[{single_category}]\n采集数量：{len(info)}条", color="green")
                elif scrape_mode == "incremental":
                    with scrape_lock:
                        scrape_progress["stage"] = "读取本地分类..."
                    local_cats = conn.execute("SELECT name FROM categories").fetchall()
                    cats = [{"name": r["name"]} for r in local_cats]
                    with scrape_lock:
                        scrape_progress["total"] = len(cats)
                    for i, cat in enumerate(cats):
                        with scrape_lock:
                            if not scrape_progress["running"]:
                                break
                        cat_name = cat["name"]
                        with scrape_lock:
                            scrape_progress["stage"] = f"增量 {cat_name}..."
                        existing_words = set(r[0] for r in conn.execute("SELECT word FROM goods WHERE category_name=?", (cat_name,)).fetchall())
                        kw_row = conn.execute("SELECT value FROM settings WHERE key=?", ("scrape_keywords",)).fetchone()
                        keywords = [k.strip() for k in (kw_row["value"] or "").split("\n") if k.strip()]
                        goods = scraper.get_goods_by_category(cat_name)
                        info = scraper.extract_goods_info(goods, cat_name)
                        added = 0
                        for item in info:
                            if item["淘口令"] in existing_words:
                                continue
                            title = item["商品标题"]
                            skip = ""
                            for kw in keywords:
                                if kw in title:
                                    skip = f"关键词过滤: {kw}"
                                    add_log("scrape", f"采集跳过 [{cat_name}] 「{title[:30]}」- 匹配关键词「{kw}」", "WARNING")
                                    break
                            cur = conn.execute(
                                "INSERT INTO goods (category_name, name, pic_url, word, jump_link, wb_short_url, sclick) "
                                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                                (item["分类"], item["商品标题"], item["图片链接"], item["淘口令"],
                                 item["跳转链接"], item["微博短链"], "")
                            )
                            if skip:
                                conn.execute("UPDATE goods SET skip_reason=? WHERE rowid=?", (skip, cur.lastrowid))
                            added += 1
                        conn.commit()
                        with scrape_lock:
                            scrape_progress["current"] = i + 1
                        time.sleep(0.3)
                    total_added = 0
                    for row in conn.execute("SELECT COUNT(*) FROM goods").fetchall():
                        total_added = 1
                    with scrape_lock:
                        scrape_progress["stage"] = "增量采集完成"
                    add_log("scrape", f"增量采集完成")

                elif scrape_mode == "local":
                    with scrape_lock:
                        scrape_progress["stage"] = "读取本地分类..."
                    local_cats = conn.execute("SELECT name FROM categories").fetchall()
                    cats = [{"name": r["name"]} for r in local_cats]
                    with scrape_lock:
                        scrape_progress["total"] = len(cats)
                    for i, cat in enumerate(cats):
                        with scrape_lock:
                            if not scrape_progress["running"]:
                                break
                        cat_name = cat["name"]
                        with scrape_lock:
                            scrape_progress["stage"] = f"采集 {cat_name}..."
                        old_converted = {}
                        for r in conn.execute("SELECT word, converted_word FROM goods WHERE category_name=? AND converted_word IS NOT NULL AND converted_word != ''", (cat_name,)).fetchall():
                            old_converted[r["word"]] = r["converted_word"]
                        kw_row = conn.execute("SELECT value FROM settings WHERE key=?", ("scrape_keywords",)).fetchone()
                        keywords = [k.strip() for k in (kw_row["value"] or "").split("\n") if k.strip()]
                        goods = scraper.get_goods_by_category(cat_name)
                        info = scraper.extract_goods_info(goods, cat_name)
                        for item in info[:]:
                            title = item["商品标题"]
                            for kw in keywords:
                                if kw in title:
                                    item["skip_reason"] = f"关键词过滤: {kw}"
                                    add_log("scrape", f"采集跳过 [{cat_name}] 「{title[:30]}」- 匹配关键词「{kw}」", "WARNING")
                                    break
                        conn.execute("DELETE FROM goods WHERE category_name=?", (cat_name,))
                        for item in info:
                            word = item["淘口令"]
                            saved = old_converted.get(word, "")
                            skip = item.get("skip_reason", "")
                            conn.execute(
                                "INSERT INTO goods (category_name, name, pic_url, word, jump_link, wb_short_url, sclick, converted_word, skip_reason) "
                                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                                (item["分类"], item["商品标题"], item["图片链接"], word,
                                 item["跳转链接"], item["微博短链"], "", saved, skip)
                            )
                        conn.commit()
                        with scrape_lock:
                            scrape_progress["current"] = i + 1
                        time.sleep(0.3)

                    with scrape_lock:
                        scrape_progress["stage"] = f"采集完成，共{len(cats)}个分类"
                    add_log("scrape", f"全量采集完成，共{len(cats)}个分类")
                    from webhook import send_feishu
                    send_feishu("📦 数据采集完成", f"范围：全部\n分类数：{len(cats)}个", color="green")
            except Exception as e:
                logging.error("采集出错: %s", e)
                with scrape_lock:
                    scrape_progress["stage"] = f"采集出错: {str(e)}"
                add_log("scrape", f"采集出错: {str(e)}", "ERROR")
                from webhook import notify_error
                notify_error("数据采集", str(e))
            finally:
                conn.close()
                with scrape_lock:
                    scrape_progress["running"] = False

        threading.Thread(target=task, daemon=True).start()
        msg = f"开始采集 {single_category}" if single_category else "采集任务已启动"
        return jsonify({"success": True, "message": msg})


@app.route("/api/scrape/progress")
def api_scrape_progress():
    with scrape_lock:
        return jsonify(dict(scrape_progress))


@app.route("/api/scrape/clear", methods=["POST"])
@api_login_required
def api_scrape_clear():
    conn = get_db()
    conn.execute("DELETE FROM goods")
    conn.execute("DELETE FROM categories")
    conn.commit()
    conn.close()
    add_log("scrape", "数据已清空", "WARNING")
    return jsonify({"success": True, "message": "数据已清空"})


@app.route("/api/scrape/stop", methods=["POST"])
def api_scrape_stop():
    with scrape_lock:
        scrape_progress["running"] = False
        scrape_progress["stage"] = "用户终止"
    add_log("scrape", "采集被用户终止", "WARNING")
    return jsonify({"success": True, "message": "已终止"})


@app.route("/api/search")
def api_search():
    keyword = request.args.get("keyword", "")
    page = int(request.args.get("page", 1))
    page_size = 20
    offset = (page - 1) * page_size
    if not keyword:
        return jsonify({"items": [], "total": 0, "page": 1})
    conn = get_db()
    try:
        total = conn.execute(
            "SELECT COUNT(*) FROM goods WHERE name LIKE ? AND (skip_reason IS NULL OR skip_reason = '')",
            (f"%{keyword}%",)
        ).fetchone()[0]
        rows = conn.execute(
            "SELECT * FROM goods WHERE name LIKE ? AND (skip_reason IS NULL OR skip_reason = '') ORDER BY id DESC LIMIT ? OFFSET ?",
            (f"%{keyword}%", page_size, offset)
        ).fetchall()
        conn.close()
        result = []
        for r in rows:
            result.append({
                "分类": r["category_name"],
                "商品标题": r["name"],
                "图片链接": r["pic_url"],
                "淘口令": r["word"],
                "跳转链接": r["jump_link"],
                "转链后": r["converted_word"] or "",
                "convert_error": r["convert_error"] or "",
            })
        return jsonify({"items": result, "total": total, "page": page})
    except Exception as e:
        logging.error("搜索失败: %s", e)
        conn.close()
        return jsonify({"items": [], "total": 0, "page": 1})


@app.route("/api/products/batch-reconvert", methods=["POST"])
@api_login_required
def api_products_batch_reconvert():
    import threading
    from miyuan import miyuan_extract_urls, miyuan_convert_batch, match_source, load_config, batch_progress, batch_progress_lock
    data = request.get_json() or {}
    ids = data.get("ids", [])
    if not ids:
        return jsonify({"success": False, "message": "请选择商品"})
    with batch_progress_lock:
        if batch_progress["running"]:
            return jsonify({"success": False, "message": "批量转链任务已在运行中"})

    def task():
        from miyuan import batch_progress as bp, batch_progress_lock as bpl
        with bpl:
            bp["running"] = True
            bp["current"] = 0
            bp["ok"] = 0
            bp["fail"] = 0
            bp["stage"] = "准备中..."

        conn = get_db()
        rows = conn.execute(
            f"SELECT id, name, word FROM goods WHERE id IN ({','.join('?' for _ in ids)})", ids
        ).fetchall()
        conn.close()
        total = len(rows)
        with bpl:
            bp["total"] = total

        batch_items = [(r["id"], r["word"].strip().rstrip("/")) for r in rows]
        texts = [w for _, w in batch_items]

        token = load_config().get("miyuan_token", "")
        provider = data.get("provider", "")
        if not provider:
            conn2 = get_db()
            pr_row = conn2.execute("SELECT value FROM settings WHERE key=?", ("convert_provider",)).fetchone()
            provider = (pr_row and pr_row["value"]) or "miyuan"
            conn2.close()

        from logs import add_log as al
        al("convert", f"批量转链开始: {total}条, 供应商={provider}")

        if provider == "miyuan":
            mapping, _, failures = miyuan_convert_batch(texts, token, check_running=False)
        else:
            from haodanku import convert_batch as hdk_convert
            mapping, failures = hdk_convert(texts)

        ok_count = 0
        for pid, key in batch_items:
            converted = mapping.get(key, "")
            if not converted:
                for src, tgt in mapping.items():
                    if match_source(src, key):
                        converted = tgt
                        break
            dc = get_db()
            if converted:
                dc.execute("UPDATE goods SET converted_word=?, convert_error=NULL WHERE id=?", (converted, pid))
                dc.commit()
                ok_count += 1
            else:
                err = next((f["reason"] for f in failures if f["text"] in [key, key.strip("/")] or key in f["text"]), "")
                if err:
                    dc.execute("UPDATE goods SET convert_error=? WHERE id=?", (err[:200], pid))
                    dc.commit()
            dc.close()
            with bpl:
                bp["current"] += 1
                bp["ok"] = ok_count
                bp["fail"] = bp["current"] - ok_count
                bp["stage"] = f"第{bp['current']}/{total}条"

        with bpl:
            bp["stage"] = f"完成: 成功{ok_count}条, 失败{total-ok_count}条"
        for f in failures:
            al("convert", f"批量转链失败: {f['text'][:40]}... 原因: {f['reason']}", "WARNING")
        al("convert", f"批量重新转链{total}条, 成功{ok_count}条")
        from webhook import send_feishu
        send_feishu("🔄 批量重新转链完成", f"总计: {total}条\n成功: {ok_count}条", color="green" if ok_count > 0 else "yellow")
        with bpl:
            bp["running"] = False

    threading.Thread(target=task, daemon=True).start()
    return jsonify({"success": True, "message": "批量转链任务已启动", "total": len(ids)})


@app.route("/api/products/batch-reconvert-progress")
@api_login_required
def api_products_batch_reconvert_progress():
    from miyuan import batch_progress, batch_progress_lock
    with batch_progress_lock:
        return jsonify(dict(batch_progress))


@app.route("/api/convert/progress")
def api_convert_progress():
    from miyuan import convert_progress_lock, convert_progress
    with convert_progress_lock:
        return jsonify(dict(convert_progress))


@app.route("/api/convert", methods=["POST"])
@api_login_required
def api_convert():
    from miyuan import start_convert
    data = request.get_json() or {}
    category = data.get("category", "")
    result = start_convert(DB_PATH, category=category or None)
    return jsonify(result)


@app.route("/api/convert/stop", methods=["POST"])
@api_login_required
def api_convert_stop():
    from miyuan import stop_convert
    return jsonify(stop_convert())


@app.route("/api/convert/status")
def api_convert_status():
    from miyuan import get_convert_status
    category = request.args.get("category", "")
    return jsonify(get_convert_status(DB_PATH, category=category or None))


@app.route("/api/products")
@api_login_required
def api_products():
    category = request.args.get("category", "")
    keyword = request.args.get("keyword", "")
    convert_status = request.args.get("convert_status", "")
    page = safe_int(request.args.get("page", 1), 1)
    page_size = safe_int(request.args.get("page_size", 50), 50)
    page_size = max(1, min(200, page_size))
    offset = (page - 1) * page_size

    conn = get_db()
    where = []
    params = []
    if category:
        where.append("category_name=?")
        params.append(category)
    if keyword:
        where.append("name LIKE ?")
        params.append(f"%{keyword}%")
    if convert_status == "converted":
        where.append("converted_word IS NOT NULL AND converted_word != ''")
    elif convert_status == "unconverted":
        where.append("(converted_word IS NULL OR converted_word = '') AND (convert_error IS NULL OR convert_error = '')")
    elif convert_status == "failed":
        where.append("convert_error IS NOT NULL AND convert_error != ''")
    elif convert_status == "skipped":
        where.append("skip_reason IS NOT NULL AND skip_reason != ''")

    convert_error = request.args.get("convert_error", "")
    if convert_error:
        where.append("convert_error LIKE ?")
        params.append(f"%{convert_error}%")

    where_clause = (" WHERE " + " AND ".join(where)) if where else ""

    try:
        count_row = conn.execute(f"SELECT COUNT(*) FROM goods{where_clause}", params).fetchone()
        total = count_row[0]

        rows = conn.execute(
            f"SELECT * FROM goods{where_clause} ORDER BY id DESC LIMIT ? OFFSET ?",
            params + [page_size, offset]
        ).fetchall()
        conn.close()

        items = []
        for r in rows:
            items.append({
                "id": r["id"],
                "category_name": r["category_name"],
                "name": r["name"],
                "pic_url": r["pic_url"],
                "word": r["word"],
                "jump_link": r["jump_link"],
                "converted_word": r["converted_word"],
                "convert_error": r["convert_error"] or "",
                "skip_reason": r["skip_reason"] or "",
            })
        return jsonify({"items": items, "total": total, "page": page, "page_size": page_size})
    except Exception as e:
        logging.error("查询商品失败: %s", e)
        conn.close()
        return jsonify({"items": [], "total": 0, "page": page, "page_size": page_size})


@app.route("/api/products/<int:product_id>", methods=["PUT", "DELETE"])
@api_login_required
def api_product_detail(product_id):
    conn = get_db()
    if request.method == "DELETE":
        conn.execute("DELETE FROM goods WHERE id=?", (product_id,))
        conn.commit()
        conn.close()
        add_log("product", f"删除商品#{product_id}")
        return jsonify({"success": True, "message": "已删除"})

    data = request.get_json()
    fields = {}
    for key in ["name", "category_name", "pic_url", "word", "jump_link", "converted_word", "convert_error"]:
        if key in data:
            fields[key] = data[key]
    if fields:
        set_clause = ", ".join(f"{k}=?" for k in fields)
        values = list(fields.values()) + [product_id]
        conn.execute(f"UPDATE goods SET {set_clause} WHERE id=?", values)
        conn.commit()
    conn.close()
    return jsonify({"success": True, "message": "已更新"})


@app.route("/api/products/batch-delete", methods=["POST"])
@api_login_required
def api_products_batch_delete():
    data = request.get_json()
    ids = data.get("ids", [])
    if not ids:
        return jsonify({"success": False, "message": "请选择商品"})
    placeholders = ",".join("?" for _ in ids)
    conn = get_db()
    conn.execute(f"DELETE FROM goods WHERE id IN ({placeholders})", ids)
    conn.commit()
    conn.close()
    add_log("product", f"批量删除{len(ids)}个商品")
    return jsonify({"success": True, "message": f"已删除{len(ids)}个商品"})


@app.route("/api/products/title-rules", methods=["GET", "POST"])
@api_login_required
def api_products_title_rules():
    if request.method == "POST":
        data = request.get_json() or {}
        rules = data.get("rules", [])
        conn = get_db()
        conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", ("title_rules", json.dumps(rules)))
        conn.commit()
        conn.close()
        return jsonify({"success": True, "message": "规则已保存"})
    conn = get_db()
    row = conn.execute("SELECT value FROM settings WHERE key=?", ("title_rules",)).fetchone()
    conn.close()
    try:
        rules = json.loads(row["value"]) if row else []
    except:
        rules = []
    return jsonify({"rules": rules})


@app.route("/api/products/apply-title-rules", methods=["POST"])
@api_login_required
def api_products_apply_title_rules():
    data = request.get_json() or {}
    ids = data.get("ids", None)

    conn = get_db()
    row = conn.execute("SELECT value FROM settings WHERE key=?", ("title_rules",)).fetchone()
    try:
        rules = json.loads(row["value"]) if row else []
    except:
        rules = []

    if not rules:
        conn.close()
        return jsonify({"success": False, "message": "请先配置标题修正规则"})

    if ids:
        rows = conn.execute(f"SELECT id, name FROM goods WHERE id IN ({','.join('?' for _ in ids)})", ids).fetchall()
    else:
        rows = conn.execute("SELECT id, name FROM goods").fetchall()

    changed = 0
    for r in rows:
        name = r["name"]
        new_name = name
        for rule in rules:
            sep = rule.get("separator", "")
            direction = rule.get("direction", "before")
            include_sep = rule.get("include_sep", True)
            if not sep or sep not in new_name:
                continue
            idx = new_name.index(sep)
            if direction == "before":
                end = idx + (len(sep) if include_sep else 0)
                new_name = new_name[end:].strip()
            else:
                start = idx + (len(sep) if not include_sep else 0)
                new_name = new_name[:start].strip()
            break
        if new_name != name:
            conn.execute("UPDATE goods SET name=? WHERE id=?", (new_name, r["id"]))
            changed += 1

    conn.commit()
    conn.close()
    add_log("product", f"标题修正完成：处理{len(rows)}条，修改{changed}条")
    return jsonify({"success": True, "message": f"处理{len(rows)}条，修改{changed}条", "total": len(rows), "changed": changed})


@app.route("/api/miyuan/token", methods=["GET", "POST"])
@api_login_required
def api_miyuan_token():
    from miyuan import get_token, set_token, verify_miyuan_token
    if request.method == "POST":
        data = request.get_json()
        token = data.get("token", "")
        if not token:
            return jsonify({"success": False, "message": "Token不能为空"}), 400
        set_token(token)
        valid = verify_miyuan_token(token)
        if valid:
            add_log("miyuan", "蜜源Token已更新并验证通过")
        else:
            add_log("miyuan", "蜜源Token已更新但验证失败", "WARNING")
        return jsonify({"success": True, "message": "Token已更新", "valid": valid})
    has, valid = get_token()
    return jsonify({"has_token": has, "valid": valid})


@app.route("/api/settings/miyuan-group-size", methods=["GET", "POST"])
@api_login_required
def api_settings_miyuan_group_size():
    if request.method == "POST":
        data = request.get_json() or {}
        val = data.get("value", "20")
        conn = get_db()
        conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", ("miyuan_group_size", str(val)))
        conn.commit()
        conn.close()
        add_log("miyuan", f"转链组大小已更新为{val}")
        return jsonify({"success": True, "message": "已更新"})
    conn = get_db()
    row = conn.execute("SELECT value FROM settings WHERE key=?", ("miyuan_group_size",)).fetchone()
    conn.close()
    return jsonify({"value": int(row["value"]) if row else 20})


@app.route("/api/settings/miyuan-batch-delay", methods=["GET", "POST"])
@api_login_required
def api_settings_miyuan_batch_delay():
    if request.method == "POST":
        data = request.get_json() or {}
        val = data.get("value", "3")
        conn = get_db()
        conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", ("miyuan_batch_delay", str(val)))
        conn.commit()
        conn.close()
        return jsonify({"success": True, "message": "已更新"})
    conn = get_db()
    row = conn.execute("SELECT value FROM settings WHERE key=?", ("miyuan_batch_delay",)).fetchone()
    conn.close()
    return jsonify({"value": int(row["value"]) if row else 3})


@app.route("/api/settings/convert-provider", methods=["GET", "POST"])
@api_login_required
def api_settings_convert_provider():
    if request.method == "POST":
        data = request.get_json() or {}
        provider = data.get("value", "miyuan")
        if provider not in ("miyuan", "haodanku"):
            return jsonify({"success": False, "message": "无效供应商"})
        conn = get_db()
        conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", ("convert_provider", provider))
        conn.commit()
        conn.close()
        return jsonify({"success": True, "message": "转链接口已切换"})
    conn = get_db()
    row = conn.execute("SELECT value FROM settings WHERE key=?", ("convert_provider",)).fetchone()
    conn.close()
    return jsonify({"value": row["value"] if row else "miyuan"})




@app.route("/api/settings/scrape-keywords", methods=["GET", "POST"])
@api_login_required
def api_settings_scrape_keywords():
    if request.method == "POST":
        data = request.get_json() or {}
        keywords = data.get("keywords", "")
        conn = get_db()
        conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", ("scrape_keywords", keywords))
        conn.commit()
        conn.close()
        add_log("scrape", f"关键词过滤已更新")
        return jsonify({"success": True, "message": "已更新"})
    conn = get_db()
    row = conn.execute("SELECT value FROM settings WHERE key=?", ("scrape_keywords",)).fetchone()
    conn.close()
    return jsonify({"keywords": row["value"] if row else ""})


@app.route("/api/settings/quick-buttons", methods=["GET", "POST"])
def api_settings_quick_buttons():
    if request.method == "POST":
        if not session.get("admin_logged_in"):
            return jsonify({"success": False, "message": "未登录"}), 401
        data = request.get_json() or {}
        buttons = data.get("buttons", [])
        conn = get_db()
        conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", ("quick_buttons", json.dumps(buttons)))
        conn.commit()
        conn.close()
        return jsonify({"success": True, "message": "已保存"})
    conn = get_db()
    row = conn.execute("SELECT value FROM settings WHERE key=?", ("quick_buttons",)).fetchone()
    conn.close()
    try:
        btns = json.loads(row["value"]) if row else []
    except:
        btns = []
    return jsonify({"buttons": btns})


@app.route("/api/settings/auto-task", methods=["GET", "POST"])
@api_login_required
def api_settings_auto_task():
    global auto_task_busy
    if request.method == "POST":
        data = request.get_json() or {}
        enabled = "1" if data.get("enabled") else "0"
        if enabled == "0" and auto_task_busy:
            return jsonify({"success": True, "busy": True, "message": "任务进行中，执行完毕后自动停止"})
        conn = get_db()
        conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", ("auto_task_enabled", enabled))
        conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", ("auto_task_interval", str(int(data.get("interval", 60)))))
        conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", ("auto_task_scope", data.get("scope", "all")))
        conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", ("auto_task_selected_cats", json.dumps(data.get("selected_cats", []))))
        conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", ("auto_task_mode", data.get("mode", "full")))
        conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", ("auto_task_convert", "1" if data.get("do_convert") else "0"))
        conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", ("auto_task_schedule", data.get("schedule", "interval")))
        conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", ("auto_task_fixed_time", data.get("fixed_time", "03:00")))
        conn.commit()
        conn.close()
        status = "开启" if enabled == "1" else "关闭"
        add_log("auto_task", f"自动任务{status}")
        return jsonify({"success": True, "message": f"自动任务已{status}"})
    conn = get_db()
    enabled = conn.execute("SELECT value FROM settings WHERE key=?", ("auto_task_enabled",)).fetchone()
    interval = conn.execute("SELECT value FROM settings WHERE key=?", ("auto_task_interval",)).fetchone()
    scope = conn.execute("SELECT value FROM settings WHERE key=?", ("auto_task_scope",)).fetchone()
    selected = conn.execute("SELECT value FROM settings WHERE key=?", ("auto_task_selected_cats",)).fetchone()
    mode = conn.execute("SELECT value FROM settings WHERE key=?", ("auto_task_mode",)).fetchone()
    do_convert = conn.execute("SELECT value FROM settings WHERE key=?", ("auto_task_convert",)).fetchone()
    schedule = conn.execute("SELECT value FROM settings WHERE key=?", ("auto_task_schedule",)).fetchone()
    fixed_time = conn.execute("SELECT value FROM settings WHERE key=?", ("auto_task_fixed_time",)).fetchone()
    last_run = conn.execute("SELECT value FROM settings WHERE key=?", ("auto_task_last_run",)).fetchone()
    last_result = conn.execute("SELECT value FROM settings WHERE key=?", ("auto_task_last_result",)).fetchone()
    conn.close()
    try:
        sc = json.loads(selected["value"]) if selected else []
    except:
        sc = []
    lr = last_run["value"] if last_run else "0"
    return jsonify({
        "enabled": (enabled and enabled["value"] == "1") or False,
        "interval": int(interval["value"]) if interval else 60,
        "scope": (scope and scope["value"]) or "all",
        "selected_cats": sc,
        "mode": (mode and mode["value"]) or "full",
        "do_convert": (do_convert and do_convert["value"] == "1") or False,
        "schedule": (schedule and schedule["value"]) or "interval",
        "fixed_time": (fixed_time and fixed_time["value"]) or "03:00",
        "last_run": lr,
        "last_result": (last_result and last_result["value"]) or "",
        "busy": auto_task_busy,
    })


@app.route("/api/settings/webhook", methods=["GET", "POST"])
@api_login_required
def api_settings_webhook():
    if request.method == "POST":
        data = request.get_json() or {}
        enabled = "1" if data.get("enabled") else "0"
        url = data.get("url", "")
        events = data.get("events", {"category":True,"scrape":True,"convert":True})
        conn = get_db()
        conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", ("webhook_enabled", enabled))
        conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", ("webhook_url", url))
        conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", ("webhook_events", json.dumps(events)))
        conn.commit()
        conn.close()
        status = "开启" if enabled == "1" else "关闭"
        add_log("system", f"Webhook已{status}")
        return jsonify({"success": True, "message": f"Webhook已{status}"})
    conn = get_db()
    enabled = conn.execute("SELECT value FROM settings WHERE key=?", ("webhook_enabled",)).fetchone()
    url = conn.execute("SELECT value FROM settings WHERE key=?", ("webhook_url",)).fetchone()
    events = conn.execute("SELECT value FROM settings WHERE key=?", ("webhook_events",)).fetchone()
    conn.close()
    try:
        ev = json.loads(events["value"]) if events else {"category":True,"scrape":True,"convert":True}
    except:
        ev = {"category":True,"scrape":True,"convert":True}
    return jsonify({
        "enabled": (enabled and enabled["value"] == "1") or False,
        "url": (url and url["value"]) or "",
        "events": ev
    })


@app.route("/api/webhook/test", methods=["POST"])
@api_login_required
def api_webhook_test():
    from webhook import send_feishu, get_webhook_config
    cfg = get_webhook_config()
    if not cfg["url"]:
        return jsonify({"success": False, "message": "未配置 Webhook URL"})
    try:
        send_feishu("🔔 测试通知", "这是一条测试消息\n\n如果你的收到这条消息，说明 Webhook 配置正确！", color="green")
        return jsonify({"success": True, "message": "测试通知已发送"})
    except Exception as e:
        return jsonify({"success": False, "message": f"发送失败: {str(e)}"})


@app.route("/api/settings/notice", methods=["GET", "POST"])
def api_settings_notice():
    if request.method == "POST":
        if not session.get("admin_logged_in"):
            return jsonify({"success": False, "message": "未登录"}), 401
        data = request.get_json() or {}
        text = data.get("text", "")
        conn = get_db()
        conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", ("notice", text))
        conn.commit()
        conn.close()
        add_log("system", "公告已更新")
        return jsonify({"success": True, "message": "公告已更新"})
    conn = get_db()
    row = conn.execute("SELECT value FROM settings WHERE key=?", ("notice",)).fetchone()
    conn.close()
    return jsonify({"text": row["value"] if row else ""})


@app.route("/api/products/convert-errors")
@api_login_required
def api_products_convert_errors():
    conn = get_db()
    rows = conn.execute(
        "SELECT DISTINCT convert_error FROM goods WHERE convert_error IS NOT NULL AND convert_error != '' ORDER BY convert_error"
    ).fetchall()
    conn.close()
    return jsonify([r["convert_error"] for r in rows])


@app.route("/api/logs")
@api_login_required
def api_logs():
    limit = safe_int(request.args.get("limit", 50), 50)
    limit = max(1, min(200, limit))
    page = safe_int(request.args.get("page", 1), 1)
    offset = (page - 1) * limit
    category = request.args.get("category", "") or None
    start_date = request.args.get("start_date", "") or None
    end_date = request.args.get("end_date", "") or None
    logs, total = get_logs(limit=limit, offset=offset, category=category, start_date=start_date, end_date=end_date)
    return jsonify({"items": logs, "total": total, "page": page})


if __name__ == "__main__":
    debug_mode = os.environ.get("FLASK_DEBUG", "1") == "1"
    app.run(host="0.0.0.0", port=8080, debug=debug_mode, use_reloader=debug_mode)
