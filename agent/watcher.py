"""
Agent 消息监听器

负责采集微信消息并上报给服务器
"""
import asyncio
import hashlib
import uuid
from datetime import datetime
from typing import List, Optional, Set

from loguru import logger

from agent.config import get_agent_config
from shared.protocol import WeChatMessageData


class MockWeChatMessage:
    """模拟微信消息（用于测试）"""
    def __init__(self, sender: str, content: str, is_self: bool = False):
        self.sender = sender
        self.content = content
        self.is_self = is_self


class MockWeChatAutomation:
    """模拟的微信自动化（用于测试）"""
    
    def __init__(self):
        self._current_chat = "客户调度群"
        self._message_counter = 0
    
    def is_wechat_running(self) -> bool:
        return True
    
    def switch_to_chat(self, chat_name: str) -> bool:
        logger.info(f"[模拟] 切换到聊天: {chat_name}")
        self._current_chat = chat_name
        return True
    
    def get_current_chat_name(self) -> str:
        return self._current_chat
    
    def get_latest_messages(self, count: int = 10) -> list:
        # 模拟返回空消息（实际运行时会有真实消息）
        return []
    
    def send_message(self, message: str, chat_name: str = None) -> bool:
        target = chat_name or self._current_chat
        logger.info(f"[模拟] 发送消息到 [{target}]: {message[:50]}...")
        return True


class AgentWatcher:
    """
    Agent 端消息监听器
    
    职责：
    - 轮询微信客户端获取最新消息
    - 去重（避免重复上报）
    - 上报所有新消息给服务器
    """
    
    def __init__(self, wechat_automation, ws_client):
        """
        Args:
            wechat_automation: WeChatAutomation 实例
            ws_client: AgentWSClient 实例
        """
        self.config = get_agent_config()
        self.wechat = wechat_automation
        self.ws_client = ws_client
        
        self._running = False
        self._processed_hashes: Set[str] = set()
        self._max_cache_size = 1000
    
    def _compute_hash(self, chat_name: str, content: str, sender: str = None) -> str:
        """计算消息哈希"""
        data = f"{chat_name}:{sender or ''}:{content}"
        return hashlib.md5(data.encode()).hexdigest()[:16]
    
    def _generate_msg_id(self) -> str:
        """生成消息ID"""
        return f"msg-{uuid.uuid4().hex[:12]}"
    
    async def run(self):
        """启动监听循环"""
        logger.info("=" * 40)
        logger.info("Agent 消息监听器启动")
        logger.info(f"轮询间隔: {self.config.poll_interval}秒")
        logger.info(f"监听群: {self.config.customer_group}")
        logger.info("=" * 40)
        
        # 检查微信是否运行
        if not self.wechat.is_wechat_running():
            logger.error("微信未运行，请先启动微信客户端")
            return
        
        self._running = True
        
        # 切换到客户群
        if not self.wechat.switch_to_chat(self.config.customer_group):
            logger.warning(f"无法切换到客户群: {self.config.customer_group}")
        
        logger.info("开始监听消息...")
        
        while self._running:
            try:
                await self._poll_and_report()
            except Exception as e:
                logger.exception(f"轮询消息出错: {e}")
            
            await asyncio.sleep(self.config.poll_interval)
    
    def stop(self):
        """停止监听"""
        self._running = False
        logger.info("监听器停止")
    
    async def _poll_and_report(self):
        """轮询并上报消息"""
        current_chat = self.wechat.get_current_chat_name()
        messages = self.wechat.get_latest_messages(count=10)
        
        if not messages:
            return
        
        new_messages = []
        for msg in messages:
            if msg.is_self:
                continue
            
            msg_hash = self._compute_hash(
                current_chat or "",
                msg.content,
                msg.sender
            )
            
            if msg_hash in self._processed_hashes:
                continue
            
            self._processed_hashes.add(msg_hash)
            
            if len(self._processed_hashes) > self._max_cache_size:
                to_remove = list(self._processed_hashes)[:self._max_cache_size // 2]
                for h in to_remove:
                    self._processed_hashes.discard(h)
            
            new_messages.append(WeChatMessageData(
                msg_id=self._generate_msg_id(),
                chat_name=current_chat or "未知",
                sender=msg.sender,
                content=msg.content,
                is_self=msg.is_self,
                timestamp=datetime.now(),
            ))
        
        if new_messages and self.ws_client.is_connected:
            logger.info(f"上报 {len(new_messages)} 条新消息")
            await self.ws_client.report_messages(new_messages, current_chat)
    
    def fetch_latest(self, chat_name: Optional[str], count: int) -> List[dict]:
        """拉取最新消息（供服务器请求）"""
        if chat_name:
            self.wechat.switch_to_chat(chat_name)
        
        current_chat = self.wechat.get_current_chat_name()
        messages = self.wechat.get_latest_messages(count=count)
        
        result = []
        for msg in messages:
            result.append({
                "msg_id": self._generate_msg_id(),
                "chat_name": current_chat or "未知",
                "sender": msg.sender,
                "content": msg.content,
                "is_self": msg.is_self,
                "timestamp": datetime.now().isoformat(),
            })
        
        return result

