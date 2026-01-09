# API 参考文档

## 目录

1. [REST API](#1-rest-api)
2. [WebSocket 协议](#2-websocket-协议)
3. [数据结构](#3-数据结构)

---

## 1. REST API

### 基础信息

- **Base URL**: `http://{server}:8705/api`
- **Content-Type**: `application/json`

### 1.1 健康检查

```http
GET /api/health
```

**响应:**

```json
{
  "status": "ok",
  "agents_connected": 1,
  "timestamp": "2026-01-08T10:00:00"
}
```

### 1.2 获取任务列表

```http
GET /api/tasks
```

**查询参数:**

| 参数 | 类型 | 说明 |
|------|------|------|
| `status` | string | 按状态过滤 (NEW/PENDING_CONFIRM/NOTIFIED_DRIVER/MANUAL/FAILED/COMPLETED) |
| `limit` | int | 返回数量限制 (默认 50) |
| `offset` | int | 偏移量 (默认 0) |

**响应:**

```json
{
  "tasks": [
    {
      "task_id": "T20250108-ABCD",
      "status": "NOTIFIED_DRIVER",
      "origin": "北京市朝阳区XX物流园",
      "destination": "上海市浦东新区YY仓库",
      "cargo": "钢材",
      "weight": "20吨",
      "time": "明早9点",
      "sender": "张经理",
      "created_at": "2026-01-08T10:00:00",
      "updated_at": "2026-01-08T10:05:00"
    }
  ],
  "total": 1
}
```

### 1.3 获取单个任务

```http
GET /api/tasks/{task_id}
```

**响应:**

```json
{
  "task_id": "T20250108-ABCD",
  "status": "NOTIFIED_DRIVER",
  "origin": "北京市朝阳区XX物流园",
  "destination": "上海市浦东新区YY仓库",
  "cargo": "钢材",
  "weight": "20吨",
  "time": "明早9点",
  "raw_message": "@调度代理 调度：明早9点...",
  "sender": "张经理",
  "chat_name": "客户调度群",
  "confidence": 0.95,
  "created_at": "2026-01-08T10:00:00",
  "updated_at": "2026-01-08T10:05:00"
}
```

### 1.4 获取任务事件

```http
GET /api/tasks/{task_id}/events
```

**响应:**

```json
{
  "events": [
    {
      "event_id": "evt-001",
      "task_id": "T20250108-ABCD",
      "event_type": "CREATED",
      "details": "任务创建",
      "created_at": "2026-01-08T10:00:00"
    },
    {
      "event_id": "evt-002",
      "task_id": "T20250108-ABCD",
      "event_type": "NOTIFIED_DRIVER",
      "details": "已通知司机群",
      "created_at": "2026-01-08T10:05:00"
    }
  ]
}
```

### 1.5 获取已连接的 Agent

```http
GET /api/agents
```

**响应:**

```json
{
  "agents": [
    {
      "agent_id": "agent-001",
      "connected_at": "2026-01-08T09:00:00",
      "wechat_running": true,
      "capabilities": {
        "has_uia": true,
        "has_pywinauto": true,
        "can_screenshot": true
      }
    }
  ]
}
```

### 1.6 更新任务状态

```http
PATCH /api/tasks/{task_id}/status
```

**请求体:**

```json
{
  "status": "COMPLETED"
}
```

**响应:**

```json
{
  "success": true,
  "task_id": "T20250108-ABCD",
  "old_status": "NOTIFIED_DRIVER",
  "new_status": "COMPLETED"
}
```

---

## 2. WebSocket 协议

### 连接信息

- **URL**: `ws://{server}:8705/ws/agent?token={token}`
- **协议**: JSON over WebSocket

### 2.1 Agent → Server 消息

#### HELLO (握手)

```json
{
  "type": "hello",
  "agent_id": "agent-001",
  "version": "2.0.0",
  "capabilities": {
    "has_uia": true,
    "has_pywinauto": true,
    "wechat_running": true,
    "can_screenshot": true
  },
  "timestamp": "2026-01-08T10:00:00"
}
```

#### MESSAGE_RECEIVED (收到微信消息)

```json
{
  "type": "message_received",
  "agent_id": "agent-001",
  "messages": [
    {
      "msg_id": "msg-123",
      "chat_name": "客户调度群",
      "sender": "张经理",
      "content": "@调度代理 调度：北京到上海，钢材20吨",
      "is_self": false,
      "timestamp": "2026-01-08T10:00:00"
    }
  ],
  "current_chat": "客户调度群"
}
```

#### OBSERVATION (观测结果)

```json
{
  "type": "observation",
  "agent_id": "agent-001",
  "command_id": "obs-abc123",
  "screenshot_base64": "iVBORw0KGgo...",
  "window_meta": {
    "left": 100,
    "top": 100,
    "width": 1024,
    "height": 768,
    "scale": 1.0
  },
  "current_chat": "客户调度群",
  "timestamp": "2026-01-08T10:00:00"
}
```

#### COMMAND_RESULT (指令结果)

```json
{
  "type": "command_result",
  "agent_id": "agent-001",
  "command_id": "act-def456",
  "success": true,
  "error": null,
  "data": {
    "completed": 3,
    "total": 3
  },
  "observation": {
    "screenshot_base64": "...",
    "window_meta": {...}
  }
}
```

#### HEARTBEAT (心跳)

```json
{
  "type": "heartbeat",
  "agent_id": "agent-001",
  "timestamp": "2026-01-08T10:00:00",
  "wechat_running": true,
  "current_chat": "客户调度群"
}
```

### 2.2 Server → Agent 消息

#### HELLO_ACK (握手确认)

```json
{
  "type": "hello_ack",
  "success": true,
  "server_time": "2026-01-08T10:00:00",
  "message": "连接成功"
}
```

#### OBSERVE (请求观测)

```json
{
  "type": "observe",
  "command_id": "obs-abc123",
  "include_chat_name": true
}
```

#### ACT (执行动作)

```json
{
  "type": "act",
  "command_id": "act-def456",
  "actions": [
    {"action": "click", "x": 500, "y": 300, "button": "left"},
    {"action": "type", "text": "你好"},
    {"action": "key", "key": "enter"}
  ],
  "observe_after": true
}
```

#### SWITCH_CHAT (切换聊天)

```json
{
  "type": "switch_chat",
  "command_id": "sw-ghi789",
  "chat_name": "客户调度群"
}
```

#### SEND_MESSAGE (发送消息 - 传统方式)

```json
{
  "type": "send_message",
  "command_id": "msg-jkl012",
  "chat_name": "客户调度群",
  "message": "收到您的调度请求",
  "auto_switch": true
}
```

#### PING (心跳探测)

```json
{
  "type": "ping",
  "server_time": "2026-01-08T10:00:00"
}
```

---

## 3. 数据结构

### 3.1 动作类型

#### Click (点击)

```json
{
  "action": "click",
  "x": 500,
  "y": 300,
  "button": "left",   // left | right | middle
  "double": false     // 是否双击
}
```

**坐标说明:**
- `x`, `y` 是相对于观测截图（window_meta）左上角的像素坐标
- 默认截取主屏整屏，因此坐标等于屏幕坐标
- window_meta.left 和 window_meta.top 表示截图区域在屏幕中的位置

#### Type (输入文本)

```json
{
  "action": "type",
  "text": "要输入的文本",
  "clear_first": false  // 是否先清空
}
```

#### Key (按键)

```json
{
  "action": "key",
  "key": "enter"
}
```

**支持的按键:**

| 按键 | 说明 |
|------|------|
| `enter`, `return` | 回车 |
| `tab` | Tab |
| `escape`, `esc` | Esc |
| `space` | 空格 |
| `backspace` | 退格 |
| `delete` | 删除 |
| `up`, `down`, `left`, `right` | 方向键 |
| `ctrl+a` | 全选 |
| `ctrl+c` | 复制 |
| `ctrl+v` | 粘贴 |
| `ctrl+enter` | Ctrl+回车 |

#### Scroll (滚动)

```json
{
  "action": "scroll",
  "x": 500,      // 滚动位置 X
  "y": 300,      // 滚动位置 Y
  "delta": -120  // 正数向下，负数向上
}
```

#### Wait (等待)

```json
{
  "action": "wait",
  "seconds": 1.0
}
```

### 3.2 任务状态

| 状态 | 说明 |
|------|------|
| `NEW` | 新创建 |
| `PENDING_CONFIRM` | 待确认（等待补充信息） |
| `NOTIFIED_DRIVER` | 已通知司机 |
| `MANUAL` | 转人工处理 |
| `FAILED` | 失败 |
| `COMPLETED` | 已完成 |

### 3.3 事件类型

| 类型 | 说明 |
|------|------|
| `CREATED` | 任务创建 |
| `PARSE_SUCCESS` | 解析成功 |
| `PARSE_ERROR` | 解析失败 |
| `WAITING_INFO` | 等待补充信息 |
| `INFO_RECEIVED` | 收到补充信息 |
| `NOTIFIED_DRIVER` | 已通知司机 |
| `LOW_CONFIDENCE` | 低置信度告警 |
| `STATUS_CHANGED` | 状态变更 |

### 3.4 窗口元数据

```json
{
  "left": 100,      // 窗口左边界 (屏幕坐标)
  "top": 100,       // 窗口上边界 (屏幕坐标)
  "width": 1024,    // 窗口宽度 (像素)
  "height": 768,    // 窗口高度 (像素)
  "scale": 1.0      // 缩放比例 (DPI 相关)
}
```

### 3.5 Agent 能力

```json
{
  "has_uia": true,        // 是否支持 UI Automation
  "has_pywinauto": true,  // 是否支持 pywinauto
  "wechat_running": true, // 微信是否运行中
  "can_screenshot": true  // 是否支持截图
}
```

---

## 错误处理

### HTTP 错误码

| 状态码 | 说明 |
|--------|------|
| 200 | 成功 |
| 400 | 请求参数错误 |
| 404 | 资源不存在 |
| 500 | 服务器内部错误 |

### WebSocket 错误

连接关闭时的错误码：

| 代码 | 说明 |
|------|------|
| 1000 | 正常关闭 |
| 1001 | 服务器关闭 |
| 1006 | 异常关闭 |
| 4001 | 认证失败 |
| 4002 | Agent ID 冲突 |

---

*文档版本: 1.0.0*
*最后更新: 2026-01-08*

