# 蜜源转链 API 文档

## 概述

提供淘口令/电商链接转链功能，基于蜜源（gzmiyuan.com）接口实现。支持识别淘口令、京东短链、蜜源链接、淘宝/天猫商品链接等格式，转换为推广链接。

**Base URL**: `http://your-server:5001`

**鉴权方式**: `Authorization: Bearer <API_TOKEN>`（管理后台 API Token）

---

## 通用鉴权

所有 `/api/admin/*` 接口需在 Header 中携带 Token：

```http
Authorization: Bearer <api_token>
```

Token 通过 `secrets.token_hex(16)` 生成，存储在服务端 `server.py` 同级目录下的 `.api_token` 文件中（首次运行自动生成）。

---

## 接口列表

### 1. 启动批量转链

异步启动批量转链任务，遍历数据库中所有未转链的商品（`msg_type IN (0,2)` 且 `converted_text` 为空），提取链接并调用蜜源接口转换。

```
POST /api/admin/convert-links
Authorization: Bearer <token>
```

**响应示例**：

```json
{
  "success": true,
  "message": "转链任务已启动"
}
```

**说明**：
- 任务在后台线程异步执行，通过 `convert-progress` 轮询进度
- 每个蜜源 Token 的 `inviteCode` 固定为 `DD4C2A`
- 每次最多处理 30 个链接为一批，每批内每 6 个一组调用 API
- 支持「极速/快速/安全」三种风险模式，控制请求间隔
- 超过 10 分钟未完成视为卡死，自动允许新任务
- 任务执行中再次调用会返回 `{"success": false, "message": "转链任务已在运行中"}`

**风险模式间隔**：

| 模式 | batch_delay (秒) | group_delay (秒) |
|------|-------------------|-------------------|
| lightning（极速） | 1~1 | 5~5 |
| fast（快速） | 2~2 | 30~30 |
| 其他（安全） | 1~1 | 5~5 |

---

### 2. 查询转链进度

```
GET /api/admin/convert-progress
Authorization: Bearer <token>
```

**响应示例**：

```json
{
  "running": true,
  "current": 12,
  "total": 100,
  "stage": "更新数据库 12/100",
  "started_at": 1717400000.0
}
```

**字段说明**：

| 字段 | 类型 | 说明 |
|------|------|------|
| `running` | bool | 是否正在运行 |
| `current` | int | 当前处理进度 |
| `total` | int | 总数 |
| `stage` | string | 阶段描述（准备中/转链中/更新数据库 X/Y/完成信息） |
| `started_at` | float | 启动时间戳（秒） |

**stage 取值**：

- `准备中` — 正在查询数据库
- `转链中` — 正在调用蜜源 API
- `更新数据库 X/Y` — 正在回写数据库
- `无可转链链接` — 完成，没有发现可转链的链接
- `用户终止` — 用户手动终止
- 其他 — 完成提示或错误信息

---

### 3. 终止转链任务

```
POST /api/admin/convert-stop
Authorization: Bearer <token>
```

**响应示例**：

```json
{
  "success": true,
  "message": "转链已终止"
}
```

**说明**：设置 `running = false`，工作线程在下一轮循环检查时自动退出。

---

### 4. 获取转链统计

```
GET /api/admin/convert-status
Authorization: Bearer <token>
```

**响应示例**：

```json
{
  "total": 500,
  "converted": 320,
  "pending": 180,
  "failures": 12
}
```

| 字段 | 说明 |
|------|------|
| `total` | 所有商品总数（msg_type 0/2 且有内容） |
| `converted` | 已转链数 |
| `pending` | 待转链数 |
| `failures` | 失败商品数（DISTINCT product_id） |

---

### 5. 设置蜜源 Token

```
POST /api/admin/miyuan-token
Authorization: Bearer <token>
Content-Type: application/json

{
  "token": "your_miyuan_token_here"
}
```

**响应示例**：

```json
{
  "success": true,
  "message": "Token 已更新",
  "valid": true
}
```

**说明**：
- Token 持久化到 `~/.miyuan/config.json`
- 设置后自动验证 Token 有效性（调用蜜源 API 测试）
- `valid` 字段表示 Token 是否通过验证
- Token 为空时返回 400

---

### 6. 查询蜜源 Token 状态

```
GET /api/admin/miyuan-token
Authorization: Bearer <token>
```

**响应示例**：

```json
{
  "has_token": true,
  "valid": true
}
```

| 字段 | 类型 | 说明 |
|------|------|------|
| `has_token` | bool | 是否配置了 Token |
| `valid` | bool | Token 是否有效（调用蜜源 API 验证） |

---

### 7. 单个商品重新转链

```
POST /api/admin/product/<product_id>/reconvert
Authorization: Bearer <token>
```

**参数**：`product_id` — 商品 ID（整数）

**响应示例**：

