"""
ChatPoller - 读屏轮询服务

严格遵循设计理念：
- Server 有大脑：读屏解析最新聊天记录、触发规则、规划动作序列
- Agent 无智能：仅提供截图和执行动作
- 即时反馈闭环：observe → plan → act → observe

轮询策略：
- 空闲时：每 5 秒轮询一次
- 忙时：跳过轮询，等待 1 秒再检查
- 首次启动：等待 Agent ready 信号后才开始轮询
"""
import asyncio
import uuid
from datetime import datetime
from typing import TYPE_CHECKING, Optional, Set

from loguru import logger

from server.config import get_settings
from .chat_reader import ChatReader
from .computer_use_planner import ComputerUsePlanner, ComputerUseTask

if TYPE_CHECKING:
    from server.ws.gateway import AgentGateway
    from .dispatch_handler import DispatchHandler


class ChatPoller:
    """
    读屏轮询服务
    
    通过 observe/act 闭环打开客户群并读取最新消息，
    然后触发 DispatchHandler 处理业务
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
        self.planner = ComputerUsePlanner()
        
        # 配置
        self.idle_interval = 5.0  # 空闲时轮询间隔（秒）
        self.busy_retry_interval = 1.0  # 忙时重试间隔（秒）
        self.no_agent_retry_interval = 2.0  # 无可用 Agent 时重试间隔（秒）
        
        # 状态
        self._running = False
        self._task: Optional[asyncio.Task] = None
        
        # 消息去重（避免重复处理同一条消息）
        self._processed_message_hashes: Set[str] = set()
        self._max_cache_size = 500

        # 最近一次识别结果（调试用：让 server 能“告诉你它识别到的所有文字”）
        self.last_chat_read: Optional[dict] = None
    
    async def start(self):
        """启动轮询服务"""
        if self._running:
            logger.warning("[POLLER] 轮询服务已在运行中")
            return
        
        self._running = True
        self._task = asyncio.create_task(self._run_loop())
        logger.info("[POLLER] ★ 读屏轮询服务已启动")
        logger.info(f"[POLLER]   空闲间隔: {self.idle_interval}s")
        logger.info(f"[POLLER]   忙时重试: {self.busy_retry_interval}s")
        logger.info(f"[POLLER]   目标群: {self.settings.groups.customer}")
    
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
    
    async def _poll_once(self, agent_id: str):
        """执行一次轮询"""
        logger.info(f"[POLLER] ━━━ 开始轮询 (Agent: {agent_id}) ━━━")
        
        try:
            # 步骤1：通过 ComputerUseTask 打开客户群并滚到底部
            customer_group = self.settings.groups.customer
            goal = f"打开群聊「{customer_group}」并滚动到最底部，确保能看到最新消息，然后 done"
            
            logger.info(f"[POLLER]   [1/3] 执行 UI 任务: 打开群聊并滚到底部...")
            
            task = ComputerUseTask(self.gateway, self.planner)
            success, result_msg = await task.execute(agent_id, goal, max_steps=10)
            
            if not success:
                logger.warning(f"[POLLER]   [1/3] ✗ UI 任务失败: {result_msg}")
                return
            
            logger.info(f"[POLLER]   [1/3] ✓ UI 任务完成")
            
            # 步骤2：获取最终截图
            logger.info(f"[POLLER]   [2/3] 获取最终截图...")
            observation = await self.gateway.observe(agent_id)
            
            if not observation or not observation.get("screenshot_base64"):
                logger.warning("[POLLER]   [2/3] ✗ 截图失败")
                return
            
            screenshot = observation.get("screenshot_base64")
            logger.info(f"[POLLER]   [2/3] ✓ 截图完成")
            
            # 步骤3：从截图中提取聊天记录
            logger.info(f"[POLLER]   [3/3] 提取聊天记录...")
            read_result = await self.chat_reader.read_chat(screenshot, max_messages=10)
            
            if not read_result.success:
                logger.warning(f"[POLLER]   [3/3] ✗ 提取失败: {read_result.error}")
                return
            
            chat_name = read_result.chat_name or customer_group
            messages = read_result.messages
            
            logger.info(f"[POLLER]   [3/3] ✓ 提取完成: 群={chat_name}, 消息数={len(messages)}")

            # 输出“所有识别到的文字”（full_text + messages）
            # 注意：full_text 可能较长，打印到 server.log（DEBUG/INFO）便于排查
            if getattr(read_result, "full_text", ""):
                logger.info("[POLLER]   [3/3] 识别到的文字(full_text)：")
                logger.info(read_result.full_text)

            if messages:
                logger.info("[POLLER]   [3/3] 识别到的消息列表：")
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
            
            # 步骤4：处理消息（触发业务）
            if messages:
                await self._process_messages(chat_name, messages)
            else:
                logger.debug("[POLLER]   无新消息")
            
            logger.info(f"[POLLER] ━━━ 轮询完成 ━━━")
            
        except Exception as e:
            logger.exception(f"[POLLER] 轮询执行异常: {e}")
    
    async def _process_messages(self, chat_name: str, messages):
        """处理提取到的消息"""
        for msg in messages:
            # 跳过自己发的消息
            if msg.is_self:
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
                    logger.info(f"[POLLER] ✓ 消息触发了业务处理")
            except Exception as e:
                logger.exception(f"[POLLER] 处理消息异常: {e}")
    
    def _compute_hash(self, chat_name: str, sender: str, content: str) -> str:
        """计算消息哈希"""
        import hashlib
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

