# 直播预告网站部署教程（1Panel 版）

---

## 一、环境准备

服务器要求：
- 已安装 1Panel 面板
- Python 3.8+（`python3 --version` 确认）
- 域名已解析到服务器 IP

---

## 二、上传项目文件

**方式一：1Panel 文件管理**
1Panel → **文件** → 进入站点目录 `/opt/1panel/www/sites/你的域名.com/`
上传 `zhibohk-deploy.tar.gz`，解压

**方式二：SCP 命令**
```bash
scp ~/Desktop/zhibohk-deploy.tar.gz root@你的服务器IP:/opt/1panel/www/sites/你的域名.com/
ssh root@你的服务器IP
cd /opt/1panel/www/sites/你的域名.com
tar xzf zhibohk-deploy.tar.gz --strip-components=1
```

解压后清理：
```bash
rm -f ._* zhibohk-deploy.tar.gz
rm -rf zhibohk
```

确认文件：
```bash
ls -la
# 应有: app.py config.py logs.py miyuan.py scraper.py templates/ static/ venv/
```

---

## 三、创建 Python 虚拟环境

```bash
cd /opt/1panel/www/sites/你的域名.com
python3 -m venv venv
source venv/bin/activate
pip install flask requests pycryptodome
```

验证安装：
```bash
venv/bin/pip list | grep -iE "flask|requests|pycrypto"
# 应显示 Flask 3.x, requests 2.x, pycryptodome 3.x
```

---

## 四、配置 1Panel 反向代理

1Panel → **网站** → **创建** → **反向代理**

| 字段 | 填法 |
|------|------|
| 域名 | `你的域名.com`（换成你的域名） |
| 端口 | 留空 |
| 代理地址 | `http://127.0.0.1:8080` |

其他默认，点**确定**。

> 如果创建报错提示 `/www/sites/你的域名.com/log/` 不存在（或其他站点问题），先在服务器终端执行：
> ```bash
> mkdir -p /www/sites/你的域名.com/log
> docker restart 1Panel-openresty-7HXT
> ```
> 然后重试。

---

## 五、设置进程守护（保活）

1Panel → **工具箱** → **进程守护** → **添加**

| 字段 | 填法 |
|------|------|
| 名称 | `zhibohk` |
| 启动命令 | `/opt/1panel/www/sites/你的域名.com/venv/bin/python /opt/1panel/www/sites/你的域名.com/app.py` |
| 工作目录 | `/opt/1panel/www/sites/你的域名.com` |
| 运行用户 | `root` |
| 开机自启 | 开启 |

保存后点**启动**，状态显示绿色 `running` 即成功。

---

## 六、验证访问

| 页面 | 地址 |
|------|------|
| 前台首页 | `https://你的域名/` |
| 后台管理 | `https://你的域名/yang` |
| 登录密码 | 通过环境变量 `ADMIN_PASSWORD` 设置 |

---

## 常见问题

**502 Bad Gateway**
→ 进程守护是否 running？手动执行启动命令测试：
```bash
/opt/1panel/www/sites/你的域名.com/venv/bin/python /opt/1panel/www/sites/你的域名.com/app.py
```

**端口被占用**
```bash
ss -tlnp | grep 8080
kill -9 进程PID
```

**蜜源 Token 配置**
→ 后台 → Token 设置，填入 Token 保存

**修改密码**
→ 设置环境变量 `ADMIN_PASSWORD` 后重启进程守护；或编辑 `app.py` 同级的 `.config/config.json`，替换 `password_hash` 值后重启进程守护
