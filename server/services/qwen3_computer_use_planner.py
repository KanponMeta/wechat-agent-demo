"""
Qwen3 Computer Use Planner

使用 Qwen3-VL 的 grounding 能力和 tools API 进行视觉规划
相比传统实现，提供更精确的元素定位和结构化的动作规划
"""

import asyncio
import json
import re
import hashlib
from typing import Any, Dict, List, Optional, Tuple

from loguru import logger

try:
    import dashscope
    from dashscope import MultiModalConversation

    HAS_DASHSCOPE = True
except ImportError:
    HAS_DASHSCOPE = False
    logger.warning("dashscope 库未安装")

from server.config import get_settings
from server.utils.debug_log import dbglog


# Qwen3-VL 坐标归一化范围
COORDINATE_NORMALIZE_MAX = 1000


# Computer Use 工具定义（Function Calling Schema）
COMPUTER_USE_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "click_element",
            "description": "点击屏幕上的指定 UI 元素",
            "parameters": {
                "type": "object",
                "properties": {
                    "element": {
                        "type": "string",
                        "description": "要点击的元素描述，如'微信搜索框'、'发送按钮'、'客户调度群聊天项'等"
                    },
                    "button": {
                        "type": "string",
                        "enum": ["left", "right"],
                        "default": "left",
                        "description": "鼠标按键，默认左键"
                    }
                },
                "required": ["element"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "type_text",
            "description": "在指定输入框中输入文本。会自动先点击输入框激活焦点，再输入文本",
            "parameters": {
                "type": "object",
                "properties": {
                    "text": {
                        "type": "string",
                        "description": "要输入的文本内容"
                    },
                    "target_element": {
                        "type": "string",
                        "description": "目标输入框描述，如'底部输入框'、'搜索框'等。如果提供，会先点击该元素激活焦点"
                    },
                    "clear_first": {
                        "type": "boolean",
                        "default": False,
                        "description": "是否先清空输入框"
                    }
                },
                "required": ["text"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "press_key",
            "description": "按下键盘按键或组合键",
            "parameters": {
                "type": "object",
                "properties": {
                    "key": {
                        "type": "string",
                        "description": "按键名称，支持: enter, escape, tab, backspace, ctrl+a, ctrl+c, ctrl+v, ctrl+f 等"
                    }
                },
                "required": ["key"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "scroll_area",
            "description": "在指定区域滚动",
            "parameters": {
                "type": "object",
                "properties": {
                    "area": {
                        "type": "string",
                        "description": "要滚动的区域描述，如'聊天列表'、'消息区域'等"
                    },
                    "direction": {
                        "type": "string",
                        "enum": ["up", "down"],
                        "description": "滚动方向"
                    },
                    "amount": {
                        "type": "integer",
                        "default": 3,
                        "description": "滚动量（绝对值）"
                    }
                },
                "required": ["area", "direction"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "wait",
            "description": "等待指定时间",
            "parameters": {
                "type": "object",
                "properties": {
                    "seconds": {
                        "type": "number",
                        "description": "等待的秒数"
                    }
                },
                "required": ["seconds"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "task_complete",
            "description": "标记任务已完成",
            "parameters": {
                "type": "object",
                "properties": {
                    "reason": {
                        "type": "string",
                        "description": "任务完成的原因"
                    }
                }
            }
        }
    }
]


# 系统提示词（用于 tools API）
SYSTEM_PROMPT_WITH_TOOLS = """你是一个 Windows 微信桌面端自动化助手。

当前任务目标：{goal}

【截图说明】
这是 Windows 主屏幕截图，你需要仔细观察微信窗口并规划下一步动作。
微信桌面版是**左右分栏布局**：左侧是会话列表，右侧是当前聊天区域。

【你的能力】
你可以使用以下工具来完成任务：
- click_element: 点击指定的 UI 元素（我会帮你定位元素位置）
- type_text: 在输入框中输入文本（建议提供 target_element 参数指定输入框，会自动先点击激活焦点再输入）
- press_key: 按键盘按键
- scroll_area: 滚动指定区域
- wait: 等待一段时间
- task_complete: 完成任务

【操作流程】
1. 仔细观察截图中的微信窗口状态
2. 根据任务目标，选择一个合适的工具
3. 描述要操作的元素时要准确具体（如"左侧聊天列表中的客户调度群"）
4. 每次只执行一个动作
5. 任务完成时调用 task_complete

【重要：避免重复操作】
- 如果历史动作中已经执行过某个操作，请检查是否已经达成目标
- 不要重复执行相同的点击操作，如果点击后界面没变化，可能是已经在目标状态了
- 对于"进入某个群聊"类任务：如果右侧聊天区域顶部已经显示该群名（可能带成员数量如"(3)"），说明已经进入该群，应调用 task_complete

【何时调用 task_complete】
- 进入群聊任务：右侧聊天区域顶部显示目标群名时
- 发送消息任务：消息已发送到聊天区域时
- 如果你发现自己连续执行了相同的动作（如连续点击同一个元素），请停下来检查是否任务已完成

【历史动作】
{history_context}

请根据当前截图和任务目标，选择下一步要执行的工具。
"""


class Qwen3ComputerUsePlanner:
    """
    Qwen3 Computer Use 视觉规划器
    
    使用 Qwen3-VL 的官方能力进行视觉规划：
    - Visual Grounding: 精确定位 UI 元素
    - Tools API: 结构化的动作规划
    """

    def __init__(self):
        self.settings = get_settings()
        self.model = self.settings.llm.vl_model
        self.max_steps = self.settings.computer_use.max_steps_per_task
        self.action_whitelist = set(self.settings.computer_use.action_whitelist)
        
        # 功能开关
        self.use_grounding = self.settings.computer_use.use_grounding
        self.use_tools_api = self.settings.computer_use.use_tools_api

        # 设置 API Key
        if HAS_DASHSCOPE and self.settings.dashscope_api_key:
            dashscope.api_key = self.settings.dashscope_api_key
        
        logger.info(f"[Qwen3Planner] 初始化完成 (grounding={self.use_grounding}, tools={self.use_tools_api})")

    async def plan_next_action(
        self,
        screenshot_base64: str,
        goal: str,
        step_count: int = 0,
        history: List[dict] = None,
        screen_width: int = 1920,
        screen_height: int = 1080,
    ) -> Tuple[Optional[dict], str]:
        """
        根据截图和目标规划下一步动作（使用 tools API）

        Args:
            screenshot_base64: 截图的 base64 编码
            goal: 当前任务目标
            step_count: 当前步数
            history: 历史动作记录
            screen_width: 截图宽度（像素）
            screen_height: 截图高度（像素）

        Returns:
            Tuple[action_dict, thought]: (动作字典, 思考过程) 或 (None, error_message)
        """
        if not HAS_DASHSCOPE:
            return None, "dashscope 库未安装"

        if not self.settings.dashscope_api_key:
            return None, "DASHSCOPE_API_KEY 未配置"

        # 检查步数上限
        if step_count >= self.max_steps:
            logger.warning(f"已达到步数上限 ({self.max_steps})，任务失败")
            return None, f"步数超限 ({step_count}/{self.max_steps})"

        # 保存截图尺寸，用于坐标转换
        self._current_screen_width = screen_width
        self._current_screen_height = screen_height

        try:
            # 构建历史上下文
            history_context = ""
            if history:
                recent = history[-3:]  # 只取最近3步
                history_context = "\n".join(
                    [
                        f"步骤 {i+1}: {h.get('thought', '')} -> {h.get('action', {}).get('type', '')}"
                        for i, h in enumerate(recent)
                    ]
                )
            else:
                history_context = "（无历史动作）"

            # 构建系统提示词
            system_prompt = SYSTEM_PROMPT_WITH_TOOLS.format(
                goal=goal,
                history_context=history_context,
            )

            messages = [
                {
                    "role": "user",
                    "content": [
                        {"image": f"data:image/png;base64,{screenshot_base64}"},
                        {"text": system_prompt},
                    ],
                }
            ]

            logger.info(f"[Qwen3-VL] 调用模型: {self.model} (使用 tools API)")
            logger.debug(f"[Qwen3-VL] 目标: {goal[:50]}...")

            # 调用 DashScope（带 tools）
            if self.use_tools_api:
                response = MultiModalConversation.call(
                    model=self.model,
                    messages=messages,
                    tools=COMPUTER_USE_TOOLS,
                    result_format='message',
                )
            else:
                # 降级：不使用 tools API
                response = MultiModalConversation.call(
                    model=self.model,
                    messages=messages,
                )

            if response.status_code != 200:
                error_msg = f"VL 模型调用失败: {response.code} - {response.message}"
                logger.error(f"[Qwen3-VL] ✗ {error_msg}")
                return None, error_msg

            # 解析响应
            message = response.output.choices[0].message
            
            # 检查是否有 tool_calls
            tool_calls = message.get('tool_calls')
            if tool_calls and len(tool_calls) > 0:
                # 处理工具调用
                return await self._handle_tool_call(
                    tool_calls[0],
                    screenshot_base64,
                    screen_width,
                    screen_height,
                )
            else:
                # 没有工具调用，尝试从文本中提取动作
                content = message.get('content', '')
                if isinstance(content, list):
                    content = content[0].get("text", "") if content else ""
                
                logger.warning(f"[Qwen3-VL] 模型未返回 tool_calls，尝试解析文本响应")
                return None, f"模型未返回工具调用: {content[:100]}"

        except Exception as e:
            logger.exception(f"规划失败: {e}")
            return None, str(e)

    async def _handle_tool_call(
        self,
        tool_call: dict,
        screenshot_base64: str,
        screen_width: int,
        screen_height: int,
    ) -> Tuple[Optional[dict], str]:
        """
        处理模型返回的工具调用
        
        Args:
            tool_call: 工具调用对象
            screenshot_base64: 截图（用于 grounding）
            screen_width: 屏幕宽度
            screen_height: 屏幕高度
            
        Returns:
            Tuple[action_dict, thought]
        """
        function = tool_call.get('function', {})
        function_name = function.get('name', '')
        arguments_str = function.get('arguments', '{}')
        
        try:
            arguments = json.loads(arguments_str)
        except json.JSONDecodeError:
            logger.error(f"无法解析工具参数: {arguments_str}")
            return None, f"工具参数解析失败: {arguments_str}"

        logger.info(f"[Qwen3-VL] 工具调用: {function_name}({arguments})")

        # 处理不同的工具调用
        if function_name == "click_element":
            element = arguments.get("element", "")
            button = arguments.get("button", "left")
            
            if not element:
                return None, "click_element 缺少 element 参数"
            
            # 使用 grounding 定位元素
            if self.use_grounding:
                bbox = await self._locate_element_with_grounding(
                    screenshot_base64, element
                )
                if bbox is None:
                    return None, f"无法定位元素: {element}"
                
                # 转换为像素坐标
                center_x, center_y = self._convert_bbox_to_center_pixel(bbox)
            else:
                # 降级：使用屏幕中心
                logger.warning(f"[Qwen3-VL] grounding 已禁用，使用屏幕中心")
                center_x, center_y = screen_width // 2, screen_height // 2
            
            return {
                "action": "click",
                "x": center_x,
                "y": center_y,
                "button": button,
                "double": False,
            }, f"点击 {element}"

        elif function_name == "type_text":
            text = arguments.get("text", "")
            target_element = arguments.get("target_element", "")
            clear_first = arguments.get("clear_first", False)
            
            if not text:
                return None, "type_text 缺少 text 参数"
            
            # 如果提供了 target_element，先定位并点击该元素激活焦点
            if target_element and self.use_grounding:
                bbox = await self._locate_element_with_grounding(
                    screenshot_base64, target_element
                )
                if bbox is not None:
                    center_x, center_y = self._convert_bbox_to_center_pixel(bbox)
                    # 返回复合动作：先点击激活，再输入
                    return {
                        "action": "type",
                        "text": text,
                        "clear_first": clear_first,
                        "click_first": True,
                        "click_x": center_x,
                        "click_y": center_y,
                    }, f"点击 {target_element} 并输入文本: {text[:20]}..."
                else:
                    logger.warning(f"[Qwen3-VL] 无法定位 target_element: {target_element}，将直接输入")
            
            return {
                "action": "type",
                "text": text,
                "clear_first": clear_first,
            }, f"输入文本: {text[:20]}..."

        elif function_name == "press_key":
            key = arguments.get("key", "")
            
            if not key:
                return None, "press_key 缺少 key 参数"
            
            return {
                "action": "key",
                "key": key.lower(),
            }, f"按键: {key}"

        elif function_name == "scroll_area":
            area = arguments.get("area", "")
            direction = arguments.get("direction", "down")
            amount = arguments.get("amount", 3)
            
            if not area:
                return None, "scroll_area 缺少 area 参数"
            
            # 使用 grounding 定位滚动区域
            if self.use_grounding:
                bbox = await self._locate_element_with_grounding(
                    screenshot_base64, area
                )
                if bbox is None:
                    return None, f"无法定位滚动区域: {area}"
                
                center_x, center_y = self._convert_bbox_to_center_pixel(bbox)
            else:
                center_x, center_y = screen_width // 2, screen_height // 2
            
            # 转换滚动方向
            delta = -amount if direction == "down" else amount
            
            return {
                "action": "scroll",
                "x": center_x,
                "y": center_y,
                "delta": delta,
            }, f"在 {area} 向{direction}滚动"

        elif function_name == "wait":
            seconds = arguments.get("seconds", 1.0)
            
            return {
                "action": "wait",
                "seconds": float(seconds),
            }, f"等待 {seconds} 秒"

        elif function_name == "task_complete":
            reason = arguments.get("reason", "任务完成")
            
            return {
                "type": "done",
                "action": "done",
            }, reason

        else:
            return None, f"未知的工具: {function_name}"

    async def _locate_element_with_grounding(
        self,
        screenshot_base64: str,
        element_description: str,
    ) -> Optional[List[int]]:
        """
        使用 Qwen3-VL grounding 能力定位元素
        
        Args:
            screenshot_base64: 截图
            element_description: 元素描述
            
        Returns:
            bbox: [x1, y1, x2, y2] 归一化到 [0, 1000]，或 None
        """
        try:
            # 构建 grounding prompt - 明确指定输出格式
            prompt = f"""在这张微信截图中，找到【{element_description}】的位置。
请使用以下格式输出边界框坐标：<box>(x1,y1),(x2,y2)</box>
其中 (x1,y1) 是左上角坐标，(x2,y2) 是右下角坐标，坐标值范围 0-1000。
只输出一个 <box> 标签，不要输出其他内容。"""
            
            messages = [
                {
                    "role": "user",
                    "content": [
                        {"image": f"data:image/png;base64,{screenshot_base64}"},
                        {"text": prompt},
                    ],
                }
            ]
            
            logger.debug(f"[Qwen3-Grounding] 定位元素: {element_description}")
            
            # 调用模型（不使用 tools）
            response = MultiModalConversation.call(
                model=self.model,
                messages=messages,
            )
            
            if response.status_code != 200:
                logger.error(f"[Qwen3-Grounding] 调用失败: {response.message}")
                return None
            
            # 解析响应
            content = response.output.choices[0].message.content
            if isinstance(content, list):
                content = content[0].get("text", "") if content else ""
            
            logger.debug(f"[Qwen3-Grounding] 响应: {content[:200]}...")
            
            # 解析 <box>(x1,y1),(x2,y2)</box> 格式
            # Qwen3-VL 的输出格式可能是: <box>(85,52),(245,78)</box>
            pattern = r'<box>\((\d+),(\d+)\),\((\d+),(\d+)\)</box>'
            match = re.search(pattern, content)
            
            if match:
                x1, y1, x2, y2 = [int(match.group(i)) for i in range(1, 5)]
                logger.info(f"[Qwen3-Grounding] ✓ 定位成功: {element_description} -> bbox({x1},{y1},{x2},{y2})")
                return [x1, y1, x2, y2]
            
            # 尝试其他可能的格式
            # 格式2: <box>x1,y1,x2,y2</box>
            pattern2 = r'<box>(\d+),(\d+),(\d+),(\d+)</box>'
            match2 = re.search(pattern2, content)
            if match2:
                x1, y1, x2, y2 = [int(match2.group(i)) for i in range(1, 5)]
                logger.info(f"[Qwen3-Grounding] ✓ 定位成功 (格式2): {element_description} -> bbox({x1},{y1},{x2},{y2})")
                return [x1, y1, x2, y2]
            
            # 格式2b: <box>(x1,y1),(x2,y2)</box> (两点坐标格式)
            pattern2b = r'<box>\((\d+),(\d+)\),\((\d+),(\d+)\)</box>'
            match2b = re.search(pattern2b, content)
            if match2b:
                x1, y1, x2, y2 = [int(match2b.group(i)) for i in range(1, 5)]
                logger.info(f"[Qwen3-Grounding] ✓ 定位成功 (格式2b-两点): {element_description} -> bbox({x1},{y1},{x2},{y2})")
                return [x1, y1, x2, y2]
            
            # 格式3: <box x1="208" y1="57" x2="300" y2="76" /> (XML 属性格式)
            pattern3 = r'<box\s+x1="(\d+)"\s+y1="(\d+)"\s+x2="(\d+)"\s+y2="(\d+)"\s*/?\s*>'
            match3 = re.search(pattern3, content)
            if match3:
                x1, y1, x2, y2 = [int(match3.group(i)) for i in range(1, 5)]
                logger.info(f"[Qwen3-Grounding] ✓ 定位成功 (格式3-XML): {element_description} -> bbox({x1},{y1},{x2},{y2})")
                return [x1, y1, x2, y2]
            
            # 格式4: 更宽松的 XML 属性匹配（属性顺序可能不同）
            x1_match = re.search(r'x1="(\d+)"', content)
            y1_match = re.search(r'y1="(\d+)"', content)
            x2_match = re.search(r'x2="(\d+)"', content)
            y2_match = re.search(r'y2="(\d+)"', content)
            if x1_match and y1_match and x2_match and y2_match:
                x1 = int(x1_match.group(1))
                y1 = int(y1_match.group(1))
                x2 = int(x2_match.group(1))
                y2 = int(y2_match.group(1))
                logger.info(f"[Qwen3-Grounding] ✓ 定位成功 (格式4-XML宽松): {element_description} -> bbox({x1},{y1},{x2},{y2})")
                return [x1, y1, x2, y2]
            
            # 格式5: <box>[[x1, y1, x2, y2]]</box> (JSON 数组格式，兜底)
            pattern5 = r'<box>\[\[(\d+),\s*(\d+),\s*(\d+),\s*(\d+)\]\]</box>'
            match5 = re.search(pattern5, content)
            if match5:
                x1, y1, x2, y2 = [int(match5.group(i)) for i in range(1, 5)]
                logger.info(f"[Qwen3-Grounding] ✓ 定位成功 (格式5-JSON数组): {element_description} -> bbox({x1},{y1},{x2},{y2})")
                return [x1, y1, x2, y2]
            
            # 格式6: <box>(x1,y1),(x2,y2) 宽松匹配（可能没有闭合标签）
            pattern6 = r'<box>\((\d+),\s*(\d+)\),\s*\((\d+),\s*(\d+)\)'
            match6 = re.search(pattern6, content)
            if match6:
                x1, y1, x2, y2 = [int(match6.group(i)) for i in range(1, 5)]
                logger.info(f"[Qwen3-Grounding] ✓ 定位成功 (格式6-两点宽松): {element_description} -> bbox({x1},{y1},{x2},{y2})")
                return [x1, y1, x2, y2]
            
            # 终极兜底：从 <box>...</box> 中提取所有数字，如果正好4个就使用
            box_match = re.search(r'<box>(.*?)</box>', content, re.DOTALL)
            if box_match:
                box_content = box_match.group(1)
                numbers = re.findall(r'\d+', box_content)
                if len(numbers) == 4:
                    x1, y1, x2, y2 = [int(n) for n in numbers]
                    logger.info(f"[Qwen3-Grounding] ✓ 定位成功 (通用解析): {element_description} -> bbox({x1},{y1},{x2},{y2})")
                    return [x1, y1, x2, y2]
            
            # 终极兜底2：从整个内容中提取 <box> 后的所有数字
            box_start_match = re.search(r'<box>', content)
            if box_start_match:
                after_box = content[box_start_match.end():]
                numbers = re.findall(r'\d+', after_box[:50])  # 只取前50个字符
                if len(numbers) >= 4:
                    x1, y1, x2, y2 = [int(n) for n in numbers[:4]]
                    logger.info(f"[Qwen3-Grounding] ✓ 定位成功 (终极兜底): {element_description} -> bbox({x1},{y1},{x2},{y2})")
                    return [x1, y1, x2, y2]
            
            logger.warning(f"[Qwen3-Grounding] ✗ 无法解析边界框: {content[:100]}")
            return None
            
        except Exception as e:
            logger.exception(f"[Qwen3-Grounding] 定位失败: {e}")
            return None

    def _convert_bbox_to_center_pixel(self, bbox: List[int]) -> Tuple[int, int]:
        """
        将 Qwen3-VL 返回的边界框转换为中心点的像素坐标
        
        Args:
            bbox: [x1, y1, x2, y2]，归一化到 [0, 1000]
            
        Returns:
            (center_x, center_y): 像素坐标
        """
        if not bbox or len(bbox) < 4:
            raise ValueError(f"无效的 bbox: {bbox}")
        
        x1, y1, x2, y2 = bbox[0], bbox[1], bbox[2], bbox[3]
        
        # 计算归一化坐标下的中心点
        center_x_norm = (x1 + x2) / 2
        center_y_norm = (y1 + y2) / 2
        
        screen_width = getattr(self, "_current_screen_width", 1920)
        screen_height = getattr(self, "_current_screen_height", 1080)
        
        # 转换为像素坐标（修复了旧版本的 /2 bug）
        center_x = int(round(center_x_norm * screen_width / COORDINATE_NORMALIZE_MAX))
        center_y = int(round(center_y_norm * screen_height / COORDINATE_NORMALIZE_MAX))
        
        # 确保坐标在有效范围内
        center_x = max(0, min(center_x, screen_width - 1))
        center_y = max(0, min(center_y, screen_height - 1))
        
        # 同时计算 bbox 的像素坐标用于日志
        pixel_x1 = int(round(x1 * screen_width / COORDINATE_NORMALIZE_MAX))
        pixel_y1 = int(round(y1 * screen_height / COORDINATE_NORMALIZE_MAX))
        pixel_x2 = int(round(x2 * screen_width / COORDINATE_NORMALIZE_MAX))
        pixel_y2 = int(round(y2 * screen_height / COORDINATE_NORMALIZE_MAX))
        
        logger.info(
            f"[COORD] bbox转换: 归一化({x1},{y1},{x2},{y2}) -> "
            f"像素bbox({pixel_x1},{pixel_y1},{pixel_x2},{pixel_y2}) -> "
            f"中心点({center_x},{center_y}) [屏幕: {screen_width}x{screen_height}]"
        )
        
        return center_x, center_y


class Qwen3ComputerUseTask:
    """
    Qwen3 Computer Use 任务
    
    封装一个完整的 UI 任务（如：发送消息到某群）
    使用 Qwen3ComputerUsePlanner 进行规划
    """

    def __init__(self, gateway, planner: Qwen3ComputerUsePlanner):
        self.gateway = gateway
        self.planner = planner
        self.settings = get_settings()

    async def execute(
        self, agent_id: str, goal: str, max_steps: int = None
    ) -> Tuple[bool, str]:
        """
        执行 Computer Use 任务

        Args:
            agent_id: Agent ID
            goal: 任务目标
            max_steps: 最大步数（默认使用配置）

        Returns:
            Tuple[success, message]
        """
        if max_steps is None:
            max_steps = self.settings.computer_use.max_steps_per_task

        history = []

        logger.info("=" * 60)
        logger.info(f"[Qwen3-WORKFLOW] ★ 开始 Computer Use 任务")
        logger.info(f"[Qwen3-WORKFLOW]   目标: {goal}")
        logger.info(f"[Qwen3-WORKFLOW]   最大步数: {max_steps}")
        logger.info("=" * 60)

        for step in range(max_steps):
            logger.info(f"[Qwen3-WORKFLOW] ━━━ 步骤 {step + 1}/{max_steps} ━━━")

            # 1. 观测（截图）
            logger.info(f"[Qwen3-WORKFLOW]   [1/3] 观测 (截图)...")
            observation = await self.gateway.observe(agent_id)
            if not observation:
                logger.error(f"[Qwen3-WORKFLOW] ✗ 任务失败: 观测失败")
                return False, "观测失败"

            screenshot = observation.get("screenshot_base64")
            if not screenshot:
                logger.error(f"[Qwen3-WORKFLOW] ✗ 任务失败: 截图为空")
                return False, "截图为空"

            # 获取截图尺寸，用于坐标转换
            window_meta = observation.get("window_meta") or {}
            screen_width = window_meta.get("width", 1920)
            screen_height = window_meta.get("height", 1080)

            logger.info(
                f"[Qwen3-WORKFLOW]   [1/3] ✓ 观测完成 (截图尺寸: {screen_width}x{screen_height})"
            )

            # 用截图内容做一个短 hash，用于判断"界面是否变化"
            try:
                screen_hash = hashlib.md5(screenshot.encode("utf-8")).hexdigest()[:10]
            except Exception:
                screen_hash = None

            # 2. 规划（调用 Qwen3-VL 模型）
            logger.info(f"[Qwen3-WORKFLOW]   [2/3] 规划 (调用 Qwen3-VL + tools)...")
            action, thought = await self.planner.plan_next_action(
                screenshot_base64=screenshot,
                goal=goal,
                step_count=step,
                history=history,
                screen_width=screen_width,
                screen_height=screen_height,
            )

            if action is None:
                logger.error(f"[Qwen3-WORKFLOW] ✗ 任务失败: 规划失败 - {thought}")
                return False, f"规划失败: {thought}"

            # 记录历史
            history.append(
                {"thought": thought, "action": action, "screen_hash": screen_hash}
            )

            action_type = action.get("type") or action.get("action", "unknown")
            logger.info(f"[Qwen3-WORKFLOW]   [2/3] ✓ 规划完成: {action_type}")
            logger.info(f"[Qwen3-WORKFLOW]         思考: {thought}")

            # ═══════════════════════════════════════════════════════════════════
            # 检测重复操作：如果连续 3 次执行相同的点击操作，认为可能已完成
            # ═══════════════════════════════════════════════════════════════════
            if len(history) >= 3 and action_type == "click":
                recent_3 = history[-3:]
                # 检查最近3次是否都是点击相同元素
                all_same_click = all(
                    h.get("action", {}).get("type") == "click" or 
                    h.get("action", {}).get("action") == "click"
                    for h in recent_3
                )
                if all_same_click:
                    # 提取元素描述进行比较
                    elements = [h.get("thought", "") for h in recent_3]
                    if len(set(elements)) == 1:
                        logger.warning(
                            f"[Qwen3-WORKFLOW] 检测到重复操作：连续 3 次点击相同元素 ({elements[0][:30]}...)"
                        )
                        logger.info("[Qwen3-WORKFLOW] ★ 推测任务已完成（重复操作检测）")
                        return True, "任务完成（重复操作检测）"

            # 3. 检查是否完成
            if action.get("type") == "done" or action.get("action") == "done":
                logger.info("=" * 60)
                logger.info(f"[Qwen3-WORKFLOW] ★ 任务完成!")
                logger.info(f"[Qwen3-WORKFLOW]   目标: {goal[:50]}")
                logger.info(f"[Qwen3-WORKFLOW]   步数: {step + 1}/{max_steps}")
                logger.info("=" * 60)
                return True, "任务完成"

            # 4. 执行动作
            logger.info(f"[Qwen3-WORKFLOW]   [3/3] 执行动作: {action_type}...")

            # region debug-log
            try:
                wm = (observation.get("window_meta") or {}) if observation else {}
            except Exception:
                wm = {}
            dbglog(
                hypothesisId="H2",
                location="server/services/qwen3_computer_use_planner.py:Qwen3ComputerUseTask.execute",
                message="about to gateway.act",
                data={
                    "step": step,
                    "action": action.get("action"),
                    "x": action.get("x"),
                    "y": action.get("y"),
                    "obs_window_meta": {
                        "left": wm.get("left"),
                        "top": wm.get("top"),
                        "width": wm.get("width"),
                        "height": wm.get("height"),
                        "scale": wm.get("scale"),
                    },
                },
            )
            # endregion
            
            result = await self.gateway.act(
                agent_id=agent_id,
                actions=[action],
                observe_after=False,  # 下一轮开始时会 observe
            )

            if not result or not result.get("success"):
                error = result.get("error", "未知错误") if result else "执行失败"
                logger.error(f"[Qwen3-WORKFLOW] ✗ 任务失败: 动作执行失败 - {error}")
                return False, f"动作执行失败: {error}"

            logger.info(f"[Qwen3-WORKFLOW]   [3/3] ✓ 动作执行成功")

            # 等待 UI 响应稳定（根据动作类型使用不同的等待时间）
            action_type = action.get("action") or action.get("type", "")
            if action_type == "click":
                # 点击动作需要更长等待时间（界面切换、动画等）
                settle_delay = self.settings.computer_use.click_settle_delay
                logger.info(f"[Qwen3-WORKFLOW]   等待 UI 稳定 (click): {settle_delay}s...")
            else:
                settle_delay = self.settings.computer_use.action_settle_delay
                logger.info(f"[Qwen3-WORKFLOW]   等待 UI 稳定: {settle_delay}s...")
            await asyncio.sleep(settle_delay)

        logger.warning(f"[Qwen3-WORKFLOW] ✗ 任务失败: 步数超限 ({max_steps})")
        return False, f"步数超限 ({max_steps})"


# 便捷函数
async def execute_qwen3_computer_use_task(
    gateway,
    agent_id: str,
    goal: str,
) -> Tuple[bool, str]:
    """执行 Qwen3 Computer Use 任务的便捷函数"""
    planner = Qwen3ComputerUsePlanner()
    task = Qwen3ComputerUseTask(gateway, planner)
    return await task.execute(agent_id, goal)