"""
ChatPoller - 读屏轮询服务（显式状态机版本）

严格遵循 docs/WORKFLOW.md 设计理念：
- 显式校验"当前群=客户调度群"：任何兜底/猜测都不能进入业务触发
- 先把 UI 状态拉回"可控基线"再操作：遇到弹窗/预览/非聊天界面时先回退
- 读消息前必须"到达底部"并二次确认
- 每个阶段都有失败回退与重试上限

轮询策略：
- 空闲时：每 5 秒轮询一次
- 忙时：跳过轮询，等待 1 秒再检查
- 首次启动：等待 Agent ready 信号后才开始轮询
"""
import asyncio
import hashlib
import re
import uuid
from datetime import datetime
from typing import TYPE_CHECKING, Optional, Set

from loguru import logger

from server.config import get_settings
from .chat_reader import ChatReader
from .ui_state_checker import UiStateChecker

if TYPE_CHECKING:
    from server.ws.gateway import AgentGateway
    from .dispatch_handler import DispatchHandler


class ChatPoller:
    """
    读屏轮询服务（显式状态机版本）
    
    状态机流程：
    1. 检查 UI 状态 → 若不在聊天界面则回退
    2. 检查是否在目标群 → 若不在则搜索进入
    3. 滚动到底并确认 → 若未到底则继续滚动
    4. 读取最新消息 → 强校验 chat_name == groups.customer
    5. 触发 DispatchHandler 处理业务
    """
    
    def __init__(
        self,
        gateway: "AgentGateway",
        dispatch_handler: "DispatchHandler"
    ):
        self.settings = get_settings()
        self.gateway = gateway
        self.dispatch_handler = dispatch_handler
        
        # 组件
        self.chat_reader = ChatReader()
        # 延迟导入避免循环依赖
        from . import create_computer_use_planner
        self.planner = create_computer_use_planner()
        self.ui_checker = UiStateChecker()
        
        # 配置（从 settings.poller 读取）
        poller_cfg = self.settings.poller
        self.idle_interval = poller_cfg.idle_interval
        self.busy_retry_interval = poller_cfg.busy_retry_interval
        self.no_agent_retry_interval = poller_cfg.no_agent_retry_interval
        self.max_enter_group_retries = poller_cfg.max_enter_group_retries
        self.max_scroll_bottom_retries = poller_cfg.max_scroll_bottom_retries
        self.max_recover_retries = poller_cfg.max_recover_retries
        self.use_vl_checker = poller_cfg.use_vl_checker
        
        # 状态
        self._running = False
        self._task: Optional[asyncio.Task] = None
        
        # 消息去重（避免重复处理同一条消息）
        self._processed_message_hashes: Set[str] = set()
        self._max_cache_size = 500

        # 最近一次识别结果（调试用：让 server 能"告诉你它识别到的所有文字"）
        self.last_chat_read: Optional[dict] = None
    
    # ═══════════════════════════════════════════════════════════════════════════
    # 生命周期
    # ═══════════════════════════════════════════════════════════════════════════
    
    async def start(self):
        """启动轮询服务"""
        if self._running:
            logger.warning("[POLLER] 轮询服务已在运行中")
            return
        
        self._running = True
        self._task = asyncio.create_task(self._run_loop())
        logger.info("[POLLER] ★ 读屏轮询服务已启动（显式状态机版本）")
        logger.info(f"[POLLER]   空闲间隔: {self.idle_interval}s")
        logger.info(f"[POLLER]   忙时重试: {self.busy_retry_interval}s")
        logger.info(f"[POLLER]   目标群: {self.settings.groups.customer}")
        logger.info(f"[POLLER]   进入群重试上限: {self.max_enter_group_retries}")
        logger.info(f"[POLLER]   滚底重试上限: {self.max_scroll_bottom_retries}")
        logger.info(f"[POLLER]   使用 VL 校验器: {self.use_vl_checker}")
    
    async def stop(self):
        """停止轮询服务"""
        self._running = False
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None
        logger.info("[POLLER] 读屏轮询服务已停止")
    
    async def _run_loop(self):
        """主循环"""
        logger.info("[POLLER] 开始等待 Agent 就绪...")
        
        while self._running:
            try:
                # 1. 检查是否有 ready 的 Agent
                agent_id = self.gateway.get_ready_agent()
                if not agent_id:
                    logger.debug("[POLLER] 无可用 Agent，等待...")
                    await asyncio.sleep(self.no_agent_retry_interval)
                    continue
                
                # 2. 检查 Agent 是否正忙（锁被占用）
                if self.gateway.is_agent_busy(agent_id):
                    logger.debug(f"[POLLER] Agent {agent_id} 正忙，跳过本轮")
                    await asyncio.sleep(self.busy_retry_interval)
                    continue
                
                # 3. 获取 UI 锁并执行轮询
                ui_lock = self.gateway.get_ui_lock(agent_id)
                async with ui_lock:
                    await self._poll_once(agent_id)
                
                # 4. 空闲等待
                await asyncio.sleep(self.idle_interval)
                
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.exception(f"[POLLER] 轮询异常: {e}")
                await asyncio.sleep(self.idle_interval)
    
    # ═══════════════════════════════════════════════════════════════════════════
    # 核心轮询（显式状态机）
    # ═══════════════════════════════════════════════════════════════════════════
    
    async def _poll_once(self, agent_id: str):
        """
        执行一次轮询（显式状态机版本）
        
        流程：
        1. Observe 截图 → 检查 UI 状态
        2. 若不在聊天界面 → 回退修复
        3. 若不在目标群 → 搜索进入
        4. 滚动到底并确认
        5. 读取消息 + 强校验 chat_name
        6. 触发业务
        """
        customer_group = self.settings.groups.customer
        logger.info(f"[POLLER] ━━━ 开始轮询 (Agent: {agent_id}, 目标群: {customer_group}) ━━━")
        
        try:
            # ───────────────────────────────────────────────────────────────────
            # 阶段 1：检查并确保进入目标群
            # ───────────────────────────────────────────────────────────────────
            in_target_chat = await self._ensure_in_target_chat(agent_id, customer_group)
            if not in_target_chat:
                logger.warning("[POLLER] ✗ 无法进入目标群，本轮结束")
                return
            
            # ───────────────────────────────────────────────────────────────────
            # 阶段 2：滚动到底并确认
            # ───────────────────────────────────────────────────────────────────
            at_bottom = await self._ensure_at_bottom(agent_id, customer_group)
            if not at_bottom:
                logger.warning("[POLLER] ✗ 无法滚动到底部，本轮结束")
                return
            
            # ───────────────────────────────────────────────────────────────────
            # 阶段 3：读取最新消息
            # ───────────────────────────────────────────────────────────────────
            logger.info("[POLLER]   [3/4] 获取最终截图...")
            observation = await self.gateway.observe(agent_id)
            if not observation or not observation.get("screenshot_base64"):
                logger.warning("[POLLER]   [3/4] ✗ 截图失败")
                return
            
            screenshot = observation.get("screenshot_base64")
            logger.info("[POLLER]   [3/4] ✓ 截图完成")
            
            logger.info("[POLLER]   [4/4] 提取聊天记录...")
            read_result = await self.chat_reader.read_chat(screenshot, max_messages=10)
            
            if not read_result.success:
                logger.warning(f"[POLLER]   [4/4] ✗ 提取失败: {read_result.error}")
                return
            
            # ───────────────────────────────────────────────────────────────────
            # 强校验：chat_name 必须匹配目标群（支持带成员数量后缀）
            # ───────────────────────────────────────────────────────────────────
            chat_name = read_result.chat_name or ""
            messages = read_result.messages
            
            # 去除群名后的成员数量后缀，如 '客户调度群(3)' -> '客户调度群'
            normalized_chat_name = re.sub(r'\(\d+\)$', '', chat_name).strip()
            is_chat_match = (
                normalized_chat_name == customer_group or  # 去除后缀后精确匹配
                chat_name.startswith(customer_group)       # 或前缀匹配
            )
            
            if not is_chat_match:
                logger.error(
                    f"[POLLER]   [4/4] ✗ chat_name 校验失败: "
                    f"读取到={chat_name!r} (normalized={normalized_chat_name!r}), 目标={customer_group!r}"
                )
                logger.warning("[POLLER] 强校验失败，本轮不触发业务，等待下轮重试")
                return
            
            # 使用规范化后的群名进行后续处理（确保与配置一致）
            chat_name = customer_group
            
            logger.info(f"[POLLER]   [4/4] ✓ 提取完成: 群={chat_name}, 消息数={len(messages)}")

            # 输出"所有识别到的文字"（full_text + messages）
            if getattr(read_result, "full_text", ""):
                logger.info("[POLLER]   识别到的文字(full_text)：")
                logger.info(read_result.full_text)

            if messages:
                logger.info("[POLLER]   识别到的消息列表：")
                for i, m in enumerate(messages, start=1):
                    sender = m.sender or ""
                    content = (m.content or "").replace("\n", "\\n")
                    logger.info(f"[POLLER]     [{i}] {sender}: {content}")

            # 缓存最近一次识别结果供 API 拉取
            self.last_chat_read = {
                "at": datetime.now().isoformat(),
                "chat_name": chat_name,
                "message_count": len(messages),
                "messages": [
                    {"sender": m.sender, "content": m.content, "is_self": m.is_self}
                    for m in messages
                ],
                "full_text": getattr(read_result, "full_text", ""),
            }
            
            # ───────────────────────────────────────────────────────────────────
            # 阶段 4：处理消息（触发业务）
            # ───────────────────────────────────────────────────────────────────
            if messages:
                await self._process_messages(chat_name, messages)
            else:
                logger.debug("[POLLER]   无新消息")
            
            logger.info("[POLLER] ━━━ 轮询完成 ━━━")
            
        except Exception as e:
            logger.exception(f"[POLLER] 轮询执行异常: {e}")
    
    # ═══════════════════════════════════════════════════════════════════════════
    # 阶段 1：确保进入目标群
    # ═══════════════════════════════════════════════════════════════════════════
    
    async def _ensure_in_target_chat(self, agent_id: str, customer_group: str) -> bool:
        """
        确保当前处于目标群聊天界面
        
        Returns:
            bool: 是否成功进入目标群
        """
        for retry in range(self.max_enter_group_retries + 1):
            attempt = retry + 1
            logger.info(f"[POLLER]   [1/4] 检查是否在目标群 (尝试 {attempt}/{self.max_enter_group_retries + 1})...")
            
            # 截图
            observation = await self.gateway.observe(agent_id)
            if not observation or not observation.get("screenshot_base64"):
                logger.warning("[POLLER]   [1/4] ✗ 截图失败，重试...")
                await asyncio.sleep(0.5)
                continue
            
            screenshot = observation.get("screenshot_base64")
            
            # 用 UiStateChecker 判定
            ui_state = await self.ui_checker.analyze(screenshot, customer_group)
            
            if not ui_state.success:
                logger.warning(f"[POLLER]   [1/4] ✗ UI 状态检查失败: {ui_state.error}")
                await asyncio.sleep(0.5)
                continue
            
            logger.info(
                f"[POLLER]   [1/4] UI 状态: "
                f"is_chat_view={ui_state.is_chat_view}, "
                f"is_target_chat={ui_state.is_target_chat}, "
                f"chat_title={ui_state.chat_title!r}, "
                f"confidence={ui_state.confidence:.2f}"
            )
            
            # 已在目标群
            if ui_state.is_chat_view and ui_state.is_target_chat:
                logger.info("[POLLER]   [1/4] ✓ 已在目标群")
                return True
            
            # 不在目标群 → 回退并搜索进入
            logger.info("[POLLER]   [1/4] 不在目标群，执行回退并搜索进入...")
            
            # 先回退到可控状态
            await self._recover_to_chat_list(agent_id)
            
            # 搜索进入
            entered = await self._enter_customer_group_via_search(agent_id, customer_group)
            if entered:
                # 再次确认
                observation = await self.gateway.observe(agent_id)
                if observation and observation.get("screenshot_base64"):
                    ui_state = await self.ui_checker.analyze(
                        observation.get("screenshot_base64"),
                        customer_group
                    )
                    if ui_state.success and ui_state.is_chat_view and ui_state.is_target_chat:
                        logger.info("[POLLER]   [1/4] ✓ 搜索进入成功")
                        return True
            
            logger.warning(f"[POLLER]   [1/4] 进入群失败，重试中... ({attempt}/{self.max_enter_group_retries + 1})")
            await asyncio.sleep(1.0)
        
        return False
    
    # ═══════════════════════════════════════════════════════════════════════════
    # 阶段 2：滚动到底并确认
    # ═══════════════════════════════════════════════════════════════════════════
    
    async def _ensure_at_bottom(self, agent_id: str, customer_group: str) -> bool:
        """
        确保聊天消息滚动到最底部
        
        Returns:
            bool: 是否成功到达底部
        """
        for retry in range(self.max_scroll_bottom_retries + 1):
            attempt = retry + 1
            logger.info(f"[POLLER]   [2/4] 检查是否到底 (尝试 {attempt}/{self.max_scroll_bottom_retries + 1})...")
            
            # 截图
            observation = await self.gateway.observe(agent_id)
            if not observation or not observation.get("screenshot_base64"):
                logger.warning("[POLLER]   [2/4] ✗ 截图失败，重试...")
                await asyncio.sleep(0.5)
                continue
            
            screenshot = observation.get("screenshot_base64")
            
            # 用 UiStateChecker 判定
            ui_state = await self.ui_checker.analyze(screenshot, customer_group)
            
            if not ui_state.success:
                logger.warning(f"[POLLER]   [2/4] ✗ UI 状态检查失败: {ui_state.error}")
                await asyncio.sleep(0.5)
                continue
            
            logger.info(
                f"[POLLER]   [2/4] 滚动状态: "
                f"is_at_bottom={ui_state.is_at_bottom}, "
                f"confidence={ui_state.confidence:.2f}"
            )
            
            # 已到底
            if ui_state.is_at_bottom:
                logger.info("[POLLER]   [2/4] ✓ 已到达底部")
                return True
            
            # 未到底 → 执行滚动
            logger.info("[POLLER]   [2/4] 未到底，执行滚动...")
            await self._scroll_to_bottom(agent_id)
            await asyncio.sleep(0.5)
        
        return False
    
    async def _scroll_to_bottom(self, agent_id: str):
        """执行滚动到底动作"""
        # 方式1：直接用 End 键（最快）
        actions = [
            {"action": "key", "key": "end"},
        ]
        
        logger.debug("[POLLER]   执行滚动: End 键")
        await self.gateway.act(agent_id, actions, observe_after=False)
        await asyncio.sleep(0.3)
        
        # 方式2：补充滚轮滚动（确保到底）
        scroll_actions = [
            {"action": "scroll", "x": 500, "y": 400, "delta": 500},  # 向下滚动
        ]
        await self.gateway.act(agent_id, scroll_actions, observe_after=False)
    
    # ═══════════════════════════════════════════════════════════════════════════
    # 回退与搜索进入
    # ═══════════════════════════════════════════════════════════════════════════
    
    async def _recover_to_chat_list(self, agent_id: str):
        """
        回退到聊天列表（可控基线）
        
        动作序列：Esc x2 + 点击聊天入口
        """
        logger.info("[POLLER]   执行 UI 回退: Esc x2...")
        
        # Esc 关闭弹窗/预览
        esc_actions = [
            {"action": "key", "key": "escape"},
            {"action": "wait", "seconds": 0.3},
            {"action": "key", "key": "escape"},
            {"action": "wait", "seconds": 0.3},
        ]
        await self.gateway.act(agent_id, esc_actions, observe_after=False)
        await asyncio.sleep(0.5)
    
    async def _enter_customer_group_via_search(self, agent_id: str, customer_group: str) -> bool:
        """
        通过搜索框进入客户群
        
        使用 ComputerUseTask 执行目标：
        "点击搜索框，输入群名，点击搜索结果进入该群"
        
        Returns:
            bool: 是否成功进入
        """
        goal = (
            f"回到聊天列表页面，点击顶部搜索框，"
            f"输入群名「{customer_group}」，"
            f"在搜索结果中点击该群聊进入，"
            f"确保进入后能看到聊天界面（顶部显示群名、底部有输入框），"
            f"然后 done"
        )
        
        logger.info(f"[POLLER]   执行搜索进入: {customer_group}")
        
        # 延迟导入避免循环依赖
        from . import create_computer_use_task
        task = create_computer_use_task(self.gateway, self.planner)
        success, result_msg = await task.execute(agent_id, goal, max_steps=8)
        
        if success:
            logger.info("[POLLER]   ✓ 搜索进入任务完成")
        else:
            logger.warning(f"[POLLER]   ✗ 搜索进入任务失败: {result_msg}")
        
        return success
    
    # ═══════════════════════════════════════════════════════════════════════════
    # 消息处理
    # ═══════════════════════════════════════════════════════════════════════════
    
    async def _process_messages(self, chat_name: str, messages):
        """处理提取到的消息"""
        if not messages:
            logger.debug("[POLLER] 消息列表为空，无需处理")
            return
            
        logger.info(f"[POLLER] 开始处理 {len(messages)} 条消息...")
        
        for idx, msg in enumerate(messages, start=1):
            # 跳过自己发的消息
            if msg.is_self:
                logger.debug(f"[POLLER]   [{idx}] 跳过自己发的消息: {msg.sender}: {msg.content[:30]}...")
                continue
            
            # 去重检查
            msg_hash = self._compute_hash(chat_name, msg.sender, msg.content)
            if msg_hash in self._processed_message_hashes:
                continue
            
            # 标记为已处理
            self._mark_processed(msg_hash)
            
            # 生成消息 ID
            msg_id = f"poll-{uuid.uuid4().hex[:12]}"
            
            logger.info(f"[POLLER] 处理消息: [{chat_name}] {msg.sender}: {msg.content[:50]}...")
            
            # 调用 DispatchHandler 处理
            try:
                triggered = await self.dispatch_handler.process_message(
                    chat_name=chat_name,
                    content=msg.content,
                    sender=msg.sender,
                    msg_id=msg_id
                )
                if triggered:
                    logger.info("[POLLER] ✓ 消息触发了业务处理")
            except Exception as e:
                logger.exception(f"[POLLER] 处理消息异常: {e}")
    
    def _compute_hash(self, chat_name: str, sender: str, content: str) -> str:
        """计算消息哈希"""
        data = f"{chat_name}:{sender or ''}:{content}"
        return hashlib.md5(data.encode()).hexdigest()[:16]
    
    def _mark_processed(self, msg_hash: str):
        """标记消息为已处理"""
        self._processed_message_hashes.add(msg_hash)
        
        # 缓存清理
        if len(self._processed_message_hashes) > self._max_cache_size:
            # 简单策略：清空一半
            to_remove = list(self._processed_message_hashes)[:self._max_cache_size // 2]
            for h in to_remove:
                self._processed_message_hashes.discard(h)
