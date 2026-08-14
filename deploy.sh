#!/bin/bash
set -e

REMOTE="${REMOTE_SERVER:-root@你的服务器IP}"
PORT="22"
PATH_REMOTE="${REMOTE_PATH:-/opt/1panel/www/sites/你的域名.com}"
LOCAL=$(cd "$(dirname "$0")" && pwd)

rsync -avz --delete \
  -e "ssh -p $PORT" \
  --exclude="zhibohk.db" \
  --exclude="__pycache__" \
  --exclude="*.pyc" \
  --exclude=".config" \
  --exclude="deploy.sh" \
  --exclude="venv" \
  "$LOCAL/" "$REMOTE:$PATH_REMOTE/"

echo "✓ 同步完成"

echo "→ 正在远程重启服务..."
ssh -p "$PORT" "$REMOTE" "supervisorctl restart zhibohk:zhibohk_00"
echo "✓ 服务已重启"
