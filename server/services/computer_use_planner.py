"""
Computer Use Planner

调用 qwen3-vl-plus 进行视觉规划，输出下一步动作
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
# Qwen3-VL 返回的坐标是归一化到 [0, 999] 的相对坐标
COORDINATE_NORMALIZE_MAX = 1000


# 动作 JSON Schema
# 使用 bbox（边界框）格式：[x1, y1, x2, y2]，坐标归一化到 [0, 1000]
# (x1, y1) 是左上角，(x2, y2) 是右下角
ACTION_SCHEMA = """
【输出格式】
直接输出纯 JSON（不要用 markdown 代码块）。

【坐标格式说明】
- 所有坐标使用 bbox 边界框格式：[x1, y1, x2, y2]
- (x1, y1) 是元素左上角坐标，(x2, y2) 是元素右下角坐标
- 坐标值范围为 0-1000（归一化坐标）
- 系统会自动计算边界框中心点作为操作位置

【输出示例】
{"thought": "点击搜索框", "action": {"type": "click", "bbox": [85, 52, 245, 78]}}

【action 类型】
- click: {"type": "click", "bbox": [x1, y1, x2, y2]}
  点击元素中心位置，需提供元素边界框

- type: {"type": "type", "text": "文本内容"}
  输入文本（在已聚焦的输入框中）

- key: {"type": "key", "key": "enter"}
  按键，支持: enter, escape, tab, backspace, ctrl+a, ctrl+c, ctrl+v 等

- scroll: {"type": "scroll", "bbox": [x1, y1, x2, y2], "delta": -3}
  在指定区域中心滚动，delta > 0 向上滚动，delta < 0 向下滚动

- wait: {"type": "wait", "seconds": 1}
  等待指定秒数

- done: {"type": "done"}
  任务已完成
"""

# 系统提示词
SYSTEM_PROMPT = """你是一个 Windows 微信桌面端自动化助手。

当前任务目标：{goal}

【截图说明】
这是 Windows 主屏幕截图，请仔细观察微信窗口的位置和内容。

【你必须做的事情】
1. 仔细观察截图，找到微信窗口
2. 确定要操作的 UI 元素（如搜索框、聊天项、输入框、发送按钮等）
3. 输出该元素的边界框坐标 bbox: [x1, y1, x2, y2]
   - (x1, y1) 是元素左上角
   - (x2, y2) 是元素右下角
   - 坐标值范围 0-1000

【操作提示】
- 点击操作：先用 click + bbox 定位元素，系统会自动计算中心点
- 输入文本：先 click 输入框，再用 type 输入文本
- 发送消息：用 key: "enter"
- 切换群聊：点击左侧聊天列表项
- 搜索群聊：先点击搜索框，再输入关键词
- 滚动查找：用 scroll + bbox 指定滚动区域
- 每次只输出一个动作
- 任务完成输出 type: "done"

{action_schema}

