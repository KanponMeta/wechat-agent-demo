"""
业务服务模块
"""
from .dispatch_handler import DispatchHandler
from .dispatch_parser import DispatchParser
from .computer_use_planner import ComputerUsePlanner, ComputerUseTask
from .qwen3_computer_use_planner import (
    Qwen3ComputerUsePlanner,
    Qwen3ComputerUseTask,
    execute_qwen3_computer_use_task,
)
from .clarifier import Clarifier, ClarificationFlow
from .notifier import Notifier
from .chat_reader import ChatReader, ChatMessage, ChatReadResult
from .chat_poller import ChatPoller


def create_computer_use_planner():
    """
    根据配置创建 Computer Use Planner 实例
    
    - use_qwen3_planner=True: 返回 Qwen3ComputerUsePlanner（使用 grounding + tools API）
    - use_qwen3_planner=False: 返回 ComputerUsePlanner（传统 JSON prompt 实现）
    """
    from server.config import get_settings
    settings = get_settings()
    
    if settings.computer_use.use_qwen3_planner:
        from loguru import logger
        logger.info("[Factory] 使用 Qwen3ComputerUsePlanner (grounding + tools API)")
        return Qwen3ComputerUsePlanner()
    else:
        from loguru import logger
        logger.info("[Factory] 使用 ComputerUsePlanner (传统实现)")
        return ComputerUsePlanner()


def create_computer_use_task(gateway, planner=None):
    """
    根据配置创建 Computer Use Task 实例
    
    Args:
        gateway: WebSocket 网关
        planner: 可选的 planner 实例，如果不传则根据配置创建
    """
    from server.config import get_settings
    settings = get_settings()
    
    if planner is None:
        planner = create_computer_use_planner()
    
    if settings.computer_use.use_qwen3_planner:
        return Qwen3ComputerUseTask(gateway, planner)
    else:
        return ComputerUseTask(gateway, planner)


__all__ = [
    "DispatchHandler",
    "DispatchParser",
    # 传统实现
    "ComputerUsePlanner",
    "ComputerUseTask",
    # Qwen3 新实现
    "Qwen3ComputerUsePlanner",
    "Qwen3ComputerUseTask",
    "execute_qwen3_computer_use_task",
    # 工厂函数
    "create_computer_use_planner",
    "create_computer_use_task",
    # 其他服务
    "Clarifier",
    "ClarificationFlow",
    "Notifier",
    "ChatReader",
    "ChatMessage",
    "ChatReadResult",
    "ChatPoller",
]

