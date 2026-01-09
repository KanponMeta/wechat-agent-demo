"""
Server 配置
"""
import os
from typing import List, Optional

from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings


class GroupsConfig(BaseModel):
    """群名配置"""
    customer: str = Field(default="客户调度群", description="客户群名称")
    driver: str = Field(default="司机派单群", description="司机群名称")
    internal: str = Field(default="内部运维群", description="内部群名称")


class TriggerConfig(BaseModel):
    """触发规则配置"""
    agent_mention: str = Field(default="@调度助手", description="@的代理号名称")
    keyword: str = Field(default="调度：", description="触发关键词")


class ParserConfig(BaseModel):
    """解析配置"""
    confidence_threshold: float = Field(default=0.6, description="置信度阈值")
    max_retries: int = Field(default=1, description="最大重试次数")


class ClarifyConfig(BaseModel):
    """追问配置"""
    max_questions: int = Field(default=2, description="最多追问次数")
    required_fields: List[str] = Field(
        default=["origin", "destination"],
        description="必填字段"
    )


class LLMConfig(BaseModel):
    """LLM 配置"""
    vl_model: str = Field(default="qwen3-vl-plus", description="VL 模型名称")
    text_model: str = Field(default="qwen-max", description="文本模型名称")
    timeout: int = Field(default=60, description="超时时间")


class PollerConfig(BaseModel):
    """轮询器配置（ChatPoller 状态机）"""
    idle_interval: float = Field(default=5.0, description="空闲时轮询间隔（秒）")
    busy_retry_interval: float = Field(default=1.0, description="忙时重试间隔（秒）")
    no_agent_retry_interval: float = Field(default=2.0, description="无可用 Agent 时重试间隔（秒）")
    max_enter_group_retries: int = Field(default=2, description="进入群重试上限")
    max_scroll_bottom_retries: int = Field(default=3, description="滚到底重试上限")
    max_recover_retries: int = Field(default=2, description="UI 回退重试上限")
    use_vl_checker: bool = Field(default=True, description="是否使用 VL 校验器（False 则降级为最小模式）")


class ComputerUseConfig(BaseModel):
    """Computer Use 配置"""
    max_steps_per_task: int = Field(default=15, description="每个子任务最大步数")
    action_whitelist: List[str] = Field(
        default=["click", "type", "key", "scroll", "wait"],
        description="允许的动作类型"
    )
    verify_send: bool = Field(default=True, description="发送后是否验证")
    
    # Qwen3 Planner 相关配置
    use_qwen3_planner: bool = Field(
        default=True,
        description="是否使用新的 Qwen3 grounding planner（False 则使用旧实现）"
    )
    use_grounding: bool = Field(
        default=True,
        description="（Qwen3 planner 专用）是否使用 grounding 能力定位元素"
    )
    use_tools_api: bool = Field(
        default=True,
        description="（Qwen3 planner 专用）是否使用 tools API 进行结构化规划"
    )
    
    # 动作执行后等待 UI 稳定的时间（秒）
    action_settle_delay: float = Field(
        default=2.0,
        description="动作执行后等待 UI 稳定的时间（秒），让微信界面响应完成"
    )
    # 点击动作后的额外等待时间（因为点击通常会触发界面切换）
    click_settle_delay: float = Field(
        default=3.0,
        description="点击动作后的额外等待时间（秒），点击通常会触发界面切换需要更长时间"
    )
    
    # 屏幕分辨率校验（可选：用于确保 Agent 上报的截图分辨率与预期一致）
    expected_screen_width: int = Field(
        default=0,
        description="期望 Agent 主屏截图宽度（0 表示不校验）"
    )
    expected_screen_height: int = Field(
        default=0,
        description="期望 Agent 主屏截图高度（0 表示不校验）"
    )

class DatabaseConfig(BaseModel):
    """数据库配置"""
    url: str = Field(default="sqlite:///./data/tasks.db", description="数据库 URL")


class ServerSettings(BaseSettings):
    """服务器设置（从环境变量加载）"""
    # 服务器配置
    host: str = Field(default="0.0.0.0")
    port: int = Field(default=8705)
    debug: bool = Field(default=False)
    
    # DashScope API Key
    dashscope_api_key: str = Field(
        default="sk-a5b7f5a98d69465490c03cf881ec78ac",
        description="阿里云百炼 API Key"
    )
    
    # 安全配置
    agent_tokens: str = Field(
        default="demo-agent-token",
        description="允许的 Agent Token，逗号分隔"
    )
    api_key: str = Field(
        default="",
        description="API Key（可选，为空则不校验）"
    )
    
    # CORS
    cors_origins: str = Field(
        default="*",
        description="允许的 CORS 源，逗号分隔"
    )
    
    # 业务配置
    groups: GroupsConfig = Field(default_factory=GroupsConfig)
    trigger: TriggerConfig = Field(default_factory=TriggerConfig)
    parser: ParserConfig = Field(default_factory=ParserConfig)
    clarify: ClarifyConfig = Field(default_factory=ClarifyConfig)
    llm: LLMConfig = Field(default_factory=LLMConfig)
    computer_use: ComputerUseConfig = Field(default_factory=ComputerUseConfig)
    poller: PollerConfig = Field(default_factory=PollerConfig)
    database: DatabaseConfig = Field(default_factory=DatabaseConfig)
    
    class Config:
        env_prefix = "SERVER_"
        env_nested_delimiter = "__"
    
    def get_agent_tokens(self) -> List[str]:
        """获取允许的 Agent Token 列表"""
        return [t.strip() for t in self.agent_tokens.split(",") if t.strip()]
    
    def get_cors_origins(self) -> List[str]:
        """获取 CORS 源列表"""
        if self.cors_origins == "*":
            return ["*"]
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


# 全局设置实例
_settings: Optional[ServerSettings] = None


def get_settings() -> ServerSettings:
    """获取全局设置"""
    global _settings
    if _settings is None:
        _settings = ServerSettings()
    return _settings

