"""
Windows Agent 配置
"""
import os
from typing import Optional

from pydantic import Field
from pydantic_settings import BaseSettings


class AgentSettings(BaseSettings):
    """Agent 设置（从环境变量加载）"""
    # 服务器连接
    server_url: str = Field(
        default="ws://192.168.50.213:8705/ws/agent",
        description="服务器 WebSocket 地址"
    )
    agent_token: str = Field(
        default="demo-agent-token",
        description="鉴权 Token"
    )
    agent_id: str = Field(
        default="agent-001",
        description="Agent 唯一标识"
    )
    
    # 轮询配置
    poll_interval: float = Field(
        default=2.0,
        description="消息轮询间隔（秒）"
    )
    heartbeat_interval: float = Field(
        default=30.0,
        description="心跳间隔（秒）"
    )
    reconnect_interval: float = Field(
        default=5.0,
        description="重连间隔（秒）"
    )
    max_reconnect_attempts: int = Field(
        default=0,
        description="最大重连次数（0=无限）"
    )
    
    # 微信配置
    customer_group: str = Field(
        default="客户调度群",
        description="监听的客户群名称"
    )
    wechat_window_class: str = Field(
        default="WeChatMainWndForPC",
        description="微信窗口类名"
    )
    wechat_process_name: str = Field(
        default="WeChat.exe",
        description="微信进程名"
    )
    
    class Config:
        env_prefix = "AGENT_"


# 全局配置实例
_config: Optional[AgentSettings] = None


def get_agent_config() -> AgentSettings:
    """获取全局配置"""
    global _config
    if _config is None:
        _config = AgentSettings()
    return _config

