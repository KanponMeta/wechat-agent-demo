"""
数据模型定义
"""
from datetime import datetime
from enum import Enum
from typing import List, Optional

from pydantic import BaseModel, Field


class TaskStatus(str, Enum):
    """任务状态"""
    NEW = "新建"                    # 刚创建
    PENDING_CONFIRM = "待确认"      # 等待追问回复
    NOTIFIED_DRIVER = "已通知司机"  # 已发送给司机群
    COMPLETED = "已完成"            # 已完成
    FAILED = "失败"                 # 失败
    MANUAL = "需人工"               # 低置信度转人工


class DispatchInfo(BaseModel):
    """调度信息（解析结果）"""
    origin: Optional[str] = Field(default=None, description="起点/装货地址")
    destination: Optional[str] = Field(default=None, description="终点/卸货地址")
    cargo: Optional[str] = Field(default=None, description="货物")
    weight: Optional[str] = Field(default=None, description="重量")
    time: Optional[str] = Field(default=None, description="时间")
    confidence: float = Field(default=0.0, description="置信度 0-1")
    
    def get_missing_required(self, required_fields: List[str]) -> List[str]:
        """获取缺失的必填字段"""
        missing = []
        for field in required_fields:
            value = getattr(self, field, None)
            if value is None or str(value).strip() == "":
                missing.append(field)
        return missing
    
    def to_display_dict(self) -> dict:
        """转换为显示字典"""
        return {
            "起点": self.origin or "未提供",
            "终点": self.destination or "未提供",
            "货物": self.cargo or "未提供",
            "重量": self.weight or "未提供",
            "时间": self.time or "未提供",
        }
    
    def format_display(self) -> str:
        """格式化显示"""
        lines = [
            f"• 起点：{self.origin or '未提供'}",
            f"• 终点：{self.destination or '未提供'}",
            f"• 货物：{self.cargo or '未提供'}",
            f"• 重量：{self.weight or '未提供'}",
            f"• 时间：{self.time or '未提供'}",
        ]
        return "\n".join(lines)


class Task(BaseModel):
    """任务"""
    task_id: str = Field(..., description="任务ID")
    
    # 调度信息
    origin: Optional[str] = Field(default=None, description="起点")
    destination: Optional[str] = Field(default=None, description="终点")
    cargo: Optional[str] = Field(default=None, description="货物")
    weight: Optional[str] = Field(default=None, description="重量")
    time: Optional[str] = Field(default=None, description="时间")
    
    # 状态
    status: TaskStatus = Field(default=TaskStatus.NEW, description="任务状态")
    confidence: float = Field(default=0.0, description="置信度")
    question_count: int = Field(default=0, description="追问次数")
    
    # 原始信息
    raw_message: Optional[str] = Field(default=None, description="原始消息")
    sender: Optional[str] = Field(default=None, description="发送者")
    chat_name: Optional[str] = Field(default=None, description="来源聊天")
    
    # 时间戳
    created_at: datetime = Field(default_factory=datetime.now)
    updated_at: datetime = Field(default_factory=datetime.now)
    
    @classmethod
    def from_dispatch_info(
        cls,
        task_id: str,
        info: DispatchInfo,
        raw_message: str = None,
        sender: str = None,
        chat_name: str = None
    ) -> "Task":
        """从 DispatchInfo 创建任务"""
        return cls(
            task_id=task_id,
            origin=info.origin,
            destination=info.destination,
            cargo=info.cargo,
            weight=info.weight,
            time=info.time,
            confidence=info.confidence,
            raw_message=raw_message,
            sender=sender,
            chat_name=chat_name
        )
    
    def to_dispatch_info(self) -> DispatchInfo:
        """转换为 DispatchInfo"""
        return DispatchInfo(
            origin=self.origin,
            destination=self.destination,
            cargo=self.cargo,
            weight=self.weight,
            time=self.time,
            confidence=self.confidence
        )
    
    def to_dict(self) -> dict:
        """转换为字典"""
        return {
            "task_id": self.task_id,
            "origin": self.origin,
            "destination": self.destination,
            "cargo": self.cargo,
            "weight": self.weight,
            "time": self.time,
            "status": self.status.value if isinstance(self.status, TaskStatus) else self.status,
            "confidence": self.confidence,
            "question_count": self.question_count,
            "raw_message": self.raw_message,
            "sender": self.sender,
            "chat_name": self.chat_name,
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
        }


class Event(BaseModel):
    """事件记录"""
    event_id: str = Field(..., description="事件ID")
    task_id: str = Field(..., description="关联任务ID")
    event_type: str = Field(..., description="事件类型")
    payload: Optional[str] = Field(default=None, description="事件数据")
    created_at: datetime = Field(default_factory=datetime.now)


class Thread(BaseModel):
    """对话轮次"""
    thread_id: str = Field(..., description="轮次ID")
    task_id: str = Field(..., description="关联任务ID")
    question_count: int = Field(default=0, description="追问次数")
    last_questioned_fields: str = Field(default="", description="上次追问的字段")
    created_at: datetime = Field(default_factory=datetime.now)
    updated_at: datetime = Field(default_factory=datetime.now)

