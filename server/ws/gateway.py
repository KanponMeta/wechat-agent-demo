"""
WebSocket 网关 - Agent 连接管理

支持 Computer Use 闭环：observe -> plan -> act -> observe
"""
import asyncio
import base64
import json
import os
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Callable, Dict, List, Optional, Any

from fastapi import WebSocket, WebSocketDisconnect
from loguru import logger

import sys
from pathlib import Path

# 添加项目根目录到 path
project_root = Path(__file__).parent.parent.parent
if str(project_root) not in sys.path:
    sys.path.insert(0, str(project_root))

from shared.protocol import (
    AgentCapabilities,
    AgentMessageType,
    HelloAckMessage,
    HelloMessage,
    MessageReceivedMessage,
    CommandResultMessage,
    HeartbeatMessage,
    ObservationMessage,
    SendMessageCommand,
    SwitchChatCommand,
    ObserveCommand,
    ActCommand,
    PingMessage,
    ServerMessageType,
)
from server.config import get_settings
from server.utils.debug_log import dbglog


@dataclass
class AgentConnection:
    """Agent 连接信息"""
    agent_id: str
    websocket: WebSocket
    connected_at: datetime = field(default_factory=datetime.now)
    last_heartbeat: datetime = field(default_factory=datetime.now)
    capabilities: AgentCapabilities = field(default_factory=AgentCapabilities)
    version: str = ""
    current_chat: Optional[str] = None
    
    # 待处理的指令回执
    pending_commands: Dict[str, asyncio.Future] = field(default_factory=dict)
    
    # 就绪状态：Agent 主动发送 ready observation 后标记为 True
    ready: bool = False
    # 最后一次观测结果（用于缓存 Agent 的最新截图）
    last_observation: Optional[dict] = None


