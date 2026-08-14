import json
import os
import hashlib
import bcrypt

CONFIG_DIR = os.path.join(os.path.dirname(__file__), ".config")
CONFIG_FILE = os.path.join(CONFIG_DIR, "config.json")
PASSWORD = os.environ.get("ADMIN_PASSWORD", "admin123456")


def ensure_config():
    if not os.path.exists(CONFIG_FILE):
        os.makedirs(CONFIG_DIR, exist_ok=True)
        salt = bcrypt.gensalt(rounds=12)
        password_hash = bcrypt.hashpw(PASSWORD.encode(), salt).decode()
        default = {
            "password_hash": password_hash,
            "session_secret": os.urandom(24).hex(),
        }
        with open(CONFIG_FILE, "w") as f:
            json.dump(default, f, indent=2)
        return default
    with open(CONFIG_FILE, "r") as f:
        return json.load(f)


def verify_password(password):
    cfg = ensure_config()
    stored = cfg.get("password_hash", "")
    if not stored:
        return False
    # 兼容旧版 SHA256 hash
    if stored.startswith("$2b$") or stored.startswith("$2a$"):
        try:
            return bcrypt.checkpw(password.encode(), stored.encode())
        except Exception:
            return False
    # 旧版 SHA256 → 升级为 bcrypt
    if hashlib.sha256(password.encode()).hexdigest() == stored:
        salt = bcrypt.gensalt(rounds=12)
        cfg["password_hash"] = bcrypt.hashpw(password.encode(), salt).decode()
        save_config(cfg)
        return True
    return False


def save_config(data):
    os.makedirs(CONFIG_DIR, exist_ok=True)
    with open(CONFIG_FILE, "w") as f:
        json.dump(data, f, indent=2)
