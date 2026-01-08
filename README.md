# 微信派单系统 Demo5 - Computer Use 闭环

基于 "Computer Use"（视觉感知→规划决策→动作执行→反馈闭环）的微信派单系统。

## 核心特性

- **视觉感知**：Windows Agent 截取微信窗口内部区域截图（不做 OCR）
- **规划决策**：Server 调用 qwen3-vl-plus 根据截图+目标产出动作 JSON
- **动作执行**：Windows Agent 执行原子动作（click/type/key/scroll/wait）
- **业务解析**：Server 调用 qwen3-max 抽取调度信息（起点/终点/货物/重量/时间）
- **强约束触发**：仅客户群 + @代理号 + "调度：" 才触发
- **三群闭环**：客户群确认 → 司机群通知 → 内部群日志/告警

## 系统架构

```mermaid
flowchart LR
  subgraph WindowsAgent [Windows Agent]
    wechat[微信桌面版]
    capture[窗口截图]
    actions[动作执行]
  end

  subgraph Server [服务器]
    api[FastAPI]
    ws[WebSocket Gateway]
    planner[ComputerUsePlanner<br/>qwen3-vl-plus]
    parser[DispatchParser<br/>qwen3-max]
    handler[DispatchHandler]
    db[SQLite]
    board[Web 看板]
  end

  wechat --> capture
  capture --> ws
  ws --> planner
  planner --> actions
  parser --> handler
  handler --> db
  db --> board
```

## 项目结构

```
wechat-agent-demo5/
├── agent/                    # Windows Agent
│   ├── main.py              # 主入口
│   ├── config.py            # 配置
│   ├── ws_client.py         # WebSocket 客户端
│   ├── watcher.py           # 消息监听
│   ├── wechat_window_capture.py  # 微信窗口截图
│   └── ui_actions.py        # UI 动作执行
│
├── server/                   # 服务器端
│   ├── main.py              # FastAPI 主入口
│   ├── config.py            # 配置
│   ├── api/                 # REST API
│   ├── ws/                  # WebSocket 网关
│   ├── services/            # 业务服务
│   │   ├── computer_use_planner.py  # VL 规划器
│   │   ├── dispatch_parser.py       # 业务解析
│   │   ├── dispatch_handler.py      # 调度处理
│   │   ├── clarifier.py             # 追问逻辑
│   │   └── notifier.py              # 通知编排
│   └── db/                  # 数据库层
│
├── shared/                   # 共享模块
│   └── protocol.py          # WS 通信协议
│
├── web/                      # Web 看板
│   ├── src/
│   └── package.json
│
├── requirements.txt
└── config.yaml
```

## 快速开始

### 1. 服务器部署

```bash
cd wechat-agent-demo5

# 创建虚拟环境
python -m venv venv
source venv/bin/activate  # Linux

# 安装依赖
pip install -r requirements.txt

# 配置环境变量
export DASHSCOPE_API_KEY=your_api_key

# 启动服务器
python -m server.main
```

### 2. Windows Agent 部署

```powershell
cd wechat-agent-demo5

# 创建虚拟环境
python -m venv venv
.\venv\Scripts\activate

# 安装依赖
pip install -r requirements.txt

# 配置环境变量
$env:AGENT_SERVER_URL = "ws://your-server-ip:8705/ws/agent"
$env:AGENT_TOKEN = "demo-agent-token"

# 启动 Agent（确保微信已登录）
python -m agent.main
```

### 3. Web 看板

```bash
cd web
npm install
npm run dev
```

## 环境变量

### 服务器

| 变量 | 说明 | 默认值 |
|------|------|--------|
| `DASHSCOPE_API_KEY` | 阿里云百炼 API Key | 必填 |
| `QWEN_VL_MODEL` | VL 模型名 | `qwen-vl-plus` |
| `QWEN_TEXT_MODEL` | 文本模型名 | `qwen-max` |
| `SERVER_HOST` | 监听地址 | `0.0.0.0` |
| `SERVER_PORT` | 监听端口 | `8705` |

### Agent

| 变量 | 说明 | 默认值 |
|------|------|--------|
| `AGENT_SERVER_URL` | 服务器 WebSocket 地址 | `ws://192.168.50.213:8705/ws/agent` |
| `AGENT_TOKEN` | 鉴权 Token | `demo-agent-token` |
| `AGENT_ID` | Agent 唯一标识 | `agent-001` |

## 触发规则

仅当消息满足以下条件才触发：

1. 来自**客户群**（配置的群名）
2. 包含 **@代理号**（配置的 mention）
3. 包含关键词 **调度：**

示例：
```
@调度代理 调度：明早9点，装货地址北京市朝阳区XX物流园，卸货地址上海市浦东新区YY仓库，货物钢材，20吨
```

## 文档

| 文档 | 说明 |
|------|------|
| [快速开始](docs/QUICK_START.md) | 5 分钟启动指南 |
| [架构文档](docs/ARCHITECTURE.md) | 系统设计与技术细节 |
| [API 参考](docs/API_REFERENCE.md) | REST API 和 WebSocket 协议 |

## License

MIT

