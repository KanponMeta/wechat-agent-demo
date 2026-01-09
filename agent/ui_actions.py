"""
UI 动作执行模块

执行原子 UI 动作：click, type, key, scroll, wait
"""
import time
import sys
from typing import List, Tuple

from loguru import logger

# 约束：本项目仅在 Windows 上运行，且只允许使用 pyautogui 作为 GUI 自动化实现。
IS_WINDOWS = sys.platform.startswith("win")

try:
    import pyautogui
    pyautogui.FAILSAFE = False  # 禁用安全模式（移动到角落不会停止）
    pyautogui.PAUSE = 0.1  # 动作间隔
    HAS_PYAUTOGUI = True
except ImportError:
    HAS_PYAUTOGUI = False
    logger.warning("pyautogui 库未安装：UI 动作将不可用（本项目仅允许使用 pyautogui）")

# 按键映射
KEY_MAP = {
    "enter": "enter",
    "return": "enter",
    "tab": "tab",
    "escape": "escape",
    "esc": "escape",
    "space": "space",
    "backspace": "backspace",
    "delete": "delete",
    "up": "up",
    "down": "down",
    "left": "left",
    "right": "right",
    "home": "home",
    "end": "end",
    "pageup": "pageup",
    "pagedown": "pagedown",
    "ctrl+a": ["ctrl", "a"],
    "ctrl+c": ["ctrl", "c"],
    "ctrl+v": ["ctrl", "v"],
    "ctrl+x": ["ctrl", "x"],
    "ctrl+z": ["ctrl", "z"],
    "ctrl+f": ["ctrl", "f"],
    "ctrl+s": ["ctrl", "s"],
    "ctrl+enter": ["ctrl", "enter"],
    "shift+enter": ["shift", "enter"],
    "alt+f4": ["alt", "f4"],
}


