# Rsync + SSH 密钥实时同步部署

---

## 第一步：本地生成 SSH 密钥（Mac）

```bash
# 生成密钥（一路回车）
ssh-keygen -t ed25519 -f ~/.ssh/zhibohk -N ""
```

## 第二步：上传公钥到服务器

```bash
# 把公钥追加到服务器 authorized_keys
ssh-copy-id -i ~/.ssh/zhibohk.pub root@你的服务器IP

# 如果没有 ssh-copy-id，手动执行：
cat ~/.ssh/zhibohk.pub | ssh root@你的服务器IP "mkdir -p ~/.ssh && cat >> ~/.ssh/authorized_keys"
```

测试免密登录：
```bash
ssh -i ~/.ssh/zhibohk root@你的服务器IP "echo 登录成功"
```

## 第三步：首次全量同步

```bash
rsync -avz --delete \
  --exclude='venv' \
  --exclude='.config' \
  --exclude='zhibohk.db' \
  --exclude='.DS_Store' \
  --exclude='__pycache__' \
  -e "ssh -i ~/.ssh/zhibohk" \
  本地项目路径/zhibohk/ \
  root@你的服务器IP:/opt/1panel/www/sites/你的域名.com/
```

## 第四步：安装监听工具，实现保存即同步

```bash
brew install fswatch
```

创建同步脚本 `本地项目路径/zhibohk/sync.sh`：

```bash
#!/bin/bash
rsync -avz --delete \
  --exclude='venv' \
  --exclude='.config' \
  --exclude='zhibohk.db' \
  --exclude='.DS_Store' \
  --exclude='__pycache__' \
  -e "ssh -i ~/.ssh/zhibohk" \
  本地项目路径/zhibohk/ \
  root@你的服务器IP:/opt/1panel/www/sites/你的域名.com/ && \
ssh -i ~/.ssh/zhibohk root@你的服务器IP "supervisorctl restart zhibohk"
```

加执行权限：
```bash
chmod +x 本地项目路径/zhibohk/sync.sh
```

启动监听（开一个新终端窗口运行，保持不关）：
```bash
fswatch -o 本地项目路径/zhibohk --exclude='/.git' --exclude='/venv' --exclude='/.config' --exclude='zhibohk.db' --exclude='.DS_Store' | while read; do
  本地项目路径/zhibohk/sync.sh
done
```

以后每次在本地保存文件，自动同步到服务器并重启服务。

> 如果服务器进程守护用的是 1Panel 不是 supervisorctl，把重启命令改成：
> ```bash
> ssh -i ~/.ssh/zhibohk root@你的服务器IP "docker restart 1Panel-openresty-7HXT"
> ```
> 或者登录 1Panel 手动重启进程守护。