请仔细观察截图，找出目标元素的边界框，输出 JSON：
"""


class ComputerUsePlanner:
    """
    Computer Use 视觉规划器

    使用 qwen3-vl-plus 分析截图并输出下一步动作
    """

    def __init__(self):
        self.settings = get_settings()
        self.model = self.settings.llm.vl_model
        self.max_steps = self.settings.computer_use.max_steps_per_task
        self.action_whitelist = set(self.settings.computer_use.action_whitelist)

        # 设置 API Key
        if HAS_DASHSCOPE and self.settings.dashscope_api_key:
            dashscope.api_key = self.settings.dashscope_api_key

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
        根据截图和目标规划下一步动作

        Args:
            screenshot_base64: 截图的 base64 编码
            goal: 当前任务目标（例如："发送消息到客户调度群：xxx"）
            step_count: 当前步数
            history: 历史动作记录
            screen_width: 截图宽度（像素），用于坐标转换
            screen_height: 截图高度（像素），用于坐标转换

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
            # 构建消息
            system_prompt = SYSTEM_PROMPT.format(
                goal=goal,
                action_schema=ACTION_SCHEMA,
            )

            # 添加历史记录上下文
            history_context = ""
            if history:
                recent = history[-3:]  # 只取最近3步
                history_context = "\n已执行的动作：\n" + "\n".join(
                    [
                        f"- {h.get('thought', '')} -> {h.get('action', {}).get('type', '')}"
                        for h in recent
                    ]
                )

            messages = [
                {
                    "role": "user",
                    "content": [
                        {"image": f"data:image/png;base64,{screenshot_base64}"},
                        {"text": system_prompt + history_context},
                    ],
                }
            ]

            logger.info(f"[VL-MODEL] 调用 VL 模型: {self.model}")
            logger.debug(f"[VL-MODEL] 目标: {goal[:50]}...")

            # 调用 DashScope
            response = MultiModalConversation.call(
                model=self.model,
                messages=messages,
            )

            if response.status_code != 200:
                error_msg = f"VL 模型调用失败: {response.code} - {response.message}"
                logger.error(f"[VL-MODEL] ✗ {error_msg}")
                return None, error_msg

            # 解析响应
            content = response.output.choices[0].message.content
            if isinstance(content, list):
                content = content[0].get("text", "")

            logger.info(f"[VL-MODEL] ✓ 模型响应成功")
            logger.debug(f"[VL-MODEL] 响应内容: {content}...")

            # 解析 JSON
            action_data = self._parse_action_response(content)
            if action_data is None:
                return None, f"无法解析动作: {content[:100]}"

            thought = action_data.get("thought", "")
            action = action_data.get("action", {})
            wechat_window = action_data.get("wechat_window", {})

            # 记录微信窗口位置（调试用）
            if wechat_window:
                logger.info(
                    f"[VL-MODEL] 微信窗口位置: left={wechat_window.get('left')}, top={wechat_window.get('top')}"
                )

            # 验证动作类型
            action_type = action.get("type", "")
            if action_type == "done":
                logger.info("VL 模型判断任务完成")
                return {"type": "done"}, thought

            if action_type not in self.action_whitelist:
                return None, f"动作类型不在白名单中: {action_type}"

            # 构建标准动作格式
            normalized_action = self._normalize_action(action)
            if normalized_action is None:
                return None, f"动作格式无效: {action}"

            # region debug-log
            dbglog(
                hypothesisId="H2",
                location="server/services/computer_use_planner.py:plan_next_action",
                message="planner normalized_action",
                data={
                    "step_count": step_count,
                    "action": normalized_action.get("action"),
                    "x": normalized_action.get("x"),
                    "y": normalized_action.get("y"),
                    "wechat_window_left": (
                        wechat_window.get("left") if wechat_window else None
                    ),
                    "wechat_window_top": (
                        wechat_window.get("top") if wechat_window else None
                    ),
                },
            )
            # endregion

            logger.info(f"规划动作: {action_type} - {thought}")
            return normalized_action, thought

        except Exception as e:
            logger.exception(f"规划失败: {e}")
            return None, str(e)

    def _parse_action_response(self, content: str) -> Optional[dict]:
        """解析 VL 模型的响应"""
        content = content.strip()

        # 尝试直接解析 JSON
        try:
            if content.startswith("{"):
                return json.loads(content)
        except json.JSONDecodeError:
            pass

        # 尝试从代码块中提取
        code_block_pattern = r"```(?:json)?\s*([\s\S]*?)\s*```"
        match = re.search(code_block_pattern, content)
        if match:
            try:
                return json.loads(match.group(1))
            except json.JSONDecodeError:
                pass

        # 尝试提取 JSON 对象
        brace_pattern = r"\{[\s\S]*\}"
        match = re.search(brace_pattern, content)
        if match:
            try:
                return json.loads(match.group(0))
            except json.JSONDecodeError:
                pass

        return None

    def _convert_normalized_to_pixel(
        self, normalized_x: int, normalized_y: int
    ) -> Tuple[int, int]:
        """
        将 Qwen3-VL 返回的归一化坐标 [0, 1000] 转换为真实像素坐标

        Args:
            normalized_x: 归一化 X 坐标 (0-1000)
            normalized_y: 归一化 Y 坐标 (0-1000)

        Returns:
            Tuple[int, int]: 真实像素坐标 (pixel_x, pixel_y)
        """
        screen_width = getattr(self, "_current_screen_width", 1920)
        screen_height = getattr(self, "_current_screen_height", 1080)

        # 归一化坐标转换为像素坐标
        # pixel_x = (normalized_x / 1000) * screen_width
        # pixel_y = (normalized_y / 1000) * screen_height
        pixel_x = int(round(normalized_x * screen_width / COORDINATE_NORMALIZE_MAX))
        pixel_y = int(round(normalized_y * screen_height / COORDINATE_NORMALIZE_MAX))

        # 确保坐标在有效范围内
        pixel_x = max(0, min(pixel_x, screen_width - 1))
        pixel_y = max(0, min(pixel_y, screen_height - 1))

        logger.info(
            f"[COORD] 坐标转换: 归一化({normalized_x}, {normalized_y}) -> "
            f"像素({pixel_x}, {pixel_y}) [屏幕: {screen_width}x{screen_height}]"
        )

        return pixel_x, pixel_y

    def _convert_bbox_to_center_pixel(self, bbox: List[int]) -> Tuple[int, int]:
        """
        将 Qwen3-VL 返回的边界框 bbox [x1, y1, x2, y2] 转换为中心点的真实像素坐标

        Args:
            bbox: 边界框坐标 [x1, y1, x2, y2]，归一化到 [0, 1000]
                  (x1, y1) 是左上角，(x2, y2) 是右下角

        Returns:
            Tuple[int, int]: 中心点的真实像素坐标 (center_x, center_y)
        """
        if not bbox or len(bbox) < 4:
            raise ValueError(f"无效的 bbox 格式: {bbox}")

        x1, y1, x2, y2 = bbox[0], bbox[1], bbox[2], bbox[3]

        # 计算归一化坐标下的中心点
        center_x_norm = (x1 + x2) / 2
        center_y_norm = (y1 + y2) / 2

        screen_width = getattr(self, "_current_screen_width", 1920)
        screen_height = getattr(self, "_current_screen_height", 1080)

        # 转换为像素坐标（修复：移除多余的 /2）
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
            f"[COORD] bbox转换: 归一化bbox({x1}, {y1}, {x2}, {y2}) -> "
            f"像素bbox({pixel_x1}, {pixel_y1}, {pixel_x2}, {pixel_y2}) -> "
            f"中心点({center_x}, {center_y}) [屏幕: {screen_width}x{screen_height}]"
        )

        return center_x, center_y

    def _normalize_action(self, action: dict) -> Optional[dict]:
        """
        规范化动作格式，并将归一化坐标转换为像素坐标

        支持两种坐标格式（优先使用 bbox）：
        1. bbox 格式（推荐）：{"bbox": [x1, y1, x2, y2]} - 自动计算中心点
        2. 单点格式（兼容）：{"x": 150, "y": 80} 或 {"coordinate": [150, 80]}
        """
        action_type = action.get("type", "")

        if action_type == "click":
            pixel_x, pixel_y = None, None

            # 优先使用 bbox 格式（边界框 -> 中心点）
            if "bbox" in action:
                bbox = action.get("bbox")
                if isinstance(bbox, (list, tuple)) and len(bbox) >= 4:
                    try:
                        pixel_x, pixel_y = self._convert_bbox_to_center_pixel(
                            list(bbox)
                        )
                    except ValueError as e:
                        logger.warning(f"bbox 转换失败: {e}")

            if pixel_x is None or pixel_y is None:
                logger.error(f"click 动作缺少有效坐标: {action}")
                return None

            return {
                "action": "click",
                "x": pixel_x,
                "y": pixel_y,
                "button": action.get("button", "left"),
                "double": action.get("double", False),
            }

        elif action_type == "type":
            text = action.get("text", "")
            if not text:
                return None
            return {
                "action": "type",
                "text": text,
                "clear_first": action.get("clear_first", False),
            }

        elif action_type == "key":
            key = action.get("key", "")
            if not key:
                return None
            return {
                "action": "key",
                "key": key.lower(),
            }

        elif action_type == "scroll":
            delta = action.get("delta", 0)
            pixel_x, pixel_y = None, None

            # 优先使用 bbox 格式（边界框 -> 中心点）
            if "bbox" in action:
                bbox = action.get("bbox")
                if isinstance(bbox, (list, tuple)) and len(bbox) >= 4:
                    try:
                        pixel_x, pixel_y = self._convert_bbox_to_center_pixel(
                            list(bbox)
                        )
                    except ValueError as e:
                        logger.warning(f"scroll bbox 转换失败: {e}")

            # 兼容：支持单点坐标格式
            if pixel_x is None or pixel_y is None:
                x = action.get("x", 500)  # 默认屏幕中心
                y = action.get("y", 500)

                # 如果有 coordinate 数组，优先使用
                if "coordinate" in action:
                    coord = action.get("coordinate")
                    if isinstance(coord, (list, tuple)) and len(coord) >= 2:
                        x, y = coord[0], coord[1]

                pixel_x, pixel_y = self._convert_normalized_to_pixel(int(x), int(y))

            return {
                "action": "scroll",
                "x": pixel_x,
                "y": pixel_y,
                "delta": int(delta),
            }

        elif action_type == "wait":
            seconds = action.get("seconds", 1.0)
            return {
                "action": "wait",
                "seconds": float(seconds),
            }

        return None


class ComputerUseTask:
    """
    Computer Use 任务

    封装一个完整的 UI 任务（如：发送消息到某群）
    """

    def __init__(self, gateway, planner: ComputerUsePlanner):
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
        logger.info(f"[WORKFLOW] ★ 开始 Computer Use 任务")
        logger.info(f"[WORKFLOW]   目标: {goal}")
        logger.info(f"[WORKFLOW]   最大步数: {max_steps}")
        logger.info("=" * 60)

        for step in range(max_steps):
            logger.info(f"[WORKFLOW] ━━━ 步骤 {step + 1}/{max_steps} ━━━")

            # 1. 观测（截图）
            logger.info(f"[WORKFLOW]   [1/3] 观测 (截图)...")
            observation = await self.gateway.observe(agent_id)
            if not observation:
                logger.error(f"[WORKFLOW] ✗ 任务失败: 观测失败")
                return False, "观测失败"

            screenshot = observation.get("screenshot_base64")
            if not screenshot:
                logger.error(f"[WORKFLOW] ✗ 任务失败: 截图为空")
                return False, "截图为空"

            # 获取截图尺寸，用于坐标转换
            window_meta = observation.get("window_meta") or {}
            screen_width = window_meta.get("width", 1920)
            screen_height = window_meta.get("height", 1080)

            logger.info(
                f"[WORKFLOW]   [1/3] ✓ 观测完成 (截图尺寸: {screen_width}x{screen_height})"
            )

            # 用截图内容做一个短 hash，用于判断"界面是否变化"
            try:
                screen_hash = hashlib.md5(screenshot.encode("utf-8")).hexdigest()[:10]
            except Exception:
                screen_hash = None

            # 2. 规划（调用 VL 模型）
            logger.info(f"[WORKFLOW]   [2/3] 规划 (调用VL模型)...")
            action, thought = await self.planner.plan_next_action(
                screenshot_base64=screenshot,
                goal=goal,
                step_count=step,
                history=history,
                screen_width=screen_width,
                screen_height=screen_height,
            )

            if action is None:
                logger.error(f"[WORKFLOW] ✗ 任务失败: 规划失败 - {thought}")
                return False, f"规划失败: {thought}"

            # 记录历史
            history.append(
                {"thought": thought, "action": action, "screen_hash": screen_hash}
            )

            action_type = action.get("type") or action.get("action", "unknown")
            logger.info(f"[WORKFLOW]   [2/3] ✓ 规划完成: {action_type}")
            logger.info(f"[WORKFLOW]         思考: {thought}")

            # 3. 检查是否完成
            if action.get("type") == "done" or action.get("action") == "done":
                logger.info("=" * 60)
                logger.info(f"[WORKFLOW] ★ 任务完成!")
                logger.info(f"[WORKFLOW]   目标: {goal[:50]}")
                logger.info(f"[WORKFLOW]   步数: {step + 1}/{max_steps}")
                logger.info("=" * 60)
                return True, "任务完成"

            # 4. 执行动作
            logger.info(f"[WORKFLOW]   [3/3] 执行动作: {action_type}...")

            # 兜底：如果连续多次“click + 画面几乎不变”，强制走搜索快捷键+输入，避免死循环
            try:

                def _is_click(a: dict) -> bool:
                    return (a or {}).get("action") == "click" or (a or {}).get(
                        "type"
                    ) == "click"

                same_screen_click_streak = 0
                if len(history) >= 2:
                    # 从末尾往前数：只要是 click 且 screen_hash 不变就累计
                    last_hash = history[-1].get("screen_hash")
                    for h in reversed(history[:-1]):
                        if not _is_click(h.get("action")):
                            break
                        if last_hash and h.get("screen_hash") == last_hash:
                            same_screen_click_streak += 1
                        else:
                            break

                if _is_click(action) and same_screen_click_streak >= 2:
                    # 尝试从 goal 中提取群名：输入群名「xxx」
                    group_name = None
                    m = re.search(r"输入群名[「“\"](?P<name>[^」”\"]+)[」”\"]", goal)
                    if m:
                        group_name = (m.group("name") or "").strip()

                    if group_name:
                        fallback_actions = [
                            {"action": "key", "key": "ctrl+f"},
                            {"action": "wait", "seconds": 0.2},
                            {"action": "type", "text": group_name, "clear_first": True},
                            {"action": "wait", "seconds": 0.2},
                            {"action": "key", "key": "enter"},
                        ]
                        logger.warning(
                            f"[WORKFLOW] 检测到重复点击且画面无变化（streak={same_screen_click_streak}），"
                            f"启用兜底：ctrl+f + 输入「{group_name}」+ enter"
                        )
                        result = await self.gateway.act(
                            agent_id=agent_id,
                            actions=fallback_actions,
                            observe_after=False,
                        )
                        if result and result.get("success"):
                            # 记录兜底动作到历史，避免模型继续点击
                            history.append(
                                {
                                    "thought": f"fallback: ctrl+f -> type({group_name}) -> enter",
                                    "action": {"action": "key", "key": "ctrl+f"},
                                    "screen_hash": screen_hash,
                                }
                            )
                            logger.info("[WORKFLOW]   [3/3] ✓ 兜底动作执行成功")
                            # 兜底动作后等待 UI 稳定
                            settle_delay = (
                                self.settings.computer_use.action_settle_delay
                            )
                            logger.info(
                                f"[WORKFLOW]   等待 UI 稳定 (fallback): {settle_delay}s..."
                            )
                            await asyncio.sleep(settle_delay)
                            continue
            except Exception as _e:
                # 兜底逻辑不能影响主流程
                logger.debug(f"[WORKFLOW] fallback check skipped: {_e}")

            # region debug-log
            try:
                wm = (observation.get("window_meta") or {}) if observation else {}
            except Exception:
                wm = {}
            dbglog(
                hypothesisId="H2",
                location="server/services/computer_use_planner.py:ComputerUseTask.execute",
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
                logger.error(f"[WORKFLOW] ✗ 任务失败: 动作执行失败 - {error}")
                return False, f"动作执行失败: {error}"

            logger.info(f"[WORKFLOW]   [3/3] ✓ 动作执行成功")

            # 等待 UI 响应稳定（根据动作类型使用不同的等待时间）
            action_type = action.get("action") or action.get("type", "")
            if action_type == "click":
                # 点击动作需要更长等待时间（界面切换、动画等）
                settle_delay = self.settings.computer_use.click_settle_delay
                logger.info(f"[WORKFLOW]   等待 UI 稳定 (click): {settle_delay}s...")
            else:
                settle_delay = self.settings.computer_use.action_settle_delay
                logger.info(f"[WORKFLOW]   等待 UI 稳定: {settle_delay}s...")
            await asyncio.sleep(settle_delay)

        logger.warning(f"[WORKFLOW] ✗ 任务失败: 步数超限 ({max_steps})")
        return False, f"步数超限 ({max_steps})"


# 便捷函数
async def execute_computer_use_task(
    gateway,
    agent_id: str,
    goal: str,
) -> Tuple[bool, str]:
    """
    执行 Computer Use 任务的便捷函数
    
    根据配置自动选择 planner：
    - use_qwen3_planner=True: 使用 Qwen3ComputerUsePlanner
    - use_qwen3_planner=False: 使用 ComputerUsePlanner
    """
    from . import create_computer_use_planner, create_computer_use_task
    
    planner = create_computer_use_planner()
    task = create_computer_use_task(gateway, planner)
    return await task.execute(agent_id, goal)