```json
{
  "success": true,
  "message": "转链完成：成功 1 个，失败 0 个",
  "converted_text": "转链后的文本内容...",
  "ok": 1,
  "fail": 0
}
```

**说明**：
- 直接返回转链结果（同步调用）
- 自动更新数据库 `converted_text` 字段
- 清除该商品旧的失败记录
- 无可转链链接时返回 `converted_text: ""`

---

### 8. 查询转链失败记录

```
GET /api/admin/convert-failures
Authorization: Bearer <token>
```

**响应示例**：

```json
[
  {
    "id": 1,
    "product_id": 123,
    "original_url": "/ CZ1619 xxxxx/",
    "reason": "API 无结果",
    "created_at": "2025-06-03 12:00:00"
  }
]
```

---

### 9. 清除失败记录

```
POST /api/admin/convert-failures/clear
Authorization: Bearer <token>
```

**响应**：

```json
{ "success": true, "message": "失败记录已清空" }
```

---

## 支持的链接格式

批量转链时自动识别以下 6 种格式，提取后统一提交蜜源转换：

| # | 格式 | 正则 | 示例 |
|---|------|------|------|
| 1 | 淘口令（斜杠包裹） | `/\s*[A-Za-z0-9]+\s+[A-Za-z0-9]+/` | `/ CZ1619 xxxxx/` `/ HU293 xxxxx/` |
| 2 | 淘口令（括号包裹） | `[(（]\s*[A-Za-z0-9]+\s+[A-Za-z0-9]+[)）]/` | `( CZ3457 xxxxx)/` `（ HU293 xxxxx）/` |
| 3 | 淘口令（数字签名） | `\d+:/[A-Za-z0-9]+£\s*[A-Za-z0-9]+` | `666:/xxx£ xxx` |
| 4 | 京东短链 | `https?://u\.jd\.com/[A-Za-z0-9]+` | `https://u.jd.com/xxx` |
| 5 | 蜜源链接 | `https?://[a-z]+\.my22\.[a-z]+/[A-Za-z0-9]+` | `https://y.my22.cc/xxx` |
| 6 | 淘宝/天猫链接 | `https?://(?:item\.taobao\.com\|detail\.tmall\.com\|uland\.taobao\.com)/[^\s)）】》]+` | `https://item.taobao.com/xxx` |

**排除域名**：`jc.my22.info`、`gz.my22.fun`（不转链）

---

## 调用示例（curl）

```bash
# 1. 启动转链
curl -X POST http://localhost:5001/api/admin/convert-links \
  -H "Authorization: Bearer xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx"

# 2. 轮询进度
curl -s http://localhost:5001/api/admin/convert-progress \
  -H "Authorization: Bearer xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx"

# 3. 获取统计
curl -s http://localhost:5001/api/admin/convert-status \
  -H "Authorization: Bearer xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx"

# 4. 设置 Token
curl -X POST http://localhost:5001/api/admin/miyuan-token \
  -H "Authorization: Bearer xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx" \
  -H "Content-Type: application/json" \
  -d '{"token": "your_miyuan_token"}'

# 5. 单个商品重新转链
curl -X POST http://localhost:5001/api/admin/product/42/reconvert \
  -H "Authorization: Bearer xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx"
```

---

## 后端实现说明

### 批量转链流程

```
启动转链
  ↓
查询所有未转链商品 (msg_type 0/2, converted_text IS NULL)
  ↓
miyuan_extract_urls() 逐条提取链接
  ↓
链接去重 → miyuan_convert_batch()
  ├─ 每 30 个一组
  ├─ 每 6 个一批调蜜源 API
  ├─ 风险模式控制间隔
  └─ 检查终止标志
  ↓
mapping = {原链接: 转链后链接}
  ↓
逐条回写数据库 converted_text（替换原文本中的链接）
  ↓
记录失败链接到 convert_failures 表
```

### 蜜源 API 调用

```http
POST https://api.gzmiyuan.com/gw/api/goods/turn/batch/extra/additional
Content-Type: application/json

{
  "content": "链接1\n链接2\n链接3\n链接4\n链接5\n链接6",
  "type": 1,
  "inviteCode": "DD4C2A"
}
```

**Headers**（动态生成，AES 加密 Token）：

| Header | 说明 |
|--------|------|
| `token` | AES-CBC 加密后的 Token（base64） |
| `timestamp` | 毫秒级时间戳 |
| `nonce` | MD5(timestamp + random) |
| `rand_str` | 随机 0-999 |
| `version` | `1.0.0` |
| `versionCode` | `6650` |

**加密方式**：AES-CBC，Key = MD5(timestamp + nonce)[:16]，IV = `1020304050607080`

---

## 响应码

| HTTP 状态码 | 说明 |
|-------------|------|
| 200 | 请求成功 |
| 400 | 参数错误（如 Token 为空） |
| 403 | Forbidden（Token 无效/未携带） |
| 429 | 请求频率超限 |
| 500 | 服务端错误 |
