"""
调度处理器

完整实现：强触发 -> 解析 -> 追问/通知 -> 状态流转
"""
import hashlib
import uuid
from typing import TYPE_CHECKING, Optional

from loguru import logger

from server.config import get_settings
from server.db import get_db
from server.db.models import DispatchInfo, Task, TaskStatus
from .dispatch_parser import DispatchParser
from .clarifier import Clarifier, ClarificationFlow
from .notifier import Notifier

if TYPE_CHECKING:
    from server.ws.gateway import AgentGateway


def generate_task_id() -> str:
    """生成任务ID"""
    import time
    timestamp = time.strftime("%Y%m%d")
    random_part = uuid.uuid4().hex[:4].upper()
    return f"T{timestamp}-{random_part}"


class MessageDeduplicator:
    """消息去重器"""
    
    def __init__(self):
        self.db = get_db()
    
    def compute_hash(self, chat_name: str, content: str, sender: str = None) -> str:
        """计算消息哈希"""
        data = f"{chat_name}:{sender or ''}:{content}"
        return hashlib.md5(data.encode()).hexdigest()[:16]
    
    def is_duplicate(self, chat_name: str, content: str, sender: str = None) -> bool:
        """检查消息是否重复"""
        msg_hash = self.compute_hash(chat_name, content, sender)
        return self.db.is_message_processed(msg_hash)
    
    def mark_processed(self, chat_name: str, content: str, sender: str = None) -> str:
        """标记消息为已处理"""
        msg_hash = self.compute_hash(chat_name, content, sender)
        self.db.mark_message_processed(msg_hash, chat_name)
        return msg_hash


class RuleEngine:
    """触发规则引擎"""
    
    def __init__(self):
        settings = get_settings()
        self.agent_mention = settings.trigger.agent_mention
        self.keyword = settings.trigger.keyword
        self.customer_group = settings.groups.customer
    
    def should_trigger(self, chat_name: str, message_content: str) -> bool:
        """
        判断是否应该触发处理
        
        强约束：
        1. 必须是客户群
        2. 必须包含 @代理号
        3. 必须包含关键词 "调度："
        """
        # 规则1：必须是客户群
        if chat_name != self.customer_group:
            logger.debug(f"非客户群消息，忽略: {chat_name}")
            return False
        
        # 规则2：必须包含 @代理号
        if self.agent_mention not in message_content:
            logger.debug(f"消息不包含 {self.agent_mention}，忽略")
            return False
        
        # 规则3：必须包含关键词 "调度："
        if self.keyword not in message_content:
            logger.debug(f"消息不包含关键词 {self.keyword}，忽略")
            return False
        
        logger.info(f"✓ 触发条件满足: {self.agent_mention} + {self.keyword}")
        return True
    
    def extract_dispatch_content(self, message_content: str) -> str:
        """从消息中提取调度内容"""
        if self.keyword in message_content:
            idx = message_content.index(self.keyword)
            content = message_content[idx + len(self.keyword):].strip()
            return content
        return message_content


