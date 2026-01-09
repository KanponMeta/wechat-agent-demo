"""
UI 状态检查器

轻量 VL 判定器：只做状态判断（is_chat_view/is_target_chat/is_at_bottom），不做动作规划
用于 ChatPoller 的显式状态机校验
"""
import json
import re
from dataclasses import dataclass
from typing import Optional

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
class UiState:
    """UI 状态判定结果"""
    success: bool
    is_chat_view: bool = False
    chat_title: str = ""
    is_target_chat: bool = False
    is_at_bottom: bool = False
    confidence: float = 0.0
    raw_model_text: str = ""
    error: Optional[str] = None


# 状态判定 prompt（只输出严格 JSON，不做动作规划）
UI_STATE_PROMPT = """你是一个微信桌面版截图分析助手。请仔细分析这张截图，判断以下 4 个问题：

【重要】微信桌面版的布局特点：
- 微信桌面版通常是**左右分栏布局**：左侧是会话列表，右侧是当前聊天区域
- 如果右侧区域显示了聊天内容（有消息气泡、顶部有群名/联系人名、底部有输入框），就应该判定为聊天界面
- 不要因为左侧有会话列表就判定为非聊天界面

1. is_chat_view: 当前是否处于微信聊天界面？
   - 聊天界面特征：**右侧区域**顶部有标题栏（群名/联系人名）、中部有消息气泡、底部有输入框
   - 非聊天界面：纯通讯录页面、设置页面、图片预览遮挡整个屏幕、弹窗遮挡聊天区域等
   - 只要右侧能看到聊天内容，就是聊天界面（即使左侧有会话列表）

2. chat_title: 如果是聊天界面，**右侧聊天区域顶部**显示的群名/联系人名是什么？
   - 注意看右侧区域的顶部标题，不是左侧列表中选中的项目
   - 如果不是聊天界面，返回空字符串

3. is_target_chat: 右侧聊天区域顶部标题是否为目标群「{target_chat_name}」？
   - 注意：微信群名后面可能会显示成员数量，如「客户调度群(3)」，这种情况应该判定为 true
   - 只要群名主体部分匹配即可，忽略后面的 (数字) 后缀

4. is_at_bottom: 聊天消息是否已滚动到最底部？
   - 底部特征：最新消息紧贴输入框上方、滚动条在最底、没有"查看更多消息"提示等
   - 如果不是聊天界面，返回 false

5. confidence: 你对以上判断的总体置信度（0.0~1.0）

请严格按照以下 JSON 格式输出，不要有任何其他内容：

```json
{{
  "is_chat_view": true,
  "chat_title": "群名或联系人名",
  "is_target_chat": true,
  "is_at_bottom": true,
  "confidence": 0.95
}}
```

注意：
- 只输出 JSON，不要解释
- 所有布尔值必须是 true 或 false（小写）
- chat_title 必须是字符串
- confidence 必须是 0.0~1.0 的浮点数

请分析截图并输出 JSON：
"""


