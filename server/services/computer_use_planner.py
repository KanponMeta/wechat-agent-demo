"""
Computer Use Planner

调用 qwen3-vl-plus 进行视觉规划，输出下一步动作
"""
import json
import re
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


# 动作 JSON Schema
ACTION_SCHEMA = """
动作 JSON 格式：
{
  "thought": "分析当前截图，说明下一步要做什么",
  "action": {
    "type": "click" | "type" | "key" | "scroll" | "wait" | "done",
    // click: {"x": 整数, "y": 整数, "button": "left"}
    // type: {"text": "要输入的文本"}
    // key: {"key": "enter" | "tab" | "ctrl+a" | "ctrl+v" 等}
    // scroll: {"delta": 正数向下/负数向上}
    // wait: {"seconds": 秒数}
    // done: {} 表示任务完成
  }
}
"""

# 系统提示词
SYSTEM_PROMPT = """你是一个 Windows 微信桌面端自动化助手，负责通过视觉观察和鼠标键盘操作来完成任务。

当前任务目标：{goal}

你会看到微信窗口的截图。请分析截图，判断：
1. 当前界面是什么状态
2. 下一步应该做什么操作

注意事项：
- 坐标 (x, y) 是相对于微信窗口左上角的像素坐标
- 点击输入框后，使用 type 输入文本
- 发送消息时，输入完毕后按 Enter 键
- 切换群聊时，点击左侧聊天列表中的群名
- 如果需要搜索群聊，点击搜索框后输入群名
- 每次只输出一个动作
- 任务完成后，输出 "done" 类型

{action_schema}

请分析截图并输出下一步动作的 JSON：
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
        history: List[dict] = None
    ) -> Tuple[Optional[dict], str]:
        """
        根据截图和目标规划下一步动作
        
        Args:
            screenshot_base64: 截图的 base64 编码
            goal: 当前任务目标（例如："发送消息到客户调度群：xxx"）
            step_count: 当前步数
            history: 历史动作记录
            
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
        
        try:
            # 构建消息
            system_prompt = SYSTEM_PROMPT.format(
                goal=goal,
                action_schema=ACTION_SCHEMA
            )
            
            # 添加历史记录上下文
            history_context = ""
            if history:
                recent = history[-3:]  # 只取最近3步
                history_context = "\n已执行的动作：\n" + "\n".join([
                    f"- {h.get('thought', '')} -> {h.get('action', {}).get('type', '')}"
                    for h in recent
                ])
            
            messages = [
                {
                    "role": "user",
                    "content": [
                        {"image": f"data:image/png;base64,{screenshot_base64}"},
                        {"text": system_prompt + history_context}
                    ]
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
            logger.debug(f"[VL-MODEL] 响应内容: {content[:200]}...")
            
            # 解析 JSON
            action_data = self._parse_action_response(content)
            if action_data is None:
                return None, f"无法解析动作: {content[:100]}"
            
            thought = action_data.get("thought", "")
            action = action_data.get("action", {})
            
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
            
            logger.info(f"规划动作: {action_type} - {thought[:50]}")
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
    
    def _normalize_action(self, action: dict) -> Optional[dict]:
        """规范化动作格式"""
        action_type = action.get("type", "")
        
        if action_type == "click":
            x = action.get("x")
            y = action.get("y")
            if x is None or y is None:
                return None
            return {
                "action": "click",
                "x": int(x),
                "y": int(y),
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
            return {
                "action": "scroll",
                "x": action.get("x", 0),
                "y": action.get("y", 0),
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
        self,
        agent_id: str,
        goal: str,
        max_steps: int = None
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
            
            logger.info(f"[WORKFLOW]   [1/3] ✓ 观测完成")
            
            # 2. 规划（调用 VL 模型）
            logger.info(f"[WORKFLOW]   [2/3] 规划 (调用VL模型)...")
            action, thought = await self.planner.plan_next_action(
                screenshot_base64=screenshot,
                goal=goal,
                step_count=step,
                history=history
            )
            
            if action is None:
                logger.error(f"[WORKFLOW] ✗ 任务失败: 规划失败 - {thought}")
                return False, f"规划失败: {thought}"
            
            # 记录历史
            history.append({"thought": thought, "action": action})
            
            action_type = action.get("type") or action.get("action", "unknown")
            logger.info(f"[WORKFLOW]   [2/3] ✓ 规划完成: {action_type}")
            logger.info(f"[WORKFLOW]         思考: {thought[:80]}{'...' if len(thought)>80 else ''}")
            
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
            result = await self.gateway.act(
                agent_id=agent_id,
                actions=[action],
                observe_after=False  # 下一轮开始时会 observe
            )
            
            if not result or not result.get("success"):
                error = result.get("error", "未知错误") if result else "执行失败"
                logger.error(f"[WORKFLOW] ✗ 任务失败: 动作执行失败 - {error}")
                return False, f"动作执行失败: {error}"
            
            logger.info(f"[WORKFLOW]   [3/3] ✓ 动作执行成功")
            
            # 短暂等待 UI 响应
            import asyncio
            await asyncio.sleep(0.5)
        
        logger.warning(f"[WORKFLOW] ✗ 任务失败: 步数超限 ({max_steps})")
        return False, f"步数超限 ({max_steps})"


# 便捷函数
async def execute_computer_use_task(
    gateway,
    agent_id: str,
    goal: str,
) -> Tuple[bool, str]:
    """执行 Computer Use 任务的便捷函数"""
    planner = ComputerUsePlanner()
    task = ComputerUseTask(gateway, planner)
    return await task.execute(agent_id, goal)

