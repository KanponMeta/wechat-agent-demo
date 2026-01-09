# 微信派单系统技术架构文档

## 目录

1. [系统概述](#1-系统概述)
2. [核心设计理念](#2-核心设计理念)
3. [系统架构](#3-系统架构)
4. [模块详解](#4-模块详解)
5. [通信协议](#5-通信协议)
6. [业务流程](#6-业务流程)
7. [数据模型](#7-数据模型)
8. [安全与稳定性保障](#8-安全与稳定性保障)
9. [部署指南](#9-部署指南)
10. [扩展与定制](#10-扩展与定制)

---

## 1. 系统概述

### 1.1 项目背景

本系统是一个基于 **Computer Use** 范式的微信自动化派单系统，模仿 Claude 的 "Computer Use" 实现方式，采用 **"视觉感知 → 规划决策 → 动作执行"** 的闭环反馈机制。

### 1.2 核心特性

| 特性 | 描述 |
|------|------|
| **视觉感知** | Windows Agent 截取微信窗口内部区域截图（纯视觉，不做 OCR） |
| **规划决策** | Server 调用 qwen3-vl-plus 多模态模型，根据截图+目标产出动作 JSON |
| **动作执行** | Windows Agent 执行原子动作（click/type/key/scroll/wait） |
| **业务解析** | Server 调用 qwen3-max 文本模型抽取调度信息（5 字段结构化） |
| **强约束触发** | 仅客户群 + @代理号 + "调度：" 关键词才触发 |
| **三群闭环** | 客户群确认 → 司机群通知 → 内部群日志/告警 |

### 1.3 参与群组

```
┌─────────────────────────────────────────────────────────┐
│                      三群协作体系                        │
├─────────────────────────────────────────────────────────┤
│  客户群 (1个)   │  接收调度请求，回复确认/追问            │
│  司机群 (1个)   │  接收任务派发通知                      │
│  内部群 (1个)   │  日志/告警/低置信度转人工               │
└─────────────────────────────────────────────────────────┘
```

---

## 2. 核心设计理念

### 2.1 Computer Use 闭环

```
┌──────────────────────────────────────────────────────────┐
│                  Computer Use 闭环                        │
│                                                          │
│    ┌─────────┐     ┌─────────┐     ┌─────────┐          │
│    │ Observe │────▶│  Plan   │────▶│   Act   │          │
│    │ (截图)  │     │(VL规划) │     │(UI执行) │          │
│    └────▲────┘     └─────────┘     └────┬────┘          │
│         │                               │               │
│         └───────────────────────────────┘               │
│                    反馈循环                              │
└──────────────────────────────────────────────────────────┘
```

**设计原则：**

1. **Agent 无智能**：Agent 只负责感知（截图）和执行（动作），不做任何决策
2. **Server 有大脑**：所有规划和业务逻辑都在 Server 端，通过 LLM 完成
3. **原子动作**：执行的动作都是不可再分的原子操作
4. **即时反馈**：每次动作后立即观测，形成闭环

### 2.2 职责分离

```
┌────────────────────┐    WebSocket    ┌────────────────────┐
│   Windows Agent    │◀══════════════▶│      Server        │
├────────────────────┤                 ├────────────────────┤
│ • 微信窗口定位     │                 │ • 业务规则引擎     │
│ • 窗口截图         │                 │ • VL 模型调用      │
│ • UI 动作执行      │                 │ • 文本模型调用     │
│ • 消息监听         │                 │ • 任务状态管理     │
│                    │                 │ • 数据持久化       │
└────────────────────┘                 └────────────────────┘
```

---

## 3. 系统架构

### 3.1 整体架构图

```mermaid
flowchart TB
    subgraph Windows["Windows 客户端"]
        WeChat["微信桌面版"]
        Agent["Windows Agent"]
        Capture["窗口截图模块"]
        Actions["动作执行模块"]
        Watcher["消息监听模块"]
    end
    
    subgraph Server["Linux 服务器"]
        FastAPI["FastAPI 服务"]
        Gateway["WebSocket 网关"]
        Handler["调度处理器"]
        Parser["业务解析器<br/>(qwen3-max)"]
        Planner["VL 规划器<br/>(qwen3-vl-plus)"]
        Clarifier["追问模块"]
        Notifier["通知模块"]
        DB["SQLite 数据库"]
    end
    
    subgraph Web["Web 前端"]
        Kanban["任务看板"]
    end
    
    WeChat --> Capture
    Capture --> Agent
    Agent --> Actions
    Watcher --> Agent
    
    Agent <-->|WebSocket| Gateway
    Gateway --> Handler
    Handler --> Parser
    Handler --> Planner
    Handler --> Clarifier
    Handler --> Notifier
    Handler --> DB
    
    FastAPI --> DB
    Kanban --> FastAPI
```

### 3.2 目录结构

```
wechat-agent-demo5/
├── agent/                        # Windows Agent
│   ├── main.py                   # 主入口
│   ├── config.py                 # 配置管理
│   ├── ws_client.py              # WebSocket 客户端
│   ├── watcher.py                # 消息监听
│   ├── wechat_window_capture.py  # 微信窗口截图
│   └── ui_actions.py             # UI 动作执行
│
├── server/                       # 服务器端
│   ├── main.py                   # FastAPI 入口
│   ├── config.py                 # 服务器配置
│   ├── api/                      # REST API
│   │   ├── __init__.py
│   │   └── routes.py             # API 路由
│   ├── ws/                       # WebSocket
│   │   ├── __init__.py
│   │   └── gateway.py            # WebSocket 网关
│   ├── services/                 # 业务服务
│   │   ├── __init__.py
│   │   ├── computer_use_planner.py  # VL 规划器
│   │   ├── dispatch_parser.py       # 业务解析
│   │   ├── dispatch_handler.py      # 调度处理
│   │   ├── clarifier.py             # 追问逻辑
│   │   └── notifier.py              # 通知发送
│   └── db/                       # 数据库层
│       ├── __init__.py
│       ├── database.py           # 数据库操作
│       └── models.py             # 数据模型
│
├── shared/                       # 共享模块
│   └── protocol.py               # WS 通信协议
│
├── web/                          # Web 看板
│   ├── src/
│   │   ├── App.tsx               # React 应用
│   │   └── main.tsx              # 入口
│   ├── package.json
│   └── vite.config.ts
│
├── scripts/                      # 辅助脚本
│   ├── simulate_demo.py          # 演示脚本
│   └── create_test_tasks.py      # 测试数据
│
├── config.yaml                   # 配置文件
└── requirements.txt              # Python 依赖
```

---

## 4. 模块详解

### 4.1 Windows Agent

#### 4.1.1 微信窗口截图模块 (`wechat_window_capture.py`)

**职责：** 截取主屏整屏或微信窗口区域

**核心类：** `WeChatWindowCapture`

**关键方法：**

| 方法 | 功能 |
|------|------|
| `find_wechat_window()` | 通过窗口类名查找微信窗口句柄 |
| `get_primary_screen_rect()` | 获取主显示器矩形区域 |
| `get_client_rect()` | 获取窗口客户区（内部区域）坐标 |
| `ensure_wechat_foreground()` | 确保微信窗口在前台（激活状态） |
| `capture_primary_screen()` | 截取主屏整屏并返回 PNG 字节 |
| `capture_client_area()` | 截取微信窗口客户区并返回 PNG 字节 |
| `capture_to_base64()` | 截取并返回 Base64 编码（默认主屏整屏） |

**技术实现：**

```python
# 窗口激活技术要点
1. 使用 IsIconic() 检测最小化状态
2. 使用 AttachThreadInput() 绕过前台窗口限制
3. 使用 SetWindowPos() 临时置顶技巧
4. 使用 mss 库进行高效截图
```

#### 4.1.2 UI 动作执行模块 (`ui_actions.py`)

**职责：** 执行原子 UI 动作

**支持的动作类型：**

| 动作 | 参数 | 说明 |
|------|------|------|
| `click` | `x, y, button, double` | 点击指定坐标（相对于观测截图左上角） |
| `type` | `text, clear_first` | 输入文本 |
| `key` | `key` | 按键（支持组合键） |
| `scroll` | `x, y, delta` | 滚动（坐标相对于观测截图左上角） |
| `wait` | `seconds` | 等待 |

**动作白名单机制：**

```python
# 只允许以下动作，防止误操作
ALLOWED_ACTIONS = ["click", "type", "key", "scroll", "wait"]
```

#### 4.1.3 WebSocket 客户端 (`ws_client.py`)

**职责：** 与 Server 建立 WebSocket 连接，处理指令

**核心流程：**

```
1. 连接服务器 → 发送 HELLO 握手
2. 接收服务器指令 (OBSERVE/ACT/SWITCH_CHAT/...)
3. 执行指令并返回结果
4. 定期发送心跳
```

**指令处理流程（以 OBSERVE 为例）：**

```python
async def _handle_observe(data):
    # 1. 确保微信在前台
    fg_success, fg_error = window_capture.ensure_wechat_foreground()
    
    # 2. 截取微信窗口
    result = window_capture.capture_to_base64()
    
    # 3. 发送观测结果
    await send(ObservationMessage(...))
```

### 4.2 Server 服务器

#### 4.2.1 调度处理器 (`dispatch_handler.py`)

**职责：** 完整的调度请求处理流程

**核心流程：**

```
1. 规则检查 → 必须满足 (客户群 + @代理号 + "调度：")
2. 消息去重 → 防止重复处理
3. LLM 解析 → 调用 qwen3-max 提取结构化信息
4. 置信度检查 → 低于阈值转人工
5. 缺失字段检查 → 缺失则追问（最多2次）
6. 多群通知 → 客户群确认/司机群通知/内部群日志
7. 状态流转 → NEW → PENDING_CONFIRM → NOTIFIED_DRIVER
```

**规则引擎：**

```python
class RuleEngine:
    def should_trigger(self, chat_name, content):
        # 规则1：必须是客户群
        # 规则2：必须包含 @代理号
        # 规则3：必须包含关键词 "调度："
        return all([rule1, rule2, rule3])
```

#### 4.2.2 VL 规划器 (`computer_use_planner.py`)

**职责：** 调用 qwen3-vl-plus 进行视觉规划

**输入：**
- 微信窗口截图 (Base64 PNG)
- 任务目标 (如 "发送消息到客户调度群：xxx")
- 历史动作记录

**输出：**
- 下一步动作 JSON
- 思考过程

**Prompt 结构：**

```
你是一个 Windows 微信桌面端自动化助手...

当前任务目标：{goal}

已执行的动作：
- 步骤1: 点击搜索框
- 步骤2: 输入群名

请分析截图并输出下一步动作的 JSON：
{
  "thought": "分析当前截图，说明下一步要做什么",
  "action": {
    "type": "click" | "type" | "key" | "scroll" | "wait" | "done",
    ...
  }
}
```

**ComputerUseTask 执行流程：**

```python
for step in range(max_steps):
    # 1. 观测（截图）
    observation = await gateway.observe(agent_id)
    
    # 2. 规划（调用 VL 模型）
    action, thought = await planner.plan_next_action(screenshot, goal, history)
    
    # 3. 检查是否完成
    if action["type"] == "done":
        return True, "任务完成"
    
    # 4. 执行动作
    result = await gateway.act(agent_id, [action])
```

#### 4.2.2.1 VL 规划器实现对比

项目提供两个 VL 规划器实现，可通过配置切换：

##### 传统实现 (`computer_use_planner.py`)

- **实现方式**：使用 JSON Prompt 让模型输出动作
- **元素定位**：模型估算元素坐标（归一化 0-1000）
- **特点**：稳定，但坐标精度有限

```mermaid
graph LR
    Screenshot[截图] --> Prompt[JSON Prompt]
    Prompt --> Model[qwen-vl-plus]
    Model --> Parse[解析 JSON]
    Parse --> Action[执行动作]
```

##### Qwen3 新实现 (`qwen3_computer_use_planner.py`)

- **实现方式**：使用 Qwen3-VL 的 grounding 能力和 tools API
- **元素定位**：通过 Visual Grounding 精确识别元素边界框
- **特点**：更高的坐标精度，结构化的工具调用

```mermaid
graph LR
    Screenshot[截图] --> Tools[Tools API]
    Tools --> Model[qwen-vl-plus]
    Model --> ToolCall[解析 tool_calls]
    ToolCall --> Grounding[Grounding 定位]
    Grounding --> BBox[精确边界框]
    BBox --> Action[执行动作]
```

**Grounding 定位示例：**

```
输入: "在这张微信截图中，找到【微信搜索框】的位置"
输出: "微信搜索框位于屏幕左上方，<box>(85,52),(245,78)</box>"
```

**配置切换：**

```yaml
# config.yaml
computer_use:
  use_qwen3_planner: false  # true=使用新实现，false=使用传统实现
  use_grounding: true       # （新实现）是否使用 grounding 定位
  use_tools_api: true       # （新实现）是否使用 tools API
```

**工厂函数使用：**

```python
from server.services import create_computer_use_planner, create_computer_use_task

# 根据配置自动选择实现
planner = create_computer_use_planner()
task = create_computer_use_task(gateway, planner)
```

#### 4.2.3 业务解析器 (`dispatch_parser.py`)

**职责：** 调用 qwen3-max 提取结构化调度信息

**提取字段：**

| 字段 | 说明 | 必填 |
|------|------|------|
| `origin` | 装货地址/起点 | ✓ |
| `destination` | 卸货地址/终点 | ✓ |
| `cargo` | 货物名称 | |
| `weight` | 重量 | |
| `time` | 时间要求 | |

**置信度计算：**

```python
# 必填字段齐全 → 高置信度
# 字段部分缺失 → 中等置信度
# 必填字段缺失 → 低置信度
```

#### 4.2.4 WebSocket 网关 (`gateway.py`)

**职责：** 管理 Agent 连接，转发指令

**核心接口：**

```python
class AgentGateway:
    async def observe(agent_id) -> dict
    async def act(agent_id, actions) -> dict
    async def send_message_command(agent_id, chat_name, message) -> bool
```

---

## 5. 通信协议

### 5.1 协议概述

- **传输层：** WebSocket over HTTP
- **数据格式：** JSON
- **协议版本：** 2.0.0

### 5.2 消息类型

#### Agent → Server

| 类型 | 说明 |
|------|------|
| `hello` | Agent 上线握手 |
| `message_received` | 收到微信消息 |
| `command_result` | 指令执行结果 |
| `heartbeat` | 心跳 |
| `observation` | 观测结果（截图） |

#### Server → Agent

| 类型 | 说明 |
|------|------|
| `hello_ack` | 握手确认 |
| `switch_chat` | 切换聊天 |
| `send_message` | 发送消息（传统方式） |
| `observe` | 请求观测（截图） |
| `act` | 执行动作 |
| `ping` | 心跳探测 |

### 5.3 核心消息结构

#### 观测指令

```json
{
  "type": "observe",
  "command_id": "obs-abc123",
  "include_chat_name": true
}
```

#### 观测结果

```json
{
  "type": "observation",
  "agent_id": "agent-001",
  "command_id": "obs-abc123",
  "screenshot_base64": "iVBORw0KGgo...",  // 主屏整屏截图
  "window_meta": {
    "left": 0,       // 截图区域左边界（主屏为0）
    "top": 0,        // 截图区域上边界（主屏为0）
    "width": 1920,   // 截图区域宽度
    "height": 1080,  // 截图区域高度
    "scale": 1.0
  }
}
```

**说明：** 动作坐标 (x, y) 相对于 window_meta 左上角，默认截取主屏整屏时等于屏幕坐标。

#### 动作指令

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

### 5.4 动作 Schema

```json
// 点击动作
{"action": "click", "x": 100, "y": 200, "button": "left", "double": false}

// 输入动作
{"action": "type", "text": "要输入的文本", "clear_first": false}

// 按键动作
{"action": "key", "key": "enter"}  // 支持: enter, tab, ctrl+a, ctrl+v 等

// 滚动动作
{"action": "scroll", "x": 500, "y": 300, "delta": -120}  // 负数向上

// 等待动作
{"action": "wait", "seconds": 1.0}
```

---

## 6. 业务流程

### 6.1 完整派单流程

```mermaid
sequenceDiagram
    participant C as 客户群
    participant A as Agent
    participant S as Server
    participant VL as VL模型
    participant TXT as 文本模型
    participant D as 司机群
    participant I as 内部群
    
    C->>A: @代理 调度：北京到上海，钢材20吨
    A->>S: message_received
    S->>S: 规则检查 (客户群+@+关键词)
    S->>TXT: 解析调度信息
    TXT-->>S: {origin, destination, cargo, weight, confidence}
    
    alt 信息完整
        S->>A: act [切换到客户群]
        A->>VL: 截图
        VL-->>A: 动作规划
        A->>A: 执行动作
        S->>C: ✅ 收到 + 结构化确认
        
        S->>A: act [切换到司机群]
        S->>D: 📋 新任务通知
        
        S->>I: 📝 任务日志
    else 信息缺失
        S->>C: ❓ 追问缺失信息
        C->>A: 补充信息
        A->>S: message_received
        S->>TXT: 重新解析
    else 置信度过低
        S->>C: ⏳ 已收到，专人跟进
        S->>I: ⚠️ 低置信度告警
    end
```

### 6.2 Computer Use 执行流程

```
┌─────────────────────────────────────────────────────────────────┐
│  目标：发送消息 "你好" 到 "客户调度群"                            │
├─────────────────────────────────────────────────────────────────┤
│                                                                 │
│  Step 1: Observe                                                │
│  ├─ 截取微信窗口                                                 │
│  └─ 发送截图到 Server                                            │
│                                                                 │
│  Step 2: Plan                                                   │
│  ├─ VL 模型分析截图                                              │
│  ├─ 判断当前状态：在聊天列表页                                    │
│  └─ 输出动作：click(搜索框)                                       │
│                                                                 │
│  Step 3: Act                                                    │
│  ├─ 执行点击动作                                                 │
│  └─ 返回执行结果                                                 │
│                                                                 │
│  Step 4: Observe (循环)                                          │
│  ...                                                            │
│                                                                 │
│  Step N: Plan → done                                            │
│  └─ VL 模型判断消息已发送，任务完成                               │
│                                                                 │
└─────────────────────────────────────────────────────────────────┘
```

### 6.3 任务状态流转

```
┌─────────┐     ┌──────────────────┐     ┌─────────────────┐
│   NEW   │────▶│ PENDING_CONFIRM  │────▶│ NOTIFIED_DRIVER │
└─────────┘     └──────────────────┘     └─────────────────┘
     │                  │                        │
     │                  │                        │
     ▼                  ▼                        ▼
┌─────────┐     ┌──────────────────┐     ┌─────────────────┐
│ MANUAL  │     │     FAILED       │     │   COMPLETED     │
└─────────┘     └──────────────────┘     └─────────────────┘
```

---

## 7. 数据模型

### 7.1 调度信息 (DispatchInfo)

```python
class DispatchInfo(BaseModel):
    origin: Optional[str]       # 装货地址
    destination: Optional[str]  # 卸货地址
    cargo: Optional[str]        # 货物
    weight: Optional[str]       # 重量
    time: Optional[str]         # 时间
    confidence: float = 0.0     # 置信度
    raw_text: Optional[str]     # 原始文本
```

### 7.2 任务 (Task)

```python
class Task(BaseModel):
    task_id: str                # 任务ID (T20250108-ABCD)
    status: TaskStatus          # 状态
    origin: Optional[str]
    destination: Optional[str]
    cargo: Optional[str]
    weight: Optional[str]
    time: Optional[str]
    raw_message: str            # 原始消息
    sender: Optional[str]       # 发送者
    chat_name: Optional[str]    # 来源群
    confidence: float = 0.0
    created_at: datetime
    updated_at: datetime
```

### 7.3 事件 (Event)

```python
class Event(BaseModel):
    event_id: str
    task_id: str
    event_type: str             # PARSE_SUCCESS, NOTIFIED_DRIVER, ...
    details: str
    created_at: datetime
```

---

## 8. 安全与稳定性保障

### 8.1 触发规则（强约束）

```python
# 必须同时满足三个条件
if chat_name != 客户群:
    return False  # 非客户群，忽略

if "@代理号" not in content:
    return False  # 没有 @，忽略

if "调度：" not in content:
    return False  # 没有关键词，忽略
```

### 8.2 动作白名单

```python
ALLOWED_ACTIONS = ["click", "type", "key", "scroll", "wait"]

# 禁止的操作：
# - 打开文件
# - 打开链接
# - 运行程序
# - 删除操作
```

### 8.3 步数限制

```yaml
computer_use:
  max_steps_per_task: 15  # 单个任务最多执行15步
```

超过步数限制后：
1. 任务标记为失败
2. 发送内部群告警
3. 转人工处理

### 8.4 发送验证

```python
# 发送消息后的验证流程
1. 发送消息
2. 等待 0.5 秒
3. 重新截图
4. VL 模型验证："已发送的气泡是否出现在聊天区"
5. 验证成功则继续，失败则重试或报错
```

### 8.5 消息去重

```python
# 基于 MD5 的消息去重
hash = md5(f"{chat_name}:{sender}:{content}")[:16]
if db.is_message_processed(hash):
    return  # 跳过重复消息
```

---

## 9. 部署指南

### 9.1 环境要求

**服务器端 (Linux):**
- Python 3.10+
- 可访问 DashScope API

**Agent 端 (Windows):**
- Python 3.10+
- 微信桌面版 (已登录)
- 可访问服务器 WebSocket 端口

### 9.2 服务器部署

```bash
# 1. 克隆代码
cd /opt
git clone <repo> wechat-agent-demo5
cd wechat-agent-demo5

# 2. 创建虚拟环境
python -m venv venv
source venv/bin/activate

# 3. 安装依赖
pip install -r requirements.txt

# 4. 配置环境变量
export DASHSCOPE_API_KEY=sk-xxxxx
export SERVER_PORT=8705

# 5. 启动服务
python -m server.main
```

### 9.3 Agent 部署

```powershell
# 1. 克隆代码
cd C:\agent
git clone <repo> wechat-agent-demo5
cd wechat-agent-demo5

# 2. 创建虚拟环境
python -m venv venv
.\venv\Scripts\activate

# 3. 安装依赖
pip install -r requirements.txt

# 4. 配置环境变量
$env:AGENT_SERVER_URL = "ws://192.168.50.213:8705/ws/agent"
$env:AGENT_TOKEN = "demo-agent-token"
$env:AGENT_ID = "agent-001"

# 5. 确保微信已登录
# 6. 启动 Agent
python -m agent.main
```

### 9.4 Web 看板部署

```bash
cd web
npm install
npm run build  # 生产构建

# 或开发模式
npm run dev
```

---

## 10. 扩展与定制

### 10.1 添加新的动作类型

1. 在 `shared/protocol.py` 添加新的 Action 类
2. 在 `agent/ui_actions.py` 实现执行逻辑
3. 在配置中添加到白名单

### 10.2 自定义业务规则

修改 `server/services/dispatch_handler.py` 中的 `RuleEngine` 类。

### 10.3 接入其他 LLM

修改 `server/services/computer_use_planner.py` 和 `server/services/dispatch_parser.py` 中的 API 调用逻辑。

### 10.4 多 Agent 支持

当前架构已支持多 Agent 同时连接，可通过 `agent_id` 区分不同 Agent。

---

## 附录

### A. 配置文件示例

```yaml
# config.yaml
groups:
  customer: "客户调度群"
  driver: "司机通知群"
  internal: "内部运营群"

trigger:
  agent_mention: "@调度代理"
  keyword: "调度："

parser:
  confidence_threshold: 0.7
  required_fields:
    - origin
    - destination

llm:
  vl_model: "qwen3-vl-plus"
  text_model: "qwen3-max"

computer_use:
  max_steps_per_task: 15
  action_whitelist:
    - click
    - type
    - key
    - scroll
    - wait
```

### B. 日志格式

```
[WORKFLOW] ★ 开始 Computer Use 任务
[WORKFLOW]   目标: 发送消息到客户调度群
[WORKFLOW] ━━━ 步骤 1/15 ━━━
[WORKFLOW]   [1/3] 观测 (截图)...
[WORKFLOW]   [1/3] ✓ 观测完成
[WORKFLOW]   [2/3] 规划 (调用VL模型)...
[WORKFLOW]   [2/3] ✓ 规划完成: click
[WORKFLOW]   [3/3] 执行动作: click...
[WORKFLOW]   [3/3] ✓ 动作执行成功
```

### C. 错误码

| 代码 | 说明 |
|------|------|
| `E001` | Agent 未连接 |
| `E002` | 微信窗口未找到 |
| `E003` | 截图失败 |
| `E004` | VL 模型调用失败 |
| `E005` | 步数超限 |
| `E006` | 动作执行失败 |

---

*文档版本: 1.0.0*
*最后更新: 2026-01-08*