class UiStateChecker:
    """
    UI 状态检查器
    
    从微信窗口截图中判断：是否聊天界面、是否目标群、是否到底
    用于 ChatPoller 的显式状态机校验
    """
    
    def __init__(self):
        self.settings = get_settings()
        self.model = self.settings.llm.vl_model
        
        # 设置 API Key
        if HAS_DASHSCOPE and self.settings.dashscope_api_key:
            dashscope.api_key = self.settings.dashscope_api_key
    
    async def analyze(
        self,
        screenshot_base64: str,
        target_chat_name: str
    ) -> UiState:
        """
        分析截图中的 UI 状态
        
        Args:
            screenshot_base64: 截图的 base64 编码
            target_chat_name: 目标群名（用于判断 is_target_chat）
            
        Returns:
            UiState: UI 状态判定结果
        """
        if not HAS_DASHSCOPE:
            return UiState(success=False, error="dashscope 库未安装")
        
        if not self.settings.dashscope_api_key:
            return UiState(success=False, error="DASHSCOPE_API_KEY 未配置")
        
        try:
            prompt = UI_STATE_PROMPT.format(target_chat_name=target_chat_name)
            
            messages = [
                {
                    "role": "user",
                    "content": [
                        {"image": f"data:image/png;base64,{screenshot_base64}"},
                        {"text": prompt}
                    ]
                }
            ]
            
            logger.info(f"[UI-STATE] 调用 VL 模型判定 UI 状态: {self.model}")
            logger.debug(f"[UI-STATE] 目标群名: {target_chat_name}")
            
            # 调用 DashScope
            response = MultiModalConversation.call(
                model=self.model,
                messages=messages,
            )
            
            if response.status_code != 200:
                error_msg = f"VL 模型调用失败: {response.code} - {response.message}"
                logger.error(f"[UI-STATE] ✗ {error_msg}")
                return UiState(success=False, error=error_msg)
            
            # 解析响应
            content = response.output.choices[0].message.content
            if isinstance(content, list):
                content = content[0].get("text", "")
            
            logger.debug(f"[UI-STATE] VL 模型响应: {content[:300]}...")
            
            # 解析 JSON
            result = self._parse_response(content)
            if result is None:
                logger.warning(f"[UI-STATE] ✗ 无法解析响应: {content[:200]}")
                return UiState(
                    success=False,
                    raw_model_text=content,
                    error=f"无法解析响应: {content[:100]}"
                )
            
            # 提取字段
            is_chat_view = bool(result.get("is_chat_view", False))
            chat_title = str(result.get("chat_title", "") or "")
            is_target_chat = bool(result.get("is_target_chat", False))
            is_at_bottom = bool(result.get("is_at_bottom", False))
            confidence = float(result.get("confidence", 0.0))
            
            # 二次校验 is_target_chat（防止模型误判）
            # 注意：微信群名后面会自动显示成员数量，如 "客户调度群(3)"
            # 所以使用前缀匹配或去除括号后缀再比较
            def normalize_chat_title(title: str) -> str:
                """去除群名后的成员数量后缀，如 '客户调度群(3)' -> '客户调度群'"""
                return re.sub(r'\(\d+\)$', '', title).strip()
            
            normalized_title = normalize_chat_title(chat_title)
            is_title_match = (
                normalized_title == target_chat_name or  # 去除后缀后精确匹配
                chat_title.startswith(target_chat_name)   # 或前缀匹配
            )
            
            if is_target_chat and not is_title_match:
                logger.warning(
                    f"[UI-STATE] 模型判定 is_target_chat=true 但 chat_title={chat_title} (normalized={normalized_title}) != {target_chat_name}，强制修正为 false"
                )
                is_target_chat = False
            elif not is_target_chat and is_title_match:
                # 模型可能因为成员数量后缀而误判为不匹配，这里修正
                logger.info(
                    f"[UI-STATE] 模型判定 is_target_chat=false 但 chat_title={chat_title} 匹配 {target_chat_name}，修正为 true"
                )
                is_target_chat = True
            
            # ═══════════════════════════════════════════════════════════════════
            # 宽松模式：放宽 is_chat_view 的判断
            # 微信桌面版是左右分栏布局（左侧列表 + 右侧聊天区域），VL 模型可能因为
            # 看到左侧列表就判定为"非聊天界面"。实际上如果能识别到 chat_title 且
            # 匹配目标群名，说明右侧已经是聊天界面了。
            # ═══════════════════════════════════════════════════════════════════
            if not is_chat_view and chat_title and is_title_match:
                logger.info(
                    f"[UI-STATE] 宽松模式：模型判定 is_chat_view=false 但 chat_title={chat_title!r} 匹配目标群，修正 is_chat_view=true"
                )
                is_chat_view = True
                is_target_chat = True  # 同时确保 is_target_chat 也为 True
            
            state = UiState(
                success=True,
                is_chat_view=is_chat_view,
                chat_title=chat_title,
                is_target_chat=is_target_chat,
                is_at_bottom=is_at_bottom,
                confidence=confidence,
                raw_model_text=content,
            )
            
            logger.info(
                f"[UI-STATE] ✓ 判定完成: "
                f"is_chat_view={is_chat_view}, "
                f"chat_title={chat_title!r}, "
                f"is_target_chat={is_target_chat}, "
                f"is_at_bottom={is_at_bottom}, "
                f"confidence={confidence:.2f}"
            )
            
            return state
            
        except Exception as e:
            logger.exception(f"[UI-STATE] 分析失败: {e}")
            return UiState(success=False, error=str(e))
    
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

