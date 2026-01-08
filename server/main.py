"""
FastAPI 服务器主入口
"""
import asyncio
import sys
from pathlib import Path
from contextlib import asynccontextmanager

# 添加项目根目录到 path
project_root = Path(__file__).parent.parent
if str(project_root) not in sys.path:
    sys.path.insert(0, str(project_root))

from fastapi import FastAPI, WebSocket, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from loguru import logger

from server.config import get_settings
from server.api import router as api_router
from server.ws import AgentGateway
from server.services import DispatchHandler, ChatPoller


def setup_logging():
    """配置日志"""
    log_dir = project_root / "logs"
    log_dir.mkdir(exist_ok=True)
    
    logger.remove()
    logger.add(
        sys.stderr,
        level="INFO",
        format="<green>{time:HH:mm:ss}</green> | <level>{level: <8}</level> | <cyan>{name}</cyan>:<cyan>{function}</cyan> - <level>{message}</level>"
    )
    logger.add(
        log_dir / "server.log",
        level="DEBUG",
        rotation="10 MB",
        retention="7 days",
        encoding="utf-8",
    )


# 全局实例
gateway: AgentGateway = None
dispatch_handler: DispatchHandler = None
chat_poller: ChatPoller = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    """应用生命周期管理"""
    global gateway, dispatch_handler, chat_poller
    
    setup_logging()
    settings = get_settings()
    
    logger.info("=" * 50)
    logger.info("微信派单服务器启动")
    logger.info("严格遵循设计理念：Agent 无智能，Server 有大脑")
    logger.info("模式：读屏轮询触发 → 规划决策 → 动作执行 → 即时反馈闭环")
    logger.info(f"监听: {settings.host}:{settings.port}")
    logger.info(f"VL 模型: {settings.llm.vl_model}")
    logger.info(f"文本模型: {settings.llm.text_model}")
    logger.info("=" * 50)
    
    # 创建 WebSocket 网关
    gateway = AgentGateway()
    
    # 创建调度处理器
    dispatch_handler = DispatchHandler(gateway)
    
    # 设置消息处理回调（备用：Agent 主动上报消息时也能处理）
    async def on_message(agent_id, chat_name, sender, content, msg_id):
        """处理 Agent 上报的消息（备用入口）"""
        await dispatch_handler.process_message(
            chat_name=chat_name,
            content=content,
            sender=sender,
            msg_id=msg_id
        )
    
    gateway.set_message_handler(on_message)
    
    # 创建并启动读屏轮询服务
    chat_poller = ChatPoller(gateway, dispatch_handler)
    await chat_poller.start()
    
    yield
    
    # 停止轮询服务
    if chat_poller:
        await chat_poller.stop()
    
    logger.info("服务器关闭")


# 创建 FastAPI 应用
app = FastAPI(
    title="微信派单服务器 Demo5",
    description="Computer Use 模式微信派单系统后端 API",
    version="1.0.0",
    lifespan=lifespan
)

# 配置 CORS
settings = get_settings()
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.get_cors_origins(),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# 注册 API 路由
app.include_router(api_router)


# ========== WebSocket 端点 ==========

@app.websocket("/ws/agent")
async def websocket_agent(
    websocket: WebSocket,
    token: str = Query(..., description="Agent 鉴权 Token")
):
    """Agent WebSocket 连接端点"""
    await gateway.handle_connection(websocket, token)


# ========== Agent 管理 API ==========

@app.get("/api/agents")
async def list_agents():
    """获取已连接的 Agent 列表"""
    agents = []
    for agent_id in gateway.get_all_agents():
        info = gateway.get_agent_info(agent_id)
        if info:
            agents.append(info)
    return {"agents": agents, "count": len(agents)}


@app.get("/api/agents/{agent_id}")
async def get_agent(agent_id: str):
    """获取 Agent 详情"""
    info = gateway.get_agent_info(agent_id)
    if not info:
        return {"error": f"Agent {agent_id} 未连接"}
    return info


