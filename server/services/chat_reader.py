"""
ChatReader - 从微信截图中提取聊天记录

使用 VL 模型从截图中识别并提取最新的聊天消息
"""
import json
import re
from typing import List, Optional
from dataclasses import dataclass

from loguru import logger

try:
    import dashscope
    from dashscope import MultiModalConversation
    HAS_DASHSCOPE = True
except ImportError:
    HAS_DASHSCOPE = False
    logger.warning("dashscope 库未安装")

from server.config import get_settings


@dataclass
class ChatMessage:
    """聊天消息"""
    sender: str
    content: str
    is_self: bool = False


@dataclass
class ChatReadResult:
    """读取结果"""
    success: bool
    chat_name: Optional[str] = None
    messages: List[ChatMessage] = None
    # 模型“尽量完整抄写”的可见文字（用于调试：确认 server 到底识别到了什么）
    full_text: str = ""
    # 原始模型响应文本（用于调试解析问题）
    raw_model_text: str = ""
    error: Optional[str] = None
    
    def __post_init__(self):
        if self.messages is None:
            self.messages = []


# 提取聊天记录的提示词
CHAT_READER_PROMPT = """你是一个微信截图分析助手。请仔细分析这张微信聊天界面的截图，提取以下信息：

1. 当前聊天窗口的群名/联系人名称
2. 最新的聊天消息（最多提取最新的 {max_messages} 条）
3. full_text：把截图中你能看清的所有中文/英文文字尽量完整抄写出来（保持换行，无法识别的可略过）

对于每条消息，需要识别：
- sender: 发送者昵称（如果是自己发的消息，写 "我"）
- content: 消息内容（纯文本）
- is_self: 是否是自己发的消息（true/false）

请严格按照以下 JSON 格式输出，不要有任何其他内容：

```json
{{
  "chat_name": "群名或联系人名称",
  "full_text": "截图中可见文字的尽量完整抄写（可多行）",
  "messages": [
    {{
      "sender": "发送者昵称",
      "content": "消息内容",
      "is_self": false
    }}
  ]
}}
```

注意事项：
- 只提取文字消息，忽略图片、表情包、语音等
- 消息按时间顺序排列，最新的在最后
- 如果看不清或无法识别，对应字段填空字符串
- 群名通常在窗口顶部标题栏
- 自己发的消息通常在右侧，对方的在左侧
- 如果截图不是聊天界面（如通讯录页面），返回空 messages 数组
- full_text 不要求结构化，重点是“尽量完整把能看清的文字抄出来”，用于调试

请分析截图并输出 JSON：
"""


class ChatReader:
    """
    聊天记录读取器
    
    从微信窗口截图中提取当前群名和最新聊天消息
    """
    
    def __init__(self):
        self.settings = get_settings()
        self.model = self.settings.llm.vl_model
        
        # 设置 API Key
        if HAS_DASHSCOPE and self.settings.dashscope_api_key:
            dashscope.api_key = self.settings.dashscope_api_key
    
    async def read_chat(
        self,
        screenshot_base64: str,
        max_messages: int = 10
    ) -> ChatReadResult:
        """
        从截图中读取聊天记录
        
        Args:
            screenshot_base64: 截图的 base64 编码
            max_messages: 最多提取多少条消息
            
        Returns:
            ChatReadResult: 读取结果
        """
        if not HAS_DASHSCOPE:
            return ChatReadResult(success=False, error="dashscope 库未安装")
        
        if not self.settings.dashscope_api_key:
            return ChatReadResult(success=False, error="DASHSCOPE_API_KEY 未配置")
        
        try:
            prompt = CHAT_READER_PROMPT.format(max_messages=max_messages)
            
            messages = [
                {
                    "role": "user",
                    "content": [
                        {"image": f"data:image/png;base64,{screenshot_base64}"},
                        {"text": prompt}
                    ]
                }
            ]
            
            logger.info(f"[CHAT-READER] 调用 VL 模型提取聊天记录: {self.model}")
            
            # 调用 DashScope
            response = MultiModalConversation.call(
                model=self.model,
                messages=messages,
            )
            
            if response.status_code != 200:
                error_msg = f"VL 模型调用失败: {response.code} - {response.message}"
                logger.error(f"[CHAT-READER] ✗ {error_msg}")
                return ChatReadResult(success=False, error=error_msg)
            
            # 解析响应
            content = response.output.choices[0].message.content
            if isinstance(content, list):
                content = content[0].get("text", "")
            
            logger.debug(f"[CHAT-READER] VL 模型响应: {content[:300]}...")
            
            # 解析 JSON
            result = self._parse_response(content)
            if result is None:
                logger.warning(f"[CHAT-READER] ✗ 无法解析响应: {content[:200]}")
                return ChatReadResult(success=False, raw_model_text=content, error=f"无法解析响应: {content[:100]}")
            
            chat_name = result.get("chat_name", "")
            full_text = result.get("full_text", "") or ""
            raw_messages = result.get("messages", [])
            
            # 转换为 ChatMessage 对象
            chat_messages = []
            for msg in raw_messages:
                if isinstance(msg, dict):
                    chat_messages.append(ChatMessage(
                        sender=msg.get("sender", ""),
                        content=msg.get("content", ""),
                        is_self=msg.get("is_self", False)
                    ))
            
            logger.info(f"[CHAT-READER] ✓ 提取完成: 群名={chat_name}, 消息数={len(chat_messages)}")
            
            return ChatReadResult(
                success=True,
                chat_name=chat_name,
                messages=chat_messages,
                full_text=full_text,
                raw_model_text=content,
            )
            
        except Exception as e:
            logger.exception(f"[CHAT-READER] 读取失败: {e}")
            return ChatReadResult(success=False, error=str(e))
    
    def _parse_response(self, content: str) -> Optional[dict]:
        """解析 VL 模型的响应"""
        content = content.strip()
        
        # 尝试直接解析 JSON
        try:
            if content.startswith("{"):
                return json.loads(content)
        except json.JSONDecodeError:
            pass
        
        # 尝试从代码块中提取
        code_block_pattern = r'```(?:json)?\s*([\s\S]*?)\s*```'
        match = re.search(code_block_pattern, content)
        if match:
            try:
                return json.loads(match.group(1))
            except json.JSONDecodeError:
                pass
        
        # 尝试提取 JSON 对象
        brace_pattern = r'\{[\s\S]*\}'
        match = re.search(brace_pattern, content)
        if match:
            try:
                return json.loads(match.group(0))
            except json.JSONDecodeError:
                pass
        
        return None

