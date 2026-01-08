"""
Windows Agent 主入口

严格遵循设计理念：
- Agent 无智能：仅负责截图（Observe）与执行原子动作（Act）
- 不做任何触发判断/业务决策
- 所有规划与业务逻辑由 Server 完成

启动流程：
1. 连接服务器 WebSocket
2. 等待 Server 下发 observe/act 指令
"""
import asyncio
import sys
from pathlib import Path

# 添加项目根目录到 path
project_root = Path(__file__).parent.parent
if str(project_root) not in sys.path:
    sys.path.insert(0, str(project_root))

from loguru import logger

from agent.config import get_agent_config
from agent.ws_client import AgentWSClient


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
        log_dir / "agent.log",
        level="DEBUG",
        rotation="10 MB",
        retention="7 days",
        encoding="utf-8",
    )


def setup_dpi_awareness():
    """
    设置 DPI Awareness，避免截图坐标与点击坐标在高 DPI/缩放场景下不一致。
    尽早调用（在大量 Win32/UI 自动化前）。
    """
    if sys.platform != "win32":
        return
    try:
        import ctypes

        # 优先使用 Per-Monitor DPI Aware（更现代）
        try:
            shcore = ctypes.windll.shcore
            # PROCESS_PER_MONITOR_DPI_AWARE = 2
            shcore.SetProcessDpiAwareness(2)
            logger.info("[DPI] 已设置为 Per-Monitor DPI Aware")
            return
        except Exception:
            pass

        # fallback：系统 DPI aware
        try:
            ctypes.windll.user32.SetProcessDPIAware()
            logger.info("[DPI] 已设置为 System DPI Aware")
        except Exception:
            pass
    except Exception as e:
        logger.debug(f"[DPI] 设置失败（忽略）：{e}")


async def main():
    """主函数"""
    setup_logging()
    setup_dpi_awareness()
    
    config = get_agent_config()
    logger.info("=" * 50)
    logger.info("Windows Agent 启动")
    logger.info("职责：仅提供 Observe（截图）与 Act（原子动作执行）")
    logger.info("设计原则：Agent 无智能，Server 有大脑")
    logger.info(f"Agent ID: {config.agent_id}")
    logger.info(f"服务器: {config.server_url}")
    logger.info("=" * 50)
    
    # 创建 WebSocket 客户端
    # 注意：不再传入 on_switch_chat/on_send_message 回调
    # 因为"切换聊天"和"发送消息"应由 Server 通过 observe/act 闭环完成
    ws_client = AgentWSClient()
    
    # 启动任务（仅运行 WebSocket 客户端）
    try:
        await ws_client.run()
    except KeyboardInterrupt:
        logger.info("收到退出信号")
    finally:
        await ws_client.disconnect()
        logger.info("Agent 已退出")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