class AgentGateway:
    """
    Agent WebSocket 网关
    
    管理所有 Agent 连接，支持 Computer Use 闭环
    
    UI 操作串行化：
    - 每个 Agent 有独立的 UI 锁
    - ChatPoller 和 Notifier 都必须通过锁来执行 UI 操作
    - 防止并发操作导致抢焦点/点击错位置
    """
    
    def __init__(self):
        self.settings = get_settings()
        self._connections: Dict[str, AgentConnection] = {}
        self._message_handler: Optional[Callable] = None
        self._lock = asyncio.Lock()
        
        # UI 操作锁：每个 agent_id 一把锁，用于串行化 UI 操作
        self._ui_locks: Dict[str, asyncio.Lock] = {}
    
    def set_message_handler(self, handler: Callable):
        """
        设置消息处理回调
        
        Args:
            handler: async def handler(agent_id, chat_name, sender, content, msg_id)
        """
        self._message_handler = handler
    
    def get_available_agent(self) -> Optional[str]:
        """
        获取一个可用的 Agent ID
        
        优先级：
        1. ready=True && wechat_running=True
        2. ready=True
        3. wechat_running=True
        4. 任意已连接的 Agent
        """
        # 优先：ready 且微信运行中
        for agent_id, conn in self._connections.items():
            if conn.ready and conn.capabilities.wechat_running:
                return agent_id
        
        # 次优：ready
        for agent_id, conn in self._connections.items():
            if conn.ready:
                return agent_id
        
        # 次次优：微信运行中
        for agent_id, conn in self._connections.items():
            if conn.capabilities.wechat_running:
                return agent_id
        
        # 兜底：任意已连接
        if self._connections:
            return next(iter(self._connections.keys()))
        
        return None
    
    def get_ready_agent(self) -> Optional[str]:
        """
        获取一个已就绪的 Agent ID
        
        只返回 ready=True 的 Agent，用于 ChatPoller 等需要确保 Agent 已就绪的场景
        """
        for agent_id, conn in self._connections.items():
            if conn.ready and conn.capabilities.wechat_running:
                return agent_id
        return None
    
    def is_agent_ready(self, agent_id: str) -> bool:
        """检查指定 Agent 是否已就绪"""
        conn = self._connections.get(agent_id)
        return conn is not None and conn.ready and conn.capabilities.wechat_running
    
    # ========== UI 锁管理（串行化 UI 操作） ==========
    
    def get_ui_lock(self, agent_id: str) -> asyncio.Lock:
        """
        获取指定 Agent 的 UI 锁
        
        用于串行化所有 UI 操作（ChatPoller 读屏、Notifier 发送消息等）
        """
        if agent_id not in self._ui_locks:
            self._ui_locks[agent_id] = asyncio.Lock()
        return self._ui_locks[agent_id]
    
    def is_agent_busy(self, agent_id: str) -> bool:
        """
        检查指定 Agent 是否正在执行 UI 操作（锁被占用）
        
        Returns:
            True: Agent 正忙（锁被占用），不应该发起新的 UI 操作
            False: Agent 空闲，可以发起 UI 操作
        """
        if agent_id not in self._ui_locks:
            return False
        return self._ui_locks[agent_id].locked()
    
    async def acquire_ui_lock(self, agent_id: str, timeout: float = 0) -> bool:
        """
        尝试获取 Agent 的 UI 锁
        
        Args:
            agent_id: Agent ID
            timeout: 等待超时（秒），0 表示不等待立即返回
            
        Returns:
            True: 成功获取锁
            False: 获取失败（锁被占用且超时）
        """
        lock = self.get_ui_lock(agent_id)
        
        if timeout <= 0:
            # 不等待，立即尝试
            return lock.locked() == False and await asyncio.wait_for(
                self._try_acquire_lock(lock), timeout=0.01
            )
        else:
            try:
                await asyncio.wait_for(lock.acquire(), timeout=timeout)
                return True
            except asyncio.TimeoutError:
                return False
    
    async def _try_acquire_lock(self, lock: asyncio.Lock) -> bool:
        """尝试立即获取锁（非阻塞）"""
        if lock.locked():
            return False
        try:
            # 尝试获取锁，但不阻塞
            await asyncio.wait_for(lock.acquire(), timeout=0.001)
            return True
        except asyncio.TimeoutError:
            return False
    
    def get_all_agents(self) -> List[str]:
        """获取所有连接的 Agent ID"""
        return list(self._connections.keys())
    
    def get_agent_info(self, agent_id: str) -> Optional[Dict[str, Any]]:
        """获取 Agent 信息"""
        conn = self._connections.get(agent_id)
        if conn:
            last_obs_meta = None
            if conn.last_observation:
                wm = (conn.last_observation.get("window_meta") or {})
                b64 = conn.last_observation.get("screenshot_base64") or ""
                last_obs_meta = {
                    "command_id": conn.last_observation.get("command_id"),
                    "received_at": conn.last_observation.get("received_at"),
                    "width": wm.get("width"),
                    "height": wm.get("height"),
                    "screenshot_kb": (len(b64) // 1024) if b64 else 0,
                    "has_screenshot": bool(b64),
                    "current_chat": conn.last_observation.get("current_chat"),
                }
            return {
                "agent_id": conn.agent_id,
                "version": conn.version,
                "connected_at": conn.connected_at.isoformat(),
                "last_heartbeat": conn.last_heartbeat.isoformat(),
                "capabilities": conn.capabilities.model_dump(),
                "current_chat": conn.current_chat,
                "ready": conn.ready,
                "last_observation": last_obs_meta,
            }
        return None
    
    async def handle_connection(self, websocket: WebSocket, token: str):
        """处理新的 WebSocket 连接"""
        allowed_tokens = self.settings.get_agent_tokens()
        if token not in allowed_tokens:
            logger.warning(f"无效的 Agent Token: {token[:10]}...")
            await websocket.close(code=4001, reason="Invalid token")
            return
        
        await websocket.accept()
        logger.info("新的 WebSocket 连接已接受，等待握手...")
        
        agent_id = None
        
        try:
            # 等待握手消息
            hello_data = await asyncio.wait_for(
                websocket.receive_json(),
                timeout=30.0
            )
            
            if hello_data.get("type") != AgentMessageType.HELLO:
                logger.warning(f"期望 hello 消息，收到: {hello_data.get('type')}")
                await websocket.close(code=4002, reason="Expected hello message")
                return
            
            try:
                hello = HelloMessage(**hello_data)
            except Exception as e:
                logger.warning(f"握手消息解析失败: {e}")
                await websocket.close(code=4003, reason="Invalid hello message")
                return
            
            agent_id = hello.agent_id
            
            async with self._lock:
                if agent_id in self._connections:
                    old_conn = self._connections[agent_id]
                    logger.warning(f"Agent {agent_id} 重复连接，关闭旧连接")
                    try:
                        await old_conn.websocket.close(code=4004, reason="Replaced by new connection")
                    except:
                        pass
                
                conn = AgentConnection(
                    agent_id=agent_id,
                    websocket=websocket,
                    capabilities=hello.capabilities,
                    version=hello.version,
                )
                self._connections[agent_id] = conn
            
            logger.info(f"Agent {agent_id} 已连接 (版本: {hello.version})")
            
            # 发送握手确认
            ack = HelloAckMessage(
                success=True,
                message=f"欢迎 Agent {agent_id}"
            )
            await self._send(conn, ack.model_dump())
            
            # 进入消息接收循环
            await self._receive_loop(conn)
            
        except asyncio.TimeoutError:
            logger.warning("等待握手消息超时")
            await websocket.close(code=4005, reason="Handshake timeout")
        except WebSocketDisconnect:
            logger.info(f"Agent {agent_id or '未知'} 断开连接")
        except Exception as e:
            logger.exception(f"处理连接异常: {e}")
        finally:
            if agent_id:
                async with self._lock:
                    if agent_id in self._connections:
                        del self._connections[agent_id]
                logger.info(f"Agent {agent_id} 已断开")
    
    async def _receive_loop(self, conn: AgentConnection):
        """接收消息循环"""
        while True:
            try:
                data = await conn.websocket.receive_json()
                await self._handle_message(conn, data)
            except WebSocketDisconnect:
                raise
            except json.JSONDecodeError as e:
                logger.warning(f"Agent {conn.agent_id} 发送了无效的 JSON: {e}")
            except Exception as e:
                logger.exception(f"处理 Agent {conn.agent_id} 消息异常: {e}")
    
    async def _handle_message(self, conn: AgentConnection, data: dict):
        """处理 Agent 消息"""
        msg_type = data.get("type")
        
        if msg_type == AgentMessageType.HEARTBEAT:
            conn.last_heartbeat = datetime.now()
            wechat_running = data.get("wechat_running", False)
            conn.capabilities.wechat_running = wechat_running
            conn.current_chat = data.get("current_chat")
            logger.debug(f"[GATEWAY] Agent {conn.agent_id} 心跳 (微信: {'运行中' if wechat_running else '未运行'})")
        
        elif msg_type == AgentMessageType.MESSAGE_RECEIVED:
            await self._handle_message_received(conn, data)
        
        elif msg_type == AgentMessageType.COMMAND_RESULT:
            await self._handle_command_result(conn, data)
        
        elif msg_type == AgentMessageType.OBSERVATION:
            await self._handle_observation(conn, data)
        
        else:
            logger.warning(f"Agent {conn.agent_id} 发送了未知消息类型: {msg_type}")
    
    async def _handle_message_received(self, conn: AgentConnection, data: dict):
        """处理 Agent 上报的微信消息"""
        try:
            msg = MessageReceivedMessage(**data)
        except Exception as e:
            logger.warning(f"[GATEWAY] 解析 message_received 失败: {e}")
            return
        
        conn.current_chat = msg.current_chat
        
        if not msg.messages:
            return
        
        logger.info(f"[GATEWAY] ◀ Agent {conn.agent_id} 上报 {len(msg.messages)} 条消息")
        for m in msg.messages[:3]:  # 只显示前3条
            logger.info(f"[GATEWAY]   - [{m.chat_name}] {m.sender}: {m.content[:50]}...")
        
        if self._message_handler:
            for m in msg.messages:
                try:
                    await self._message_handler(
                        agent_id=conn.agent_id,
                        chat_name=m.chat_name,
                        sender=m.sender,
                        content=m.content,
                        msg_id=m.msg_id
                    )
                except Exception as e:
                    logger.exception(f"处理消息回调异常: {e}")
    
    async def _handle_command_result(self, conn: AgentConnection, data: dict):
        """处理指令执行结果"""
        command_id = data.get("command_id", "")
        success = data.get("success", False)
        error = data.get("error")

        # region debug-log
        first_error = None
        try:
            _data_obj = data.get("data") if isinstance(data, dict) else None
            if isinstance(_data_obj, dict):
                _errs = _data_obj.get("errors")
                if isinstance(_errs, list) and len(_errs) > 0:
                    first_error = _errs[0]
        except Exception:
            first_error = None
        dbglog(
            hypothesisId="H4",
            location="server/ws/gateway.py:_handle_command_result",
            message="command_result received",
            data={
                "agent_id": conn.agent_id,
                "command_id": command_id,
                "success": success,
                "has_error": bool(error),
                "error_preview": (str(error)[:160] if error else None),
                # 仅记录少量调试字段，避免日志过大/泄露
                "data_keys": sorted(list((data.get("data") or {}).keys())) if isinstance(data.get("data"), dict) else None,
                "first_error": first_error,
            },
        )
        # endregion
        
        if success:
            logger.info(f"[GATEWAY] ◀ Agent {conn.agent_id} 指令完成: {command_id[:16]} ✓")
        else:
            logger.warning(f"[GATEWAY] ◀ Agent {conn.agent_id} 指令失败: {command_id[:16]} ✗")
        
        if error:
            logger.warning(f"[GATEWAY]   错误详情: {error}")

        # 如果带有执行后观测（observe_after），补充记录截图大小，方便排查“到底有没有截图”
        obs = data.get("observation") or {}
        if obs:
            wm = obs.get("window_meta") or {}
            b64 = obs.get("screenshot_base64") or ""
            logger.info(
                f"[GATEWAY]   观测(随结果): {wm.get('width', '?')}x{wm.get('height', '?')}, "
                f"screenshot_kb={(len(b64)//1024) if b64 else 0}, has_screenshot={bool(b64)}"
            )
        
        if command_id in conn.pending_commands:
            future = conn.pending_commands.pop(command_id)
            if not future.done():
                future.set_result({
                    "success": success,
                    "error": error,
                    "data": data.get("data"),
                    "observation": data.get("observation")
                })
    
    async def _handle_observation(self, conn: AgentConnection, data: dict):
        """处理观测结果"""
        command_id = data.get("command_id", "")
        window_meta = data.get("window_meta", {})
        screenshot_base64 = data.get("screenshot_base64") or ""

        # region debug-log
        dbglog(
            hypothesisId="H1",
            location="server/ws/gateway.py:_handle_observation",
            message="observation received (meta)",
            data={
                "agent_id": conn.agent_id,
                "command_id": command_id,
                "window_meta": {
                    "left": (window_meta or {}).get("left"),
                    "top": (window_meta or {}).get("top"),
                    "width": (window_meta or {}).get("width"),
                    "height": (window_meta or {}).get("height"),
                    "scale": (window_meta or {}).get("scale"),
                },
                "screenshot_kb": (len(screenshot_base64) // 1024) if screenshot_base64 else 0,
            },
        )
        # endregion
        
        logger.info(f"[GATEWAY] ◀ Agent {conn.agent_id} 观测结果: {command_id[:16]}")
        if window_meta:
            logger.debug(f"[GATEWAY]   窗口: {window_meta.get('width', '?')}x{window_meta.get('height', '?')}, scale={window_meta.get('scale', '?')}")
        logger.info(
            f"[GATEWAY]   截图: screenshot_kb={(len(screenshot_base64)//1024) if screenshot_base64 else 0}, "
            f"has_screenshot={bool(screenshot_base64)}"
        )
        
        # 可选：校验屏幕分辨率（由 Server 配置 expected_screen_width/height 控制）
        screen_check_error = None
        try:
            ew = self.settings.computer_use.expected_screen_width
            eh = self.settings.computer_use.expected_screen_height
            if ew > 0 and eh > 0 and window_meta:
                w = int(window_meta.get("width") or 0)
                h = int(window_meta.get("height") or 0)
                if w != ew or h != eh:
                    screen_check_error = f"屏幕分辨率不匹配: got={w}x{h}, expected={ew}x{eh}"
                    logger.warning(f"[GATEWAY]   ⚠ {screen_check_error}")
        except Exception as _e:
            logger.debug(f"[GATEWAY]   屏幕分辨率校验跳过: {_e}")
        
        # 构建观测结果
        success = bool(screenshot_base64) and screen_check_error is None
        error_msg = None
        if not screenshot_base64:
            error_msg = "screenshot_base64 为空"
        elif screen_check_error:
            error_msg = screen_check_error
        observation_result = {
            "success": success,
            "error": error_msg,
            "command_id": command_id,
            "received_at": datetime.now().isoformat(),
            "screenshot_base64": screenshot_base64,
            "window_meta": data.get("window_meta"),
            "current_chat": data.get("current_chat"),
        }

        # 无论是否有 pending future，都更新 last_observation，便于排查/调试
        conn.last_observation = observation_result

        # 默认：保存观测截图到磁盘（调试用）
        # 路径固定为 <project_root>/logs/screenshots/
        if screenshot_base64:
            try:
                def _safe(s: str) -> str:
                    return (s or "").replace("/", "_").replace("\\", "_").replace("..", "_")

                out_dir = project_root / "logs" / "screenshots"
                out_dir.mkdir(parents=True, exist_ok=True)

                cid = _safe(command_id) or "no_command_id"
                aid = _safe(conn.agent_id) or "no_agent_id"
                ts = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:-3]
                out_path = out_dir / f"{ts}_{aid}_{cid}.png"

                png_bytes = base64.b64decode(screenshot_base64)
                out_path.write_bytes(png_bytes)
                logger.info(f"[GATEWAY]   已保存截图: {out_path}")
            except Exception as e:
                logger.warning(f"[GATEWAY]   保存截图失败（忽略）: {e}")
        
        if command_id in conn.pending_commands:
            # 有等待的 future，设置结果
            future = conn.pending_commands.pop(command_id)
            if not future.done():
                future.set_result(observation_result)
        else:
            # 没有等待的 future（例如 Agent 主动发送的 ready observation）
            # 记录到 last_observation 并标记 ready
            # 检查是否是 ready observation
            if command_id == "ready":
                conn.ready = True
                logger.info(f"[GATEWAY] ★ Agent {conn.agent_id} 已就绪，可以开始接收任务")
            else:
                logger.debug(f"[GATEWAY]   未预期的观测（无 pending future）: {command_id}")
    
    async def _send(self, conn: AgentConnection, data: dict):
        """发送消息给 Agent"""
        try:
            def json_serializer(obj):
                if isinstance(obj, datetime):
                    return obj.isoformat()
                raise TypeError(f"Object of type {type(obj)} is not JSON serializable")
            
            message = json.dumps(data, default=json_serializer, ensure_ascii=False)
            await conn.websocket.send_text(message)
        except Exception as e:
            logger.exception(f"发送消息给 Agent {conn.agent_id} 失败: {e}")
            raise
    
    # ========== Computer Use 接口 ==========
    
    async def observe(
        self,
        agent_id: str,
        timeout: float = 30.0
    ) -> Optional[dict]:
        """
        请求 Agent 进行观测（截图）
        
        Returns:
            dict: {screenshot_base64, window_meta, current_chat} 或 None
        """
        conn = self._connections.get(agent_id)
        if not conn:
            logger.error(f"[WORKFLOW] Agent {agent_id} 未连接，无法观测")
            return None
        
        command_id = f"obs-{uuid.uuid4().hex[:12]}"
        cmd = ObserveCommand(command_id=command_id)
        
        logger.info(f"[WORKFLOW] ▶ 发送观测指令到 Agent: {command_id}")
        
        try:
            future = asyncio.get_event_loop().create_future()
            conn.pending_commands[command_id] = future
            
            await self._send(conn, cmd.model_dump())
            
            result = await asyncio.wait_for(future, timeout=timeout)
            
            if result and result.get("success"):
                meta = result.get("window_meta", {})
                logger.info(f"[WORKFLOW] ◀ 收到观测结果: {meta.get('width', '?')}x{meta.get('height', '?')}")
            else:
                logger.warning(f"[WORKFLOW] ◀ 观测失败: {result.get('error') if result else '无响应'}")
            
            return result
            
        except asyncio.TimeoutError:
            logger.warning(f"[WORKFLOW] ✗ 观测指令超时 ({timeout}s): {command_id}")
            conn.pending_commands.pop(command_id, None)
            return None
        except Exception as e:
            logger.exception(f"[WORKFLOW] ✗ 观测异常: {e}")
            return None
    
    async def act(
        self,
        agent_id: str,
        actions: List[dict],
        observe_after: bool = True,
        timeout: float = 30.0
    ) -> Optional[dict]:
        """
        请求 Agent 执行动作
        
        Args:
            actions: 动作列表
            observe_after: 执行后是否立即观测
            
        Returns:
            dict: {success, error, observation?} 或 None
        """
        conn = self._connections.get(agent_id)
        if not conn:
            logger.error(f"[WORKFLOW] Agent {agent_id} 未连接，无法执行动作")
            return None
        
        command_id = f"act-{uuid.uuid4().hex[:12]}"
        cmd = ActCommand(
            command_id=command_id,
            actions=actions,
            observe_after=observe_after
        )
        
        # 格式化动作摘要
        action_types = [a.get("action", a.get("type", "?")) for a in actions[:3]]
        action_summary = ", ".join(action_types)
        if len(actions) > 3:
            action_summary += f"... (+{len(actions)-3})"
        
        logger.info(f"[WORKFLOW] ▶ 发送动作指令到 Agent: {command_id}")
        logger.info(f"[WORKFLOW]   动作: [{action_summary}] (共{len(actions)}个)")

        # region debug-log
        dbglog(
            hypothesisId="H3",
            location="server/ws/gateway.py:act",
            message="act send",
            data={
                "agent_id": agent_id,
                "command_id": command_id,
                "timeout_s": timeout,
                "actions": [
                    {
                        "action": a.get("action", a.get("type")),
                        "x": a.get("x"),
                        "y": a.get("y"),
                        "button": a.get("button"),
                        "double": a.get("double"),
                        "text_len": len(a.get("text", "") or ""),
                        "key": a.get("key"),
                    }
                    for a in actions
                ],
            },
        )
        # endregion
        
        try:
            future = asyncio.get_event_loop().create_future()
            conn.pending_commands[command_id] = future
            
            await self._send(conn, cmd.model_dump())
            
            result = await asyncio.wait_for(future, timeout=timeout)
            
            if result and result.get("success"):
                logger.info(f"[WORKFLOW] ◀ 动作执行成功")
            else:
                error = result.get("error", "未知错误") if result else "无响应"
                logger.warning(f"[WORKFLOW] ◀ 动作执行失败: {error}")
            
            return result
            
        except asyncio.TimeoutError:
            logger.warning(f"[WORKFLOW] ✗ 动作指令超时 ({timeout}s): {command_id}")
            conn.pending_commands.pop(command_id, None)
            # region debug-log
            dbglog(
                hypothesisId="H4",
                location="server/ws/gateway.py:act",
                message="act timeout waiting command_result",
                data={"agent_id": agent_id, "command_id": command_id, "timeout_s": timeout},
            )
            # endregion
            return None
        except Exception as e:
            logger.exception(f"[WORKFLOW] ✗ 执行动作异常: {e}")
            return None
    
    async def send_message_command(
        self,
        agent_id: str,
        command_id: str,
        chat_name: str,
        message: str,
        wait_result: bool = False,
        timeout: float = 30.0
    ) -> bool:
        """向 Agent 发送消息指令（传统方式）"""
        conn = self._connections.get(agent_id)
        if not conn:
            logger.error(f"Agent {agent_id} 未连接")
            return False
        
        cmd = SendMessageCommand(
            command_id=command_id,
            chat_name=chat_name,
            message=message,
            auto_switch=True
        )
        
        try:
            if wait_result:
                future = asyncio.get_event_loop().create_future()
                conn.pending_commands[command_id] = future
                
                await self._send(conn, cmd.model_dump())
                
                try:
                    result = await asyncio.wait_for(future, timeout=timeout)
                    return result.get("success", False)
                except asyncio.TimeoutError:
                    logger.warning(f"等待指令 {command_id} 结果超时")
                    conn.pending_commands.pop(command_id, None)
                    return False
            else:
                await self._send(conn, cmd.model_dump())
                return True
                
        except Exception as e:
            logger.exception(f"发送消息指令失败: {e}")
            return False
    
    async def switch_chat_command(
        self,
        agent_id: str,
        command_id: str,
        chat_name: str
    ) -> bool:
        """向 Agent 发送切换聊天指令"""
        conn = self._connections.get(agent_id)
        if not conn:
            logger.error(f"Agent {agent_id} 未连接")
            return False
        
        cmd = SwitchChatCommand(
            command_id=command_id,
            chat_name=chat_name
        )
        
        try:
            await self._send(conn, cmd.model_dump())
            return True
        except Exception as e:
            logger.exception(f"发送切换聊天指令失败: {e}")
            return False
    
    async def ping_agent(self, agent_id: str) -> bool:
        """向 Agent 发送 ping"""
        conn = self._connections.get(agent_id)
        if not conn:
            return False
        
        ping = PingMessage()
        
        try:
            await self._send(conn, ping.model_dump())
            return True
        except:
            return False

