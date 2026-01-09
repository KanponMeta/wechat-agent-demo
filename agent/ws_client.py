"""
WebSocket 客户端 - 与服务器通信

严格遵循设计理念：
- Agent 无智能：仅负责截图（Observe）与执行原子动作（Act）
- 支持 Computer Use 闭环：observe -> act
- 连接后主动发送 ready observation，通知 Server 可以开始任务
"""
import asyncio
import json
import subprocess
import sys
import time
import uuid
from datetime import datetime
from typing import Callable, Dict, Optional, Tuple

from loguru import logger

try:
    import websockets
    from websockets.client import WebSocketClientProtocol
    HAS_WEBSOCKETS = True
except ImportError:
    HAS_WEBSOCKETS = False
    logger.warning("websockets 库未安装")

try:
    import mss
    HAS_MSS = True
except ImportError:
    HAS_MSS = False

import sys
from pathlib import Path

# 添加项目根目录到 path
project_root = Path(__file__).parent.parent
if str(project_root) not in sys.path:
    sys.path.insert(0, str(project_root))

from shared.protocol import (
    AgentCapabilities,
    AgentMessageType,
    CommandResultMessage,
    HeartbeatMessage,
    HelloMessage,
    MessageReceivedMessage,
    ObservationMessage,
    ServerMessageType,
    WeChatMessageData,
    WindowMeta,
)
from agent.config import get_agent_config
from agent.wechat_window_capture import WeChatWindowCapture
from agent.ui_actions import UIActionExecutor


