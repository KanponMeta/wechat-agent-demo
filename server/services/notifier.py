"""
通知模块

通过 Computer Use 发送消息到各群
"""
from typing import TYPE_CHECKING, Optional
import uuid

from loguru import logger

from server.config import get_settings
from server.db import get_db
from server.db.models import Task
from .clarifier import Clarifier
from .computer_use_planner import ComputerUsePlanner, ComputerUseTask

if TYPE_CHECKING:
    from server.ws.gateway import AgentGateway


class Notifier:
    """
    通知管理器
    
    通过 Computer Use 发送消息到各群
    """
    
    def __init__(self, gateway: Optional["AgentGateway"] = None):
        self.settings = get_settings()
        self.db = get_db()
        self._gateway = gateway
        self.clarifier = Clarifier()
        self.planner = ComputerUsePlanner()
    
    def set_gateway(self, gateway: "AgentGateway"):
        """设置 WebSocket 网关"""
        self._gateway = gateway
    
    def _get_agent_id(self) -> Optional[str]:
        """获取可用的 Agent ID"""
        if self._gateway is None:
            return None
        return self._gateway.get_available_agent()
    
    async def send_to_customer(self, message: str) -> bool:
        """发送消息到客户群"""
        return await self._send_message_via_computer_use(
            chat_name=self.settings.groups.customer,
            message=message
        )
    
    async def send_to_driver(self, message: str) -> bool:
        """发送消息到司机群"""
        return await self._send_message_via_computer_use(
            chat_name=self.settings.groups.driver,
            message=message
        )
    
    async def send_to_internal(self, message: str) -> bool:
        """发送消息到内部群"""
        return await self._send_message_via_computer_use(
            chat_name=self.settings.groups.internal,
            message=message
        )
    
    async def _send_message_via_computer_use(
        self,
        chat_name: str,
        message: str
    ) -> bool:
        """通过 Computer Use 发送消息"""
        agent_id = self._get_agent_id()
        if not agent_id:
            logger.error("没有可用的 Agent，无法发送消息")
            return False
        
        # 构建任务目标
        goal = f"切换到群聊「{chat_name}」，然后发送以下消息：\n{message}"
        
        task = ComputerUseTask(self._gateway, self.planner)
        success, result_msg = await task.execute(agent_id, goal)
        
        if success:
            logger.info(f"消息已发送到 [{chat_name}]")
        else:
            logger.error(f"发送消息到 [{chat_name}] 失败: {result_msg}")
        
        return success
    
    async def notify_customer_confirmation(
        self,
        task: Task,
        info,
        missing_fields: list = None
    ) -> bool:
        """发送客户确认消息"""
        if missing_fields:
            message = self.clarifier.format_clarification_request(task, info, missing_fields)
        else:
            message = self.clarifier.format_complete_confirmation(task, info)
        
        return await self.send_to_customer(message)
    
    async def notify_driver(self, task: Task) -> bool:
        """发送司机群派单通知"""
        message = self.clarifier.format_driver_notification(task)
        
        success = await self.send_to_driver(message)
        
        if success:
            self.db.add_event(
                task_id=task.task_id,
                event_type="DRIVER_NOTIFIED",
                payload=f"发送到: {self.settings.groups.driver}"
            )
        
        return success
    
    async def notify_internal(
        self,
        task: Task,
        event_type: str,
        details: str = ""
    ) -> bool:
        """发送内部群日志"""
        message = self.clarifier.format_internal_log(task, event_type, details)
        
        success = await self.send_to_internal(message)
        
        if success:
            self.db.add_event(
                task_id=task.task_id,
                event_type=f"INTERNAL_{event_type}",
                payload=details
            )
        
        return success
    
    async def notify_low_confidence(self, task: Task) -> bool:
        """发送低置信度告警"""
        message = self.clarifier.format_low_confidence_alert(task)
        
        success = await self.send_to_internal(message)
        
        if success:
            self.db.add_event(
                task_id=task.task_id,
                event_type="LOW_CONFIDENCE_ALERT",
                payload=f"置信度: {task.confidence:.2%}"
            )
        
        return success

