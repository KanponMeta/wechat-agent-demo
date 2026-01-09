"""
Agent <-> Server WebSocket 通信协议定义

协议格式：JSON over WebSocket
支持 Computer Use 闭环：observe -> plan -> act -> observe
"""
from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Optional, Union

from pydantic import BaseModel, Field


# ============================================================
# 消息类型枚举
# ============================================================

class AgentMessageType(str, Enum):
    """Agent -> Server 的消息类型"""
    HELLO = "hello"                      # Agent 上线握手
    MESSAGE_RECEIVED = "message_received"  # 收到微信消息
    COMMAND_RESULT = "command_result"    # 指令执行结果
    HEARTBEAT = "heartbeat"              # 心跳
    OBSERVATION = "observation"          # 观测结果（截图等）


class ServerMessageType(str, Enum):
    """Server -> Agent 的消息类型"""
    HELLO_ACK = "hello_ack"              # 握手确认
    SWITCH_CHAT = "switch_chat"          # 切换聊天
    SEND_MESSAGE = "send_message"        # 发送消息（传统方式）
    OBSERVE = "observe"                  # 请求观测（截图）
    ACT = "act"                          # 执行动作
    PING = "ping"                        # 心跳检测


# ============================================================
# 动作类型定义
# ============================================================

class ActionType(str, Enum):
    """原子动作类型"""
    CLICK = "click"          # 点击
    TYPE = "type"            # 输入文本
    KEY = "key"              # 按键
    SCROLL = "scroll"        # 滚动
    WAIT = "wait"            # 等待


class ClickAction(BaseModel):
    """点击动作"""
    action: str = ActionType.CLICK
    x: int = Field(..., description="点击 X 坐标（相对于观测截图，即 window_meta 左上角）")
    y: int = Field(..., description="点击 Y 坐标（相对于观测截图，即 window_meta 左上角）")
    button: str = Field(default="left", description="鼠标按键：left/right/middle")
    double: bool = Field(default=False, description="是否双击")


class TypeAction(BaseModel):
    """输入文本动作"""
    action: str = ActionType.TYPE
    text: str = Field(..., description="要输入的文本")
    clear_first: bool = Field(default=False, description="是否先清空")


class KeyAction(BaseModel):
    """按键动作"""
    action: str = ActionType.KEY
    key: str = Field(..., description="按键名称：enter/tab/escape/ctrl+a 等")


class ScrollAction(BaseModel):
    """滚动动作"""
    action: str = ActionType.SCROLL
    x: int = Field(default=0, description="滚动位置 X（相对于观测截图）")
    y: int = Field(default=0, description="滚动位置 Y（相对于观测截图）")
    delta: int = Field(..., description="滚动量（正数向下，负数向上）")


class WaitAction(BaseModel):
    """等待动作"""
    action: str = ActionType.WAIT
    seconds: float = Field(default=1.0, description="等待秒数")


# 动作联合类型
UIAction = Union[ClickAction, TypeAction, KeyAction, ScrollAction, WaitAction]


# ============================================================
# Agent -> Server 消息
# ============================================================

class AgentCapabilities(BaseModel):
    """Agent 能力声明"""
    has_uia: bool = Field(default=False, description="是否支持 UI Automation")
    has_pywinauto: bool = Field(default=False, description="是否支持 pywinauto")
    wechat_running: bool = Field(default=False, description="微信是否运行中")
    can_screenshot: bool = Field(default=True, description="是否支持截图")


class HelloMessage(BaseModel):
    """Agent 上线握手消息"""
    type: str = AgentMessageType.HELLO
    agent_id: str = Field(..., description="Agent 唯一标识")
    version: str = Field(default="1.0.0", description="Agent 版本")
    capabilities: AgentCapabilities = Field(default_factory=AgentCapabilities)
    timestamp: datetime = Field(default_factory=datetime.now)


class WeChatMessageData(BaseModel):
    """微信消息数据"""
    msg_id: str = Field(..., description="消息唯一ID（由Agent生成）")
    chat_name: str = Field(..., description="聊天/群名称")
    sender: Optional[str] = Field(default=None, description="发送者昵称")
    content: str = Field(..., description="消息内容")
    is_self: bool = Field(default=False, description="是否为自己发送")
    timestamp: datetime = Field(default_factory=datetime.now)


class MessageReceivedMessage(BaseModel):
    """Agent 上报收到的微信消息"""
    type: str = AgentMessageType.MESSAGE_RECEIVED
    agent_id: str = Field(..., description="Agent 标识")
    messages: List[WeChatMessageData] = Field(default_factory=list)
    current_chat: Optional[str] = Field(default=None, description="当前所在聊天")


class WindowMeta(BaseModel):
    """截图区域元数据（主屏整屏或微信窗口）"""
    left: int = Field(..., description="截图区域左边界（屏幕坐标）")
    top: int = Field(..., description="截图区域上边界（屏幕坐标）")
    width: int = Field(..., description="截图区域宽度")
    height: int = Field(..., description="截图区域高度")
    scale: float = Field(default=1.0, description="缩放比例")


class ObservationMessage(BaseModel):
    """观测结果消息"""
    type: str = AgentMessageType.OBSERVATION
    agent_id: str = Field(..., description="Agent 标识")
    command_id: str = Field(..., description="对应的指令ID")
    screenshot_base64: str = Field(..., description="截图 PNG base64 编码（主屏整屏）")
    window_meta: WindowMeta = Field(..., description="截图区域元数据（坐标系原点）")
    current_chat: Optional[str] = Field(default=None, description="当前聊天名称")
    timestamp: datetime = Field(default_factory=datetime.now)