class DispatchHandler:
    """
    调度请求处理器
    
    完整流程：
    1. 规则检查（仅客户群 + @代理号 + 调度：）
    2. 解析调度信息（qwen3-max）
    3. 检查置信度（低于阈值转人工）
    4. 检查缺失字段（缺失则追问，最多2问）
    5. 发送司机群通知（派单）
    6. 发送客户群确认（告知客户已派单）
    7. 发送内部群日志
    8. 更新任务状态
    """
    
    def __init__(self, gateway: Optional["AgentGateway"] = None):
        self.settings = get_settings()
        self.db = get_db()
        self.parser = DispatchParser()
        self.clarifier = Clarifier()
        self.clarification_flow = ClarificationFlow()
        self.notifier = Notifier(gateway)
        self.rule_engine = RuleEngine()
        self.deduplicator = MessageDeduplicator()
    
    def set_gateway(self, gateway: "AgentGateway"):
        """设置 WebSocket 网关"""
        self.notifier.set_gateway(gateway)
    
    async def process_message(
        self,
        chat_name: str,
        content: str,
        sender: str = None,
        msg_id: str = None
    ) -> bool:
        """
        处理收到的微信消息
        
        Args:
            chat_name: 聊天/群名称
            content: 消息内容
            sender: 发送者
            msg_id: 消息ID
            
        Returns:
            bool: 是否触发了处理
        """
        # 去重检查（使用数据库持久化，避免重复处理同一条消息）
        if self.deduplicator.is_duplicate(chat_name, content, sender):
            logger.info(f"[DISPATCH] 消息已处理过（数据库去重），忽略: {content[:50]}...")
            return False
        
        # 标记为已处理
        msg_hash = self.deduplicator.mark_processed(chat_name, content, sender)
        
        logger.info(f"[DISPATCH] ◀ 收到消息")
        logger.info(f"[DISPATCH]   群: {chat_name}")
        logger.info(f"[DISPATCH]   发送者: {sender or '未知'}")
        logger.info(f"[DISPATCH]   内容: {content[:80]}{'...' if len(content)>80 else ''}")
        
        # 应用触发规则（强约束）
        if not self.rule_engine.should_trigger(chat_name, content):
            logger.debug("[DISPATCH] 消息不满足触发条件，忽略")
            return False
        
        logger.info("[DISPATCH] ✓ 满足触发条件，开始处理调度请求")
        
        # 提取调度内容
        dispatch_content = self.rule_engine.extract_dispatch_content(content)
        logger.info(f"[DISPATCH] 提取调度内容: {dispatch_content[:80]}...")
        
        # 处理调度请求
        await self.handle(
            raw_message=content,
            dispatch_content=dispatch_content,
            sender=sender,
            chat_name=chat_name,
            msg_hash=msg_hash
        )
        
        return True
    
    async def handle(
        self,
        raw_message: str,
        dispatch_content: str,
        sender: str = None,
        chat_name: str = None,
        msg_hash: str = None
    ):
        """处理调度请求"""
        logger.info("=" * 60)
        logger.info("[DISPATCH] ★ 开始处理调度请求")
        logger.info(f"[DISPATCH]   发送者: {sender}")
        logger.info(f"[DISPATCH]   内容: {dispatch_content[:100]}...")
        logger.info("=" * 60)
        
        try:
            # 1. 解析调度信息（调用 qwen3-max）
            logger.info("[DISPATCH] [1/4] 调用 LLM 解析调度信息...")
            info = await self.parser.parse(dispatch_content)
            logger.info(f"[DISPATCH] [1/4] ✓ 解析完成")
            logger.info(f"[DISPATCH]       结果: {info.to_display_dict()}")
            logger.info(f"[DISPATCH]       置信度: {info.confidence:.2%}")
            
            # 2. 生成任务ID并创建任务
            task_id = generate_task_id()
            task = Task.from_dispatch_info(task_id, info, raw_message, sender, chat_name)
            task.status = TaskStatus.NEW
            self.db.create_task(task)
            
            logger.info(f"[DISPATCH] [2/4] ✓ 任务创建: {task_id}")
            
            # 3. 检查置信度
            logger.info(f"[DISPATCH] [3/4] 检查置信度 (阈值: {self.settings.parser.confidence_threshold:.2%})...")
            if info.confidence < self.settings.parser.confidence_threshold:
                logger.warning(f"[DISPATCH] [3/4] ✗ 置信度过低，转人工处理")
                await self._handle_low_confidence(task, info)
                return
            logger.info(f"[DISPATCH] [3/4] ✓ 置信度合格")
            
            # 4. 检查缺失字段并处理
            missing_fields = self.clarifier.check_missing_fields(info)
            
            if missing_fields:
                logger.info(f"[DISPATCH] [4/4] 缺失字段: {missing_fields}，需要追问")
                await self._handle_clarification(task, info, missing_fields)
            else:
                logger.info(f"[DISPATCH] [4/4] ✓ 信息完整，开始通知")
                await self._handle_complete(task, info)
                
        except Exception as e:
            logger.exception(f"[DISPATCH] ✗ 处理调度请求失败: {e}")
            await self._handle_error(raw_message, str(e))
    
    async def _handle_clarification(
        self,
        task: Task,
        info: DispatchInfo,
        missing_fields: list
    ):
        """处理需要追问的情况"""
        logger.info(f"任务 {task.task_id} 缺失字段: {missing_fields}")
        
        # 更新状态为待确认
        task.status = TaskStatus.PENDING_CONFIRM
        self.db.update_task_status(task.task_id, TaskStatus.PENDING_CONFIRM)
        
        # 生成追问消息
        reply, need_wait, _ = self.clarification_flow.process(task, info)
        
        # 发送到客户群
        await self.notifier.send_to_customer(reply)
        
        # 发送内部群日志
        await self.notifier.notify_internal(
            task=task,
            event_type="WAITING_INFO",
            details=f"等待补充: {', '.join(missing_fields)}"
        )
        
        logger.info(f"任务 {task.task_id} 已发送追问，等待回复")
    
    async def _handle_complete(self, task: Task, info: DispatchInfo):
        """处理信息齐全的情况"""
        logger.info(f"[DISPATCH] 任务 {task.task_id} 信息齐全，开始通知流程")
        
        # 1. 先发送司机群通知（派单）
        logger.info(f"[DISPATCH]   ├─ [1/3] 发送司机群通知...")
        await self.notifier.notify_driver(task)
        logger.info(f"[DISPATCH]   ├─ ✓ 司机群通知已发送")
        
        # 更新状态为已通知司机
        task.status = TaskStatus.NOTIFIED_DRIVER
        self.db.update_task_status(task.task_id, TaskStatus.NOTIFIED_DRIVER)
        
        # 2. 再发送客户群确认（告知客户已派单）
        reply = self.clarifier.format_complete_confirmation(task, info)
        logger.info(f"[DISPATCH]   ├─ [2/3] 发送客户群确认...")
        await self.notifier.send_to_customer(reply)
        logger.info(f"[DISPATCH]   ├─ ✓ 客户群确认已发送")
        
        # 3. 最后发送内部群日志
        logger.info(f"[DISPATCH]   ├─ [3/3] 发送内部群日志...")
        await self.notifier.notify_internal(
            task=task,
            event_type="NOTIFIED_DRIVER",
            details="任务已成功派发"
        )
        
        logger.info("=" * 60)
        logger.info(f"[DISPATCH] ★ 任务处理完成!")
        logger.info(f"[DISPATCH]   任务ID: {task.task_id}")
        logger.info(f"[DISPATCH]   状态: 已通知司机")
        logger.info("=" * 60)
    
    async def _handle_low_confidence(self, task: Task, info: DispatchInfo):
        """处理低置信度情况"""
        logger.warning(f"任务 {task.task_id} 置信度过低: {info.confidence:.2%}")
        
        # 更新状态为需人工
        task.status = TaskStatus.MANUAL
        self.db.update_task_status(task.task_id, TaskStatus.MANUAL)
        
        # 发送客户群简单确认
        reply = f"""✅ 收到您的调度请求

任务号：{task.task_id}

您的请求正在处理中，稍后会有专人跟进。"""
        
        await self.notifier.send_to_customer(reply)
        
        # 发送内部群低置信度告警
        await self.notifier.notify_low_confidence(task)
        
        logger.info(f"任务 {task.task_id} 已转人工处理")
    
    async def _handle_error(self, raw_message: str, error: str):
        """处理错误情况"""
        logger.error(f"处理失败: {error}")
        
        # 发送客户群错误提示
        reply = """⚠️ 处理调度请求时出错

请稍后重试或联系管理员。"""
        
        await self.notifier.send_to_customer(reply)
        
        # 创建临时任务记录错误
        temp_task = Task(
            task_id=generate_task_id(),
            raw_message=raw_message,
            status=TaskStatus.FAILED
        )
        
        await self.notifier.notify_internal(
            task=temp_task,
            event_type="PARSE_ERROR",
            details=f"错误: {error[:200]}"
        )
