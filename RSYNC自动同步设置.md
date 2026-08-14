# macOS 后台自动同步设置（LaunchAgent）

## 前置条件

已经完成 SSH 密钥配置和首次同步（之前步骤已做）

---

## 第一步：确认文件都在

```bash
ls -la ~/.ssh/zhibohk          # 私钥
ls -la ~/.ssh/zhibohk.pub      # 公钥
ls -la 本地项目路径/zhibohk/sync.sh  # 同步脚本
```

如果 `sync.sh` 不在，重新创建：

```bash
cat > 本地项目路径/zhibohk/sync.sh << 'SCRIPT'
#!/bin/bash
rsync -avz --delete \
  --exclude='venv' \
  --exclude='.config' \
  --exclude='zhibohk.db' \
  --exclude='.DS_Store' \
  --exclude='__pycache__' \
  -e "ssh -i ~/.ssh/zhibohk" \
  本地项目路径/zhibohk/ \
  root@你的服务器IP:/opt/1panel/www/sites/你的域名.com/
ssh -i ~/.ssh/zhibohk root@你的服务器IP "supervisorctl restart zhibohk" 2>/dev/null || \
ssh -i ~/.ssh/zhibohk root@你的服务器IP "docker restart 1Panel-openresty-7HXT" 2>/dev/null || \
echo "请手动重启 1Panel 进程守护"
SCRIPT
chmod +x 本地项目路径/zhibohk/sync.sh
```

## 第二步：创建标记文件

```bash
touch 本地项目路径/zhibohk/.last_sync
```

## 第三步：注册为后台服务

```bash
cat > ~/Library/LaunchAgents/com.zhibohk.sync.plist << 'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>com.zhibohk.sync</string>
    <key>ProgramArguments</key>
    <array>
        <string>/bin/bash</string>
        <string>-c</string>
        <string>cd 本地项目路径/zhibohk && while true; do find . -newer .last_sync -type f ! -path './venv/*' ! -path './.config/*' ! -path './zhibohk.db' ! -path './.DS_Store' ! -path './__pycache__/*' ! -path './.git/*' 2>/dev/null | grep -q . && { ./sync.sh; touch .last_sync; }; sleep 3; done</string>
    </array>
    <key>RunAtLoad</key>
    <true/>
    <key>KeepAlive</key>
    <true/>
    <key>StandardOutPath</key>
    <string>/tmp/zhibohk-sync.log</string>
    <key>StandardErrorPath</key>
    <string>/tmp/zhibohk-sync.log</string>
</dict>
</plist>
PLIST
```

## 第四步：启动服务

```bash
launchctl load ~/Library/LaunchAgents/com.zhibohk.sync.plist
```

## 第五步：验证是否运行

```bash
launchctl list | grep zhibohk
# 如果看到类似 "com.zhibohk.sync" 就成功了

# 查看日志
cat /tmp/zhibohk-sync.log
```

## 第六步：测试自动同步

改一下本地的任意文件保存，等几秒后查看日志：

```bash
cat /tmp/zhibohk-sync.log
```

如果看到 `Transfer starting` 字样就说明同步正常。

---

## 常用命令

```bash
# 停止服务（不再自动同步）
launchctl unload ~/Library/LaunchAgents/com.zhibohk.sync.plist

# 手动同步一次
本地项目路径/zhibohk/sync.sh

# 查看最近同步记录
tail -20 /tmp/zhibohk-sync.log

# 重启服务
launchctl unload ~/Library/LaunchAgents/com.zhibohk.sync.plist
launchctl load ~/Library/LaunchAgents/com.zhibohk.sync.plist
```

## 原理

- 每 3 秒检测项目文件是否有修改
- 检测到修改后自动执行 `sync.sh`（rsync 同步到服务器）
- 同步完成后自动重启服务器进程守护
- Mac 开机自启，无需任何手动操作
