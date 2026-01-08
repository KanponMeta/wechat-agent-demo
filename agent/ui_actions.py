"""
UI 动作执行模块

执行原子 UI 动作：click, type, key, scroll, wait
"""
import time
from typing import List, Optional, Tuple

from loguru import logger

try:
    import pyautogui
    pyautogui.FAILSAFE = False  # 禁用安全模式（移动到角落不会停止）
    pyautogui.PAUSE = 0.1  # 动作间隔
    HAS_PYAUTOGUI = True
except ImportError:
    HAS_PYAUTOGUI = False
    logger.warning("pyautogui 库未安装，将使用 win32api")

try:
    import ctypes
    from ctypes import wintypes
    HAS_WIN32 = True
except ImportError:
    HAS_WIN32 = False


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
    
    def __init__(self, window_offset: Tuple[int, int] = (0, 0)):
        """
        Args:
            window_offset: 窗口偏移量 (left, top)，用于将相对坐标转换为屏幕坐标
        """
        self.window_offset = window_offset
    
    def set_window_offset(self, left: int, top: int):
        """设置窗口偏移量"""
        self.window_offset = (left, top)
    
    def to_screen_coords(self, x: int, y: int) -> Tuple[int, int]:
        """将相对于窗口的坐标转换为屏幕坐标"""
        screen_x = self.window_offset[0] + x
        screen_y = self.window_offset[1] + y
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
        
        # 默认使用 pyautogui（更符合直觉，也更不容易踩 Win32 细节坑）
        if HAS_PYAUTOGUI:
            if double:
                pyautogui.doubleClick(screen_x, screen_y, button=button)
            else:
                pyautogui.click(screen_x, screen_y, button=button)
        elif HAS_WIN32:
            # 兜底：仅当 pyautogui 不可用时才使用 Win32
            self._win32_click(screen_x, screen_y, button, double)
        else:
            return {"success": False, "error": "无可用的点击库"}
        
        return {"success": True}
    
    def _do_type(self, action: dict) -> dict:
        """执行输入"""
        text = action.get("text", "")
        clear_first = action.get("clear_first", False)
        
        if not text:
            return {"success": True}
        
        logger.debug(f"输入文本: {text[:50]}...")
        
        if clear_first:
            # Ctrl+A 全选
            if HAS_PYAUTOGUI:
                pyautogui.hotkey("ctrl", "a")
                time.sleep(0.1)
        
        if HAS_PYAUTOGUI:
            # 使用剪贴板方式输入中文
            try:
                import pyperclip
                pyperclip.copy(text)
                pyautogui.hotkey("ctrl", "v")
            except ImportError:
                # fallback：直接输入（可能不支持中文）
                pyautogui.typewrite(text, interval=0.02)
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
    
    def _win32_click(self, x: int, y: int, button: str = "left", double: bool = False):
        """使用 Win32 API 点击"""
        if not HAS_WIN32:
            raise RuntimeError("win32 不可用")
        
        # 移动鼠标
        ctypes.windll.user32.SetCursorPos(x, y)
        time.sleep(0.05)
        
        # 鼠标事件常量
        MOUSEEVENTF_LEFTDOWN = 0x0002
        MOUSEEVENTF_LEFTUP = 0x0004
        MOUSEEVENTF_RIGHTDOWN = 0x0008
        MOUSEEVENTF_RIGHTUP = 0x0010
        
        if button == "right":
            down = MOUSEEVENTF_RIGHTDOWN
            up = MOUSEEVENTF_RIGHTUP
        else:
            down = MOUSEEVENTF_LEFTDOWN
            up = MOUSEEVENTF_LEFTUP
        
        clicks = 2 if double else 1
        for _ in range(clicks):
            ctypes.windll.user32.mouse_event(down, 0, 0, 0, 0)
            time.sleep(0.02)
            ctypes.windll.user32.mouse_event(up, 0, 0, 0, 0)
            time.sleep(0.05)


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