@app.get("/api/agents/{agent_id}/last_observation")
async def get_last_observation(agent_id: str, include_screenshot: bool = Query(False)):
    """
    获取指定 Agent 的最后一次观测结果（调试用）。
    默认不返回 screenshot_base64（太大），需要时用 include_screenshot=true。
    """
    conn_info = gateway.get_agent_info(agent_id)
    if not conn_info:
        return {"error": f"Agent {agent_id} 未连接"}
    # gateway.get_agent_info 已经包含 last_observation 的 meta
    # 但为了调试，这里直接从 gateway 内部取 last_observation（含 base64）
    conn = gateway._connections.get(agent_id)  # noqa: SLF001（调试接口，允许访问内部）
    if not conn or not conn.last_observation:
        return {"agent_id": agent_id, "last_observation": None}
    obs = dict(conn.last_observation)
    if not include_screenshot:
        obs.pop("screenshot_base64", None)
    return {"agent_id": agent_id, "last_observation": obs}


@app.post("/api/agents/{agent_id}/ping")
async def ping_agent(agent_id: str):
    """Ping 指定 Agent"""
    success = await gateway.ping_agent(agent_id)
    return {"success": success, "agent_id": agent_id}


@app.get("/api/debug/last_chat_read")
async def debug_last_chat_read():
    """调试：返回 server 最近一次从截图识别到的全部文字/消息。"""
    if not chat_poller:
        return {"error": "chat_poller 未初始化"}
    return {"last_chat_read": chat_poller.last_chat_read}


@app.get("/api/debug/read_chat_from_last_observation")
async def debug_read_chat_from_last_observation(
    agent_id: str = Query(...),
    max_messages: int = Query(30, ge=1, le=200),
):
    """
    调试：直接拿指定 Agent 的 last_observation 截图跑一次 ChatReader，
    返回“server 识别到的所有文字”（full_text + messages）。
    即使 UI 任务失败，也能验证识别能力。
    """
    if not gateway:
        return {"error": "gateway 未初始化"}
    conn = gateway._connections.get(agent_id)  # noqa: SLF001（调试接口，允许访问内部）
    if not conn or not conn.last_observation:
        return {"error": f"Agent {agent_id} 无 last_observation"}
    screenshot = conn.last_observation.get("screenshot_base64") or ""
    if not screenshot:
        return {"error": f"Agent {agent_id} last_observation 截图为空"}
    if not chat_poller:
        return {"error": "chat_poller 未初始化"}

    read_result = await chat_poller.chat_reader.read_chat(screenshot, max_messages=max_messages)
    return {
        "agent_id": agent_id,
        "success": read_result.success,
        "error": read_result.error,
        "chat_name": read_result.chat_name,
        "full_text": getattr(read_result, "full_text", ""),
        "messages": [
            {"sender": m.sender, "content": m.content, "is_self": m.is_self}
            for m in (read_result.messages or [])
        ],
    }


# ========== 静态文件（Web 看板）==========

web_dist = project_root / "web" / "dist"
if web_dist.exists():
    app.mount("/assets", StaticFiles(directory=str(web_dist / "assets")), name="assets")
    
    @app.get("/")
    async def serve_index():
        """服务 Web 看板首页"""
        return FileResponse(str(web_dist / "index.html"))
    
    @app.get("/{path:path}")
    async def serve_spa(path: str):
        """SPA 路由 fallback"""
        file_path = web_dist / path
        if file_path.exists() and file_path.is_file():
            return FileResponse(str(file_path))
        return FileResponse(str(web_dist / "index.html"))


# ========== 主入口 ==========

if __name__ == "__main__":
    import uvicorn
    
    settings = get_settings()
    uvicorn.run(
        "server.main:app",
        host=settings.host,
        port=settings.port,
        reload=settings.debug,
    )