class AgentWSClient:
    """
    Agent WebSocket 客户端
    
    支持：
    - 传统消息上报和指令执行
    - Computer Use 的 observe/act 闭环
    """
    
    def __init__(
        self,
        on_switch_chat: Optional[Callable[[str], bool]] = None,
        on_send_message: Optional[Callable[[str, str], bool]] = None,
    ):
        self.config = get_agent_config()
        self._ws: Optional[WebSocketClientProtocol] = None
        self._running = False
        self._connected = False
        self._reconnect_count = 0
        
        # 回调函数
        self.on_switch_chat = on_switch_chat
        self.on_send_message = on_send_message
        
        # Agent 能力
        self.capabilities = AgentCapabilities()
        
        # Computer Use 组件
        self.window_capture = WeChatWindowCapture(
            self.config.wechat_window_class,
            process_name=self.config.wechat_process_name,
        )
        self.action_executor = UIActionExecutor()
        # 最近一次截图元数据（用于 action_worker 做 DPI/scale 坐标映射）
        self._last_window_meta: Optional[dict] = None

    # ──────────────────────────────────────────────────────────────────────────
    # 截图策略
    # - 固定使用主屏整屏截图（窗口位置由 VL 在整屏中识别/推测）
    # - scale/width/height 由 Agent 自动探测并上报（不依赖手工配置）
    # - 分辨率校验在 Server 侧完成（SERVER_COMPUTER_USE__EXPECTED_SCREEN_WIDTH/HEIGHT）
    # ──────────────────────────────────────────────────────────────────────────

    def _normalize_window_meta(self, window_meta: dict, *, context: str) -> Tuple[dict, Optional[str]]:
        """
        规范化 window_meta：
        - scale/width/height 由 wechat_window_capture 自动探测
        - 这里仅做保底处理（若 capture 端未提供 scale 则默认 1.0）
        """
        wm = dict(window_meta or {})
        try:
            wm["scale"] = float(wm.get("scale") or 1.0)
        except Exception:
            wm["scale"] = 1.0
        return wm, None

    def _cache_window_meta_and_update_offset(self, window_meta: dict):
        """缓存 window_meta，并更新动作执行器的窗口偏移量（用于 click 坐标映射）"""
        try:
            self._last_window_meta = window_meta
        except Exception:
            self._last_window_meta = None

        try:
            self.action_executor.set_window_offset(
                window_meta.get("left", 0),
                window_meta.get("top", 0),
            )
        except Exception:
            # 不影响主流程；真正执行动作使用 action_worker 里的 offset
            pass
    
    @property
    def is_connected(self) -> bool:
        return self._connected and self._ws is not None

    async def _run_blocking(self, label: str, func, *args, timeout: Optional[float] = None, **kwargs):
        """
        在后台线程运行阻塞函数，避免卡住 asyncio 事件循环（否则会导致：
        - server 等不到 command_result -> act/observe 超时
        - WebSocket ping/pong 无法处理 -> keepalive ping timeout 断连
        """
        start = time.perf_counter()
        try:
            coro = asyncio.to_thread(func, *args, **kwargs)
            if timeout is not None and timeout > 0:
                return await asyncio.wait_for(coro, timeout=timeout)
            return await coro
        except asyncio.TimeoutError as e:
            logger.warning(f"[TIMEOUT] {label} 超时: {timeout}s")
            raise e
        finally:
            cost_ms = int((time.perf_counter() - start) * 1000)
            logger.debug(f"[PERF] {label} 耗时: {cost_ms}ms")
    
    async def connect(self) -> bool:
        """连接到服务器"""
        if not HAS_WEBSOCKETS:
            logger.error("websockets 库未安装，无法连接")
            return False
        
        try:
            url = f"{self.config.server_url}?token={self.config.agent_token}"
            logger.info(f"正在连接服务器: {self.config.server_url}")
            
            self._ws = await websockets.connect(
                url,
                ping_interval=20,
                ping_timeout=10,
                close_timeout=5,
            )
            
            self._connected = True
            self._reconnect_count = 0
            logger.info("WebSocket 连接成功")
            
            # 发送握手消息
            await self._send_hello()
            
            return True
            
        except Exception as e:
            logger.error(f"连接服务器失败: {e}")
            self._connected = False
            return False
    
    async def disconnect(self):
        """断开连接"""
        self._running = False
        self._connected = False
        
        if self._ws:
            try:
                await self._ws.close()
            except Exception:
                pass
            self._ws = None
        
        logger.info("已断开与服务器的连接")
    
    async def run(self):
        """运行客户端主循环"""
        self._running = True
        
        while self._running:
            if not self._connected:
                if await self.connect():
                    recv_task = asyncio.create_task(self._receive_loop())
                    heartbeat_task = asyncio.create_task(self._heartbeat_loop())
                    
                    done, pending = await asyncio.wait(
                        [recv_task, heartbeat_task],
                        return_when=asyncio.FIRST_COMPLETED
                    )
                    
                    for task in pending:
                        task.cancel()
                        try:
                            await task
                        except asyncio.CancelledError:
                            pass
                else:
                    self._reconnect_count += 1
                    
                    if (self.config.max_reconnect_attempts > 0 and 
                        self._reconnect_count >= self.config.max_reconnect_attempts):
                        logger.error(f"已达到最大重连次数")
                        break
            
            if self._running and not self._connected:
                logger.info(f"{self.config.reconnect_interval}秒后重试连接...")
                await asyncio.sleep(self.config.reconnect_interval)
    
    async def _send_hello(self):
        """发送握手消息"""
        # 检查微信状态
        wechat_running = await self._run_blocking(
            "is_wechat_running(hello)",
            self.window_capture.is_wechat_running,
            timeout=2.0,
        )
        
        # 基于真实依赖检测设置能力（不引入决策逻辑）
        self.capabilities = AgentCapabilities(
            # 约束：Agent 不使用 uiautomation/pywinauto（仅 UI 动作用 pyautogui；截图用 mss）
            has_uia=False,
            has_pywinauto=False,
            wechat_running=wechat_running,
            can_screenshot=HAS_MSS,
        )
        
        logger.info(f"Agent 能力检测: UIA=False, pywinauto=False, mss={HAS_MSS}, 微信={wechat_running}")
        
        hello = HelloMessage(
            agent_id=self.config.agent_id,
            version="2.0.0",
            capabilities=self.capabilities,
        )
        await self._send(hello.model_dump())
        logger.info(f"已发送握手消息，Agent ID: {self.config.agent_id}")
    
    async def _receive_loop(self):
        """接收消息循环"""
        try:
            async for message in self._ws:
                try:
                    data = json.loads(message)
                    await self._handle_message(data)
                except json.JSONDecodeError:
                    logger.warning(f"收到无效的 JSON 消息: {message[:100]}")
                except Exception as e:
                    logger.exception(f"处理消息失败: {e}")
        except websockets.exceptions.ConnectionClosed as e:
            logger.warning(f"WebSocket 连接关闭: {e}")
        except Exception as e:
            logger.exception(f"接收消息异常: {e}")
        finally:
            self._connected = False
    
    async def _heartbeat_loop(self):
        """心跳循环"""
        try:
            while self._running and self._connected:
                await asyncio.sleep(self.config.heartbeat_interval)
                
                if self._connected:
                    wechat_running = await self._run_blocking(
                        "is_wechat_running(heartbeat)",
                        self.window_capture.is_wechat_running,
                        timeout=2.0,
                    )
                    self.capabilities.wechat_running = wechat_running
                    
                    heartbeat = HeartbeatMessage(
                        agent_id=self.config.agent_id,
                        wechat_running=wechat_running,
                    )
                    await self._send(heartbeat.model_dump())
                    logger.debug("已发送心跳")
        except asyncio.CancelledError:
            pass
        except Exception as e:
            logger.exception(f"心跳发送异常: {e}")
    
    async def _send_ready_observation(self):
        """
        发送就绪观测（Agent 启动后主动上报）
        
        用途：通知 Server 该 Agent 已就绪，可以开始接收任务
        这仍然满足"Agent 无智能"：只是做一次能力验证并上报"现在可观察/可执行"
        """
        logger.info("[READY] 开始就绪验证...")
        
        # 步骤1：确保微信在前台
        logger.info("[READY]   ├─ 步骤1: 确保微信窗口在前台...")
        try:
            fg_success, fg_error = await self._run_blocking(
                "ensure_wechat_foreground(ready)",
                self.window_capture.ensure_wechat_foreground,
                timeout=6.0,
            )
        except asyncio.TimeoutError:
            fg_success, fg_error = False, "ensure_wechat_foreground 超时"
        except Exception as e:
            fg_success, fg_error = False, f"ensure_wechat_foreground 异常: {e}"
        if not fg_success:
            self.capabilities.wechat_running = False
            logger.warning(f"[READY]   ├─ ✗ 前台激活失败: {fg_error}")
            logger.warning("[READY]   └─ 跳过就绪上报，等待后续 observe 指令")
            return
        logger.info("[READY]   ├─ ✓ 微信已在前台")
        
        self.capabilities.wechat_running = True
        
        # 步骤2：截图验证
        logger.info("[READY]   ├─ 步骤2: 截图验证...")
        try:
            use_primary = True
            result = await self._run_blocking(
                "capture_to_base64(ready)",
                lambda: self.window_capture.capture_to_base64(use_primary_screen=use_primary),
                timeout=8.0,
            )
        except asyncio.TimeoutError:
            result = None
        except Exception as e:
            logger.warning(f"[READY]   ├─ ✗ 截图异常: {e}")
            result = None
        
        if result:
            screenshot_base64, window_meta = result
            window_meta, err = self._normalize_window_meta(window_meta, context="ready")
            if err:
                logger.warning(f"[READY]   ├─ ✗ {err}")
                logger.warning("[READY]   └─ 跳过就绪上报，等待后续 observe 指令")
                return

            self._cache_window_meta_and_update_offset(window_meta)
            
            # 发送就绪 observation（command_id="ready"）
            obs = ObservationMessage(
                agent_id=self.config.agent_id,
                command_id="ready",
                screenshot_base64=screenshot_base64,
                window_meta=WindowMeta(**window_meta),
            )
            await self._send(obs.model_dump())
            logger.info(f"[READY]   └─ ✓ 就绪观测已发送: {window_meta['width']}x{window_meta['height']}")
            logger.info("[READY] Agent 已就绪，等待 Server 下发任务")
        else:
            logger.warning("[READY]   ├─ ✗ 截图失败")
            logger.warning("[READY]   └─ 跳过就绪上报，等待后续 observe 指令")

    async def _handle_message(self, data: dict):
        """处理服务器消息"""
        msg_type = data.get("type")
        command_id = data.get("command_id", "")[:12] if data.get("command_id") else ""
        logger.info(f"[WORKFLOW] ◀ 收到服务器指令: {msg_type} {command_id}")
        
        if msg_type == ServerMessageType.HELLO_ACK:
            logger.info(f"握手确认: {data.get('message', 'OK')}")
            # 收到握手确认后，主动发送就绪观测
            await self._send_ready_observation()
        
        elif msg_type == ServerMessageType.SWITCH_CHAT:
            await self._handle_switch_chat(data)
        
        elif msg_type == ServerMessageType.SEND_MESSAGE:
            await self._handle_send_message(data)
        
        elif msg_type == ServerMessageType.OBSERVE:
            await self._handle_observe(data)
        
        elif msg_type == ServerMessageType.ACT:
            await self._handle_act(data)
        
        elif msg_type == ServerMessageType.PING:
            heartbeat = HeartbeatMessage(
                agent_id=self.config.agent_id,
                wechat_running=self.capabilities.wechat_running,
            )
            await self._send(heartbeat.model_dump())
        
        else:
            logger.warning(f"未知的消息类型: {msg_type}")
    
    async def _handle_switch_chat(self, data: dict):
        """处理切换聊天指令"""
        command_id = data.get("command_id", "")
        chat_name = data.get("chat_name", "")
        
        logger.info(f"执行切换聊天: {chat_name}")
        
        success = False
        error = None
        
        if self.on_switch_chat:
            try:
                success = self.on_switch_chat(chat_name)
            except Exception as e:
                error = str(e)
                logger.exception(f"切换聊天失败: {e}")
        else:
            error = "未设置 on_switch_chat 回调"
        
        await self._send_command_result(command_id, success, error)
    
    async def _handle_send_message(self, data: dict):
        """处理发送消息指令"""
        command_id = data.get("command_id", "")
        chat_name = data.get("chat_name", "")
        message = data.get("message", "")
        
        logger.info(f"执行发送消息到 [{chat_name}]: {message[:50]}...")
        
        success = False
        error = None
        
        if self.on_send_message:
            try:
                success = self.on_send_message(chat_name, message)
            except Exception as e:
                error = str(e)
                logger.exception(f"发送消息失败: {e}")
        else:
            error = "未设置 on_send_message 回调"
        
        await self._send_command_result(command_id, success, error)
    
    async def _handle_observe(self, data: dict):
        """处理观测指令（截图）"""
        command_id = data.get("command_id", "")
        
        logger.info(f"[WORKFLOW] ▶ 开始执行观测 (截图): {command_id[:12]}")
        
        # 确保微信在前台
        logger.info("[WORKFLOW]   ├─ 步骤1: 确保微信窗口在前台...")
        try:
            fg_success, fg_error = await self._run_blocking(
                f"ensure_wechat_foreground(observe:{command_id[:12]})",
                self.window_capture.ensure_wechat_foreground,
                timeout=6.0,
            )
        except asyncio.TimeoutError:
            fg_success, fg_error = False, "ensure_wechat_foreground 超时"
        except Exception as e:
            fg_success, fg_error = False, f"ensure_wechat_foreground 异常: {e}"
        if not fg_success:
            self.capabilities.wechat_running = False
            logger.error(f"[WORKFLOW]   └─ ✗ 前台激活失败: {fg_error}")
            await self._send_command_result(command_id, False, fg_error)
            return
        logger.info("[WORKFLOW]   ├─ ✓ 微信已在前台")
        
        # 前台激活成功，更新状态
        self.capabilities.wechat_running = True
        
        logger.info("[WORKFLOW]   ├─ 步骤2: 截取微信窗口...")
        try:
            use_primary = True
            result = await self._run_blocking(
                f"capture_to_base64(observe:{command_id[:12]})",
                lambda: self.window_capture.capture_to_base64(use_primary_screen=use_primary),
                timeout=8.0,
            )
        except asyncio.TimeoutError:
            result = None
        except Exception as e:
            logger.error(f"[WORKFLOW]   └─ ✗ 截图异常: {e}")
            result = None
        
        if result:
            screenshot_base64, window_meta = result
            window_meta, err = self._normalize_window_meta(window_meta, context="observe")
            if err:
                logger.error(f"[WORKFLOW]   └─ ✗ {err}")
                await self._send_command_result(command_id, False, err)
                return

            self._cache_window_meta_and_update_offset(window_meta)
            
            obs = ObservationMessage(
                agent_id=self.config.agent_id,
                command_id=command_id,
                screenshot_base64=screenshot_base64,
                window_meta=WindowMeta(**window_meta),
            )
            await self._send(obs.model_dump())
            logger.info(f"[WORKFLOW]   └─ ✓ 截图完成并发送: {window_meta['width']}x{window_meta['height']}, {len(screenshot_base64)//1024}KB")
        else:
            logger.error("[WORKFLOW]   └─ ✗ 截图失败")
            await self._send_command_result(
                command_id, False, "截图失败"
            )
    
    async def _handle_act(self, data: dict):
        """处理动作执行指令"""
        command_id = data.get("command_id", "")
        actions = data.get("actions", [])
        observe_after = data.get("observe_after", True)
        
        # 格式化动作摘要
        action_summary = ", ".join([a.get("action", "?") for a in actions[:3]])
        if len(actions) > 3:
            action_summary += f"... (+{len(actions)-3})"
        
        logger.info(f"[WORKFLOW] ▶ 开始执行动作: {command_id[:12]}")
        logger.info(f"[WORKFLOW]   ├─ 动作列表 ({len(actions)}个): [{action_summary}]")
        
        # 确保微信在前台
        logger.info("[WORKFLOW]   ├─ 步骤1: 确保微信窗口在前台...")
        try:
            fg_success, fg_error = await self._run_blocking(
                f"ensure_wechat_foreground(act:{command_id[:12]})",
                self.window_capture.ensure_wechat_foreground,
                timeout=6.0,
            )
        except asyncio.TimeoutError:
            fg_success, fg_error = False, "ensure_wechat_foreground 超时"
        except Exception as e:
            fg_success, fg_error = False, f"ensure_wechat_foreground 异常: {e}"
        if not fg_success:
            self.capabilities.wechat_running = False
            logger.error(f"[WORKFLOW]   └─ ✗ 前台激活失败: {fg_error}")
            await self._send_command_result(command_id, False, fg_error)
            return
        logger.info("[WORKFLOW]   ├─ ✓ 微信已在前台")
        
        # 前台激活成功，更新状态
        self.capabilities.wechat_running = True
        
        # 执行动作
        logger.info("[WORKFLOW]   ├─ 步骤2: 执行UI动作...")
        try:
            # 关键：隔离执行动作到独立子进程，避免任何 UI 库卡死导致主进程无法回包
            def _run_actions_isolated():
                payload = {
                    "window_offset": [self.action_executor.window_offset[0], self.action_executor.window_offset[1]],
                    "window_meta": (getattr(self, "_last_window_meta", None) or {}),
                    "actions": actions,
                }
                try:
                    cp = subprocess.run(
                        [sys.executable, "-m", "agent.action_worker"],
                        input=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                        stdout=subprocess.PIPE,
                        stderr=subprocess.DEVNULL,
                        timeout=8.0,
                        check=False,
                    )
                except subprocess.TimeoutExpired:
                    return {
                        "success": False,
                        "completed": 0,
                        "total": len(actions),
                        "errors": [{"index": 0, "action": "act", "error": "action_worker 超时"}],
                    }
                except Exception as e:
                    return {
                        "success": False,
                        "completed": 0,
                        "total": len(actions),
                        "errors": [{"index": 0, "action": "act", "error": f"action_worker 异常: {e}"}],
                    }
                out = (cp.stdout or b"").decode("utf-8", errors="replace").strip()
                if not out:
                    return {
                        "success": False,
                        "completed": 0,
                        "total": len(actions),
                        "errors": [{"index": 0, "action": "act", "error": f"action_worker no output (exit_code={cp.returncode})"}],
                    }
                try:
                    return json.loads(out)
                except Exception:
                    return {
                        "success": False,
                        "completed": 0,
                        "total": len(actions),
                        "errors": [{"index": 0, "action": "act", "error": f"action_worker invalid json (exit_code={cp.returncode})"}],
                    }

            result = await self._run_blocking(
                f"execute_actions_isolated(act:{command_id[:12]})",
                _run_actions_isolated,
                timeout=9.0,
            )
        except asyncio.TimeoutError:
            # 关键：即使动作执行卡住，也要及时回包，避免 server 30s 超时后误判“假装执行”
            result = {
                "success": False,
                "completed": 0,
                "total": len(actions),
                "errors": [{"index": 0, "action": "act", "error": "execute_actions 超时"}],
            }
        except Exception as e:
            result = {
                "success": False,
                "completed": 0,
                "total": len(actions),
                "errors": [{"index": 0, "action": "act", "error": f"execute_actions 异常: {e}"}],
            }
        
        if result["success"]:
            logger.info(f"[WORKFLOW]   ├─ ✓ 动作执行成功: {result['completed']}/{result['total']}")
        else:
            logger.warning(f"[WORKFLOW]   ├─ ✗ 动作执行失败: {result['completed']}/{result['total']}, 错误: {result['errors']}")
        
        observation = None
        if observe_after:
            # 执行后立即截图
            logger.info("[WORKFLOW]   ├─ 步骤3: 执行后截图...")
            try:
                use_primary = True
                obs_result = await self._run_blocking(
                    f"capture_to_base64(after_act:{command_id[:12]})",
                    lambda: self.window_capture.capture_to_base64(use_primary_screen=use_primary),
                    timeout=8.0,
                )
            except asyncio.TimeoutError:
                obs_result = None
            except Exception as e:
                logger.warning(f"[WORKFLOW]   ├─ ✗ 执行后截图异常: {e}")
                obs_result = None
            if obs_result:
                screenshot_base64, window_meta = obs_result
                window_meta, err = self._normalize_window_meta(window_meta, context="after_act")
                if err:
                    # act 已完成：不回滚、不失败；仅记录告警并继续附带 observation（便于排查）
                    logger.warning(f"[WORKFLOW]   ├─ ⚠ {err}")

                self._cache_window_meta_and_update_offset(window_meta)
                observation = {
                    "screenshot_base64": screenshot_base64,
                    "window_meta": window_meta,
                }
                logger.info(f"[WORKFLOW]   ├─ ✓ 截图完成: {window_meta['width']}x{window_meta['height']}")
            else:
                logger.warning("[WORKFLOW]   ├─ ✗ 执行后截图失败")
        
        logger.info(f"[WORKFLOW]   └─ 发送执行结果: success={result['success']}")
        await self._send_command_result(
            command_id,
            result["success"],
            "; ".join([e["error"] for e in result["errors"]]) if result["errors"] else None,
            data={
                "completed": result.get("completed"),
                "total": result.get("total"),
                # 带上错误详情（只用于调试定位 click 为什么失败/超时；不包含敏感信息）
                "errors": result.get("errors"),
            },
            observation=observation
        )
    
    async def _send_command_result(
        self,
        command_id: str,
        success: bool,
        error: Optional[str] = None,
        data: Optional[dict] = None,
        observation: Optional[dict] = None
    ):
        """发送指令执行结果"""
        result = CommandResultMessage(
            agent_id=self.config.agent_id,
            command_id=command_id,
            success=success,
            error=error,
            data=data,
            observation=observation,
        )
        await self._send(result.model_dump())
    
    async def report_messages(self, messages: list, current_chat: Optional[str] = None):
        """上报微信消息到服务器"""
        if not self._connected:
            logger.warning("未连接服务器，无法上报消息")
            return
        
        msg = MessageReceivedMessage(
            agent_id=self.config.agent_id,
            messages=messages,
            current_chat=current_chat,
        )
        await self._send(msg.model_dump())
        logger.debug(f"已上报 {len(messages)} 条消息")
    
    async def _send(self, data: dict):
        """发送消息"""
        if not self._connected or not self._ws:
            logger.warning("未连接，无法发送消息")
            return
        
        try:
            def json_serializer(obj):
                if isinstance(obj, datetime):
                    return obj.isoformat()
                raise TypeError(f"Object of type {type(obj)} is not JSON serializable")
            
            message = json.dumps(data, default=json_serializer, ensure_ascii=False)
            await self._ws.send(message)
        except Exception as e:
            logger.exception(f"发送消息失败: {e}")
            self._connected = False