class CommandResultMessage(BaseModel):
    """指令执行结果"""
    type: str = AgentMessageType.COMMAND_RESULT
    agent_id: str = Field(..., description="Agent 标识")
    command_id: str = Field(..., description="指令ID")
    success: bool = Field(..., description="是否成功")
    error: Optional[str] = Field(default=None, description="错误信息")
    data: Optional[Dict[str, Any]] = Field(default=None, description="额外返回数据")
    # 如果是 act 指令，可能附带执行后的新观测
    observation: Optional[Dict[str, Any]] = Field(default=None, description="执行后的观测")


class HeartbeatMessage(BaseModel):
    """心跳消息"""
    type: str = AgentMessageType.HEARTBEAT
    agent_id: str = Field(..., description="Agent 标识")
    timestamp: datetime = Field(default_factory=datetime.now)
    wechat_running: bool = Field(default=True, description="微信是否运行中")
    current_chat: Optional[str] = Field(default=None, description="当前所在聊天")


# ============================================================
# Server -> Agent 消息
# ============================================================

class HelloAckMessage(BaseModel):
    """握手确认"""
    type: str = ServerMessageType.HELLO_ACK
    success: bool = Field(default=True)
    server_time: datetime = Field(default_factory=datetime.now)
    message: str = Field(default="连接成功")


class SwitchChatCommand(BaseModel):
    """切换聊天指令"""
    type: str = ServerMessageType.SWITCH_CHAT
    command_id: str = Field(..., description="指令唯一ID")
    chat_name: str = Field(..., description="目标聊天/群名称")


class SendMessageCommand(BaseModel):
    """发送消息指令（传统方式，不经过 VL）"""
    type: str = ServerMessageType.SEND_MESSAGE
    command_id: str = Field(..., description="指令唯一ID")
    chat_name: str = Field(..., description="目标聊天/群名称")
    message: str = Field(..., description="要发送的消息内容")
    auto_switch: bool = Field(default=True, description="是否自动切换到目标聊天")


class ObserveCommand(BaseModel):
    """请求观测指令"""
    type: str = ServerMessageType.OBSERVE
    command_id: str = Field(..., description="指令唯一ID")
    include_chat_name: bool = Field(default=True, description="是否包含当前聊天名称")


class ActCommand(BaseModel):
    """执行动作指令"""
    type: str = ServerMessageType.ACT
    command_id: str = Field(..., description="指令唯一ID")
    actions: List[Dict[str, Any]] = Field(..., description="要执行的动作列表")
    observe_after: bool = Field(default=True, description="执行后是否立即观测")


class PingMessage(BaseModel):
    """心跳探测"""
    type: str = ServerMessageType.PING
    server_time: datetime = Field(default_factory=datetime.now)


# ============================================================
# 通用消息类型（用于解析）
# ============================================================

AgentMessage = Union[
    HelloMessage,
    MessageReceivedMessage,
    CommandResultMessage,
    HeartbeatMessage,
    ObservationMessage
]

ServerCommand = Union[
    HelloAckMessage,
    SwitchChatCommand,
    SendMessageCommand,
    ObserveCommand,
    ActCommand,
    PingMessage
]


# ============================================================
# 协议工具函数
# ============================================================

def parse_agent_message(data: Dict[str, Any]) -> Optional[AgentMessage]:
    """解析 Agent 发来的消息"""
    msg_type = data.get("type")
    
    try:
        if msg_type == AgentMessageType.HELLO:
            return HelloMessage(**data)
        elif msg_type == AgentMessageType.MESSAGE_RECEIVED:
            return MessageReceivedMessage(**data)
        elif msg_type == AgentMessageType.COMMAND_RESULT:
            return CommandResultMessage(**data)
        elif msg_type == AgentMessageType.HEARTBEAT:
            return HeartbeatMessage(**data)
        elif msg_type == AgentMessageType.OBSERVATION:
            return ObservationMessage(**data)
        else:
            return None
    except Exception:
        return None


def parse_server_command(data: Dict[str, Any]) -> Optional[ServerCommand]:
    """解析 Server 发来的指令"""
    msg_type = data.get("type")
    
    try:
        if msg_type == ServerMessageType.HELLO_ACK:
            return HelloAckMessage(**data)
        elif msg_type == ServerMessageType.SWITCH_CHAT:
            return SwitchChatCommand(**data)
        elif msg_type == ServerMessageType.SEND_MESSAGE:
            return SendMessageCommand(**data)
        elif msg_type == ServerMessageType.OBSERVE:
            return ObserveCommand(**data)
        elif msg_type == ServerMessageType.ACT:
            return ActCommand(**data)
        elif msg_type == ServerMessageType.PING:
            return PingMessage(**data)
        else:
            return None
    except Exception:
        return None


def parse_action(data: Dict[str, Any]) -> Optional[UIAction]:
    """解析动作"""
    action_type = data.get("action")
    
    try:
        if action_type == ActionType.CLICK:
            return ClickAction(**data)
        elif action_type == ActionType.TYPE:
            return TypeAction(**data)
        elif action_type == ActionType.KEY:
            return KeyAction(**data)
        elif action_type == ActionType.SCROLL:
            return ScrollAction(**data)
        elif action_type == ActionType.WAIT:
            return WaitAction(**data)
        else:
            return None
    except Exception:
        return None


# ============================================================
# 协议版本
# ============================================================

PROTOCOL_VERSION = "2.0.0"