class UIActionExecutor:
    """
    UI 动作执行器
    
    执行原子动作并返回结果
    """
    
    def __init__(
        self,
        window_offset: Tuple[int, int] = (0, 0),
        scale: float = 1.0,
    ):
        """
        Args:
            window_offset: 窗口偏移量 (left, top)，用于将相对坐标转换为屏幕坐标
            scale: 坐标缩放系数，由 Agent 自动探测系统 DPI 并通过 window_meta.scale 传入
        """
        if not IS_WINDOWS:
            raise RuntimeError("UIActionExecutor 仅支持 Windows（仅允许使用 pyautogui）")
        if not HAS_PYAUTOGUI:
            raise RuntimeError("缺少依赖：pyautogui 未安装（本项目仅允许使用 pyautogui）")
        self.window_offset = window_offset
        self.scale = float(scale or 1.0)
    
    def set_window_offset(self, left: int, top: int):
        """设置窗口偏移量"""
        self.window_offset = (left, top)

    def set_scale(self, scale: float):
        """设置坐标缩放系数"""
        self.scale = float(scale or 1.0)
    
    def to_screen_coords(self, x: int, y: int) -> Tuple[int, int]:
        """将相对于窗口的坐标转换为屏幕坐标"""
        # x/y 来自“截图坐标系”，需要先按 scale 缩放，再加上窗口偏移
        screen_x = self.window_offset[0] + int(round(x * self.scale))
        screen_y = self.window_offset[1] + int(round(y * self.scale))
        return screen_x, screen_y
    
    def execute_action(self, action: dict) -> dict:
        """
        执行单个动作
        
        Args:
            action: 动作字典，包含 action 类型和参数
            
        Returns:
            dict: {success: bool, error?: str}
        """
        action_type = action.get("action", "")
        
        try:
            if action_type == "click":
                return self._do_click(action)
            elif action_type == "type":
                return self._do_type(action)
            elif action_type == "key":
                return self._do_key(action)
            elif action_type == "scroll":
                return self._do_scroll(action)
            elif action_type == "wait":
                return self._do_wait(action)
            else:
                return {"success": False, "error": f"未知动作类型: {action_type}"}
        except Exception as e:
            logger.exception(f"执行动作 {action_type} 失败: {e}")
            return {"success": False, "error": str(e)}
    
    def execute_actions(self, actions: List[dict]) -> dict:
        """
        执行多个动作
        
        Returns:
            dict: {success: bool, completed: int, total: int, errors: list}
        """
        results = {
            "success": True,
            "completed": 0,
            "total": len(actions),
            "errors": [],
        }
        
        logger.info(f"[ACTION] 开始执行 {len(actions)} 个UI动作")
        
        for i, action in enumerate(actions):
            action_type = action.get("action", "unknown")
            action_desc = self._format_action_desc(action)
            logger.info(f"[ACTION]   [{i+1}/{len(actions)}] {action_type}: {action_desc}")
            
            result = self.execute_action(action)
            
            if result.get("success"):
                results["completed"] += 1
                logger.debug(f"[ACTION]   [{i+1}] ✓ 成功")
            else:
                results["success"] = False
                results["errors"].append({
                    "index": i,
                    "action": action.get("action"),
                    "error": result.get("error"),
                })
                logger.warning(f"[ACTION]   [{i+1}] ✗ 失败: {result.get('error')}")
                # 遇到错误继续执行（不中断）
        
        logger.info(f"[ACTION] 执行完成: {results['completed']}/{results['total']} 成功")
        return results
    
    def _format_action_desc(self, action: dict) -> str:
        """格式化动作描述"""
        action_type = action.get("action", "")
        if action_type == "click":
            return f"点击({action.get('x')}, {action.get('y')})"
        elif action_type == "type":
            text = action.get("text", "")
            return f"输入 \"{text[:20]}{'...' if len(text)>20 else ''}\""
        elif action_type == "key":
            return f"按键 [{action.get('key')}]"
        elif action_type == "scroll":
            return f"滚动 delta={action.get('delta')}"
        elif action_type == "wait":
            return f"等待 {action.get('seconds')}秒"
        return str(action)
    
    def _do_click(self, action: dict) -> dict:
        """执行点击"""
        x = action.get("x", 0)
        y = action.get("y", 0)
        button = action.get("button", "left")
        double = action.get("double", False)
        
        screen_x, screen_y = self.to_screen_coords(x, y)
        
        # 这里用 INFO 记录屏幕坐标，方便排查“看起来没点”的坐标/缩放问题
        logger.info(f"[ACTION] 点击屏幕坐标 ({screen_x}, {screen_y}) button={button} double={double}")
        try:
            if double:
                pyautogui.doubleClick(screen_x, screen_y, button=button)
            else:
                pyautogui.click(screen_x, screen_y, button=button)
            return {"success": True}
        except Exception as e:
            return {"success": False, "error": f"click failed: {e}"}
    
    def _do_type(self, action: dict) -> dict:
        """执行输入"""
        text = action.get("text", "")
        clear_first = action.get("clear_first", False)
        click_first = action.get("click_first", False)
        click_x = action.get("click_x")
        click_y = action.get("click_y")
        
        if not text:
            return {"success": True}
        
        # 调试日志：显示文本类型和内容
        logger.info(f"[TYPE] 收到文本: type={type(text).__name__}, len={len(text)}")
        logger.info(f"[TYPE] 文本前100字符: {repr(text[:100])}")
        
        if HAS_PYAUTOGUI:
            # ═══════════════════════════════════════════════════════════════════
            # 关键修复：先点击目标位置，确保输入框获得焦点（进入编辑模式）
            # 微信桌面版的输入框需要先激活才能输入文字
            # ═══════════════════════════════════════════════════════════════════
            try:
                if click_first and click_x is not None and click_y is not None:
                    # 使用指定的坐标点击
                    pyautogui.click(click_x, click_y)
                    logger.debug(f"[TYPE] 点击指定位置 ({click_x}, {click_y}) 激活输入框")
                else:
                    # 点击当前鼠标位置
                    current_pos = pyautogui.position()
                    pyautogui.click(current_pos.x, current_pos.y)
                    logger.debug(f"[TYPE] 点击当前位置 ({current_pos.x}, {current_pos.y}) 激活输入框")
                time.sleep(0.3)  # 等待输入框激活
            except Exception as e:
                logger.warning(f"[TYPE] 点击激活失败，继续尝试输入: {e}")
        
        if clear_first:
            # Ctrl+A 全选
            if HAS_PYAUTOGUI:
                pyautogui.hotkey("ctrl", "a")
                time.sleep(0.1)
        
        if HAS_PYAUTOGUI:
            # 使用剪贴板方式输入中文（Windows 环境）
            try:
                # 确保文本是正确的 Unicode 字符串
                if isinstance(text, bytes):
                    text = text.decode('utf-8')
                
                # 处理转义字符：确保 \n 是真正的换行符
                text = text.replace('\\n', '\n').replace('\\t', '\t')
                
                logger.info(f"[TYPE] 准备输入文本 (len={len(text)}): {repr(text[:50])}...")
                
                # Windows：使用 win32clipboard 直接写入剪贴板（支持 Unicode）
                try:
                    import win32clipboard
                    import win32con
                    
                    win32clipboard.OpenClipboard()
                    try:
                        win32clipboard.EmptyClipboard()
                        # 使用 CF_UNICODETEXT 格式写入 Unicode 文本
                        win32clipboard.SetClipboardData(win32con.CF_UNICODETEXT, text)
                        logger.debug("[TYPE] 使用 win32clipboard 写入剪贴板成功")
                    finally:
                        win32clipboard.CloseClipboard()
                    
                except ImportError:
                    # win32clipboard 不可用，使用 pyperclip
                    logger.debug("[TYPE] win32clipboard 不可用，尝试 pyperclip")
                    import pyperclip
                    pyperclip.copy(text)
                    logger.debug("[TYPE] 使用 pyperclip 写入剪贴板")
                
                time.sleep(0.15)  # 等待剪贴板写入完成
                pyautogui.hotkey("ctrl", "v")
                logger.info("[TYPE] 已执行 Ctrl+V 粘贴")
                
            except Exception as e:
                logger.exception(f"[TYPE] 输入失败: {e}")
                return {"success": False, "error": f"输入失败: {e}"}
        else:
            return {"success": False, "error": "无可用的输入库"}
        
        return {"success": True}
    
    def _do_key(self, action: dict) -> dict:
        """执行按键"""
        key = action.get("key", "").lower()
        
        logger.debug(f"按键: {key}")
        
        # 查找映射
        mapped = KEY_MAP.get(key, key)
        
        if HAS_PYAUTOGUI:
            if isinstance(mapped, list):
                # 组合键
                pyautogui.hotkey(*mapped)
            else:
                pyautogui.press(mapped)
        else:
            return {"success": False, "error": "无可用的按键库"}
        
        return {"success": True}
    
    def _do_scroll(self, action: dict) -> dict:
        """执行滚动"""
        x = action.get("x", 0)
        y = action.get("y", 0)
        delta = action.get("delta", 0)
        
        screen_x, screen_y = self.to_screen_coords(x, y)
        
        logger.debug(f"滚动 ({screen_x}, {screen_y}) delta={delta}")
        
        if HAS_PYAUTOGUI:
            # 移动到目标位置
            pyautogui.moveTo(screen_x, screen_y)
            # 滚动（正数向上，负数向下）
            pyautogui.scroll(-delta)  # pyautogui 滚动方向与我们的定义相反
        else:
            return {"success": False, "error": "无可用的滚动库"}
        
        return {"success": True}
    
    def _do_wait(self, action: dict) -> dict:
        """执行等待"""
        seconds = action.get("seconds", 1.0)
        
        logger.debug(f"等待 {seconds} 秒")
        time.sleep(seconds)
        
        return {"success": True}


# 测试代码
if __name__ == "__main__":
    executor = UIActionExecutor(window_offset=(0, 0))
    
    # 测试动作
    actions = [
        {"action": "wait", "seconds": 1},
        {"action": "click", "x": 500, "y": 300},
        {"action": "type", "text": "Hello, World!"},
        {"action": "key", "key": "enter"},
    ]
    
    print("准备执行动作...")
    time.sleep(2)
    
    result = executor.execute_actions(actions)
    print(f"结果: {result}")

