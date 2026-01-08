# 快速开始指南

本文档帮助你在 5 分钟内启动并运行微信派单系统。

## 前置条件

- [x] Linux 服务器（可访问公网/内网）
- [x] Windows 电脑（安装微信桌面版并已登录）
- [x] DashScope API Key（阿里云百炼）
- [x] Python 3.10+
- [x] Node.js 18+（可选，用于 Web 看板）

---

## 第一步：启动服务器

在 Linux 服务器上执行：

```bash
# 进入项目目录
cd /home/capsioadmin/.kanpon/ai/wechat-agent-demo5

# 激活虚拟环境（如果已创建）
source venv/bin/activate

# 或者创建新的虚拟环境
python -m venv venv && source venv/bin/activate
pip install -r requirements.txt

# 设置 API Key（如果没有在 config.py 中配置）
export DASHSCOPE_API_KEY=sk-xxxxx

# 启动服务器
python -m server.main
```

**预期输出：**

```
INFO     | server.main:main:45 - 正在启动服务器...
INFO     | server.main:main:50 - 服务器启动于 http://0.0.0.0:8705
INFO     | uvicorn.server:serve:75 - Uvicorn running on http://0.0.0.0:8705
```

---

## 第二步：启动 Windows Agent

在 Windows 电脑上执行：

```powershell
# 进入项目目录
cd C:\path\to\wechat-agent-demo5

# 激活虚拟环境
.\venv\Scripts\activate

# 设置服务器地址（替换为你的服务器 IP）
$env:AGENT_SERVER_URL = "ws://192.168.50.213:8705/ws/agent"
$env:AGENT_TOKEN = "demo-agent-token"
$env:AGENT_ID = "agent-001"

# 确保微信已登录并显示在屏幕上
# 启动 Agent
python -m agent.main
```

**预期输出：**

```
INFO     | agent.main:main:50 - 正在启动 Agent...
INFO     | agent.ws_client:connect:95 - 正在连接服务器: ws://192.168.50.213:8705/ws/agent
INFO     | agent.ws_client:connect:102 - WebSocket 连接成功
INFO     | agent.wechat_window_capture:find_wechat_window:65 - 找到微信窗口句柄: 12345678
INFO     | agent.main:main:75 - Agent 启动成功!
```

---

## 第三步：验证连接

在服务器日志中应该看到：

```
INFO     | server.ws.gateway:_handle_hello:120 - Agent agent-001 上线
INFO     | server.ws.gateway:_handle_hello:125 - 能力: {'wechat_running': True, ...}
```

---

## 第四步：测试派单

### 方式一：真实微信消息

1. 在微信的"客户调度群"中发送消息：

```
@调度代理 调度：明早9点从北京市朝阳区XX物流园发货到上海市浦东新区YY仓库，货物钢材，重量20吨
```

2. 观察系统日志：

```
[DISPATCH] ◀ 收到消息
[DISPATCH]   群: 客户调度群
[DISPATCH]   内容: @调度代理 调度：明早9点...
[DISPATCH] ✓ 满足触发条件，开始处理调度请求
[DISPATCH] [1/4] 调用 LLM 解析调度信息...
[DISPATCH] [1/4] ✓ 解析完成
```

### 方式二：模拟测试

运行模拟脚本：

```bash
cd wechat-agent-demo5
python scripts/simulate_demo.py
```

---

## 第五步：启动 Web 看板（可选）

```bash
cd web
npm install
npm run dev
```

访问 `http://localhost:5173` 查看任务看板。

---

## 配置说明

### 群组配置

编辑 `config.yaml` 或 `server/config.py`：

```yaml
groups:
  customer: "客户调度群"   # 接收调度请求的群
  driver: "司机通知群"     # 发送任务通知的群
  internal: "内部运营群"   # 日志和告警群
```

### 触发条件

```yaml
trigger:
  agent_mention: "@调度代理"  # @的名称
  keyword: "调度："           # 触发关键词
```

### LLM 模型

```yaml
llm:
  vl_model: "qwen3-vl-plus"   # 视觉规划模型
  text_model: "qwen3-max"     # 文本解析模型
```

---

## 常见问题

### Q: Agent 无法连接服务器

**检查项：**
1. 服务器防火墙是否开放 8705 端口
2. `AGENT_SERVER_URL` 是否正确
3. 服务器是否正常运行

### Q: 找不到微信窗口

**检查项：**
1. 微信是否已登录
2. 微信窗口是否可见（非最小化）
3. 是否使用官方微信桌面版

### Q: LLM 调用失败

**检查项：**
1. `DASHSCOPE_API_KEY` 是否正确
2. 服务器是否能访问 `dashscope.aliyuncs.com`
3. API 额度是否充足

### Q: 消息没有触发处理

**检查项：**
1. 消息是否来自配置的"客户群"
2. 消息是否包含 `@调度代理`
3. 消息是否包含 `调度：` 关键词

---

## 下一步

- 阅读 [架构文档](ARCHITECTURE.md) 了解系统设计
- 阅读 [API 参考](API_REFERENCE.md) 了解接口详情
- 查看 `scripts/` 目录下的示例脚本

---

*如有问题，请查看日志或联系开发者。*

