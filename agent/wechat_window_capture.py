"""
微信窗口截图模块

支持两种截图模式：
1. 主屏整屏截图（默认）：截取 Windows 主显示器整个屏幕
2. 微信窗口截图（可选）：只截取微信窗口客户区
"""
import base64
import ctypes
import os
from ctypes import wintypes
from io import BytesIO
from typing import List, Optional, Tuple

from loguru import logger

try:
    import mss
    HAS_MSS = True
except ImportError:
    HAS_MSS = False
    logger.warning("mss 库未安装，截图功能不可用")

try:
    from PIL import Image
    HAS_PIL = True
except ImportError:
    HAS_PIL = False
    logger.warning("PIL 库未安装，图片处理功能不可用")


# Windows API 常量
SW_RESTORE = 9
SW_SHOWNOACTIVATE = 4
SW_SHOW = 5

# SetWindowPos 标志
SWP_NOMOVE = 0x0002
SWP_NOSIZE = 0x0001
SWP_SHOWWINDOW = 0x0040

# HWND 特殊值
HWND_TOPMOST = -1
HWND_NOTOPMOST = -2

# GetSystemMetrics 常量（用于获取主屏尺寸）
SM_CXSCREEN = 0  # 主屏宽度
SM_CYSCREEN = 1  # 主屏高度


class WindowRect:
    """窗口矩形区域"""
    
    def __init__(self, left: int, top: int, width: int, height: int):
        self.left = left
        self.top = top
        self.width = width
        self.height = height
    
    def to_dict(self) -> dict:
        # scale 固定为 1.0：
        # 因为 action_worker 已设置 DPI Awareness，截图和点击坐标都是物理像素，无需缩放。
        return {
            "left": self.left,
            "top": self.top,
            "width": self.width,
            "height": self.height,
            "scale": 1.0,
        }
    
    def __repr__(self):
        return f"WindowRect(left={self.left}, top={self.top}, width={self.width}, height={self.height})"


class WeChatWindowCapture:
    """
    微信窗口截图
    
    功能：
    - 定位微信窗口句柄
    - 获取窗口客户区（内部区域）坐标
    - 使用 mss 只截取窗口内部内容
    - 返回 PNG base64 编码
    """
    
    def __init__(
        self,
        window_class: str = "WeChatMainWndForPC",
        process_name: str = "WeChat.exe",
        title_keywords: Optional[List[str]] = None,
    ):
        """
        Args:
            window_class: 微信窗口类名
            process_name: 微信进程名（用于兜底匹配）
            title_keywords: 窗口标题关键字（用于兜底匹配）
        """
        self.window_class = window_class
        self.process_name = process_name
        self.title_keywords = title_keywords or ["微信", "WeChat"]
        self._hwnd: Optional[int] = None
        
        # Windows API
        self.user32 = ctypes.windll.user32
        self.dwmapi = ctypes.windll.dwmapi
        self.kernel32 = ctypes.windll.kernel32
    
    def _is_window_valid(self, hwnd: int) -> bool:
        try:
            return bool(hwnd) and bool(self.user32.IsWindow(hwnd))
        except Exception:
            return False

    def _get_window_text(self, hwnd: int) -> str:
        try:
            length = self.user32.GetWindowTextLengthW(hwnd)
            if length <= 0:
                return ""
            buf = ctypes.create_unicode_buffer(length + 1)
            self.user32.GetWindowTextW(hwnd, buf, length + 1)
            return buf.value or ""
        except Exception:
            return ""

    def _get_class_name(self, hwnd: int) -> str:
        try:
            buf = ctypes.create_unicode_buffer(256)
            self.user32.GetClassNameW(hwnd, buf, 256)
            return buf.value or ""
        except Exception:
            return ""

    def _get_process_name(self, hwnd: int) -> str:
        """
        通过窗口句柄获取进程名（尽量不引入额外依赖）
        """
        try:
            pid = wintypes.DWORD()
            self.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value == 0:
                return ""

            PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
            hproc = self.kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
            if not hproc:
                return ""
            try:
                # QueryFullProcessImageNameW
                size = wintypes.DWORD(1024)
                buf = ctypes.create_unicode_buffer(size.value)
                if self.kernel32.QueryFullProcessImageNameW(hproc, 0, buf, ctypes.byref(size)):
                    full_path = buf.value or ""
                    return os.path.basename(full_path)
            finally:
                self.kernel32.CloseHandle(hproc)
        except Exception:
            return ""
        return ""

    def _enum_top_level_windows(self) -> List[int]:
        hwnds: List[int] = []

        @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        def enum_proc(hwnd, lparam):
            hwnds.append(int(hwnd))
            return True

        try:
            self.user32.EnumWindows(enum_proc, 0)
        except Exception:
            return []
        return hwnds

    def _score_candidate(self, hwnd: int) -> int:
        """
        候选窗口打分：更偏向前台/可见/标题有关键字/进程名命中/类名命中。
        """
        score = 0
        try:
            if self.user32.IsWindowVisible(hwnd):
                score += 10
        except Exception:
            pass

        try:
            if int(self.user32.GetForegroundWindow()) == int(hwnd):
                score += 50
        except Exception:
            pass

        cls = self._get_class_name(hwnd)
        title = self._get_window_text(hwnd)
        proc = self._get_process_name(hwnd)

        if cls and self.window_class and cls == self.window_class:
            score += 40
        if cls and cls in {"WeChatMainWndForPC", "WeChatWnd"}:
            score += 20

        if proc and self.process_name and proc.lower() == self.process_name.lower():
            score += 40

        if title:
            for kw in self.title_keywords:
                if kw and kw in title:
                    score += 15
                    break

        return score

    def find_wechat_window(self) -> Optional[int]:
        """查找微信窗口句柄（多策略兜底）"""
        # 0) 复用已缓存句柄
        if self._is_window_valid(self._hwnd or 0):
            return self._hwnd

        # 1) 类名直找
        class_candidates = [self.window_class, "WeChatMainWndForPC", "WeChatWnd"]
        for cls in [c for c in class_candidates if c]:
            hwnd = int(self.user32.FindWindowW(cls, None) or 0)
            if hwnd:
                self._hwnd = hwnd
                logger.debug(f"[WINDOW] FindWindowW 命中: class={cls}, hwnd={hwnd}")
                return hwnd

        # 2) 枚举所有顶层窗口：按进程名/标题/类名综合匹配
        best_hwnd = 0
        best_score = -1
        for hwnd in self._enum_top_level_windows():
            if not self._is_window_valid(hwnd):
                continue
            score = self._score_candidate(hwnd)
            if score > best_score:
                best_score = score
                best_hwnd = hwnd

        # 经验阈值：避免误命中其它窗口
        if best_hwnd and best_score >= 40:
            cls = self._get_class_name(best_hwnd)
            title = self._get_window_text(best_hwnd)
            proc = self._get_process_name(best_hwnd)
            self._hwnd = best_hwnd
            logger.debug(
                f"[WINDOW] EnumWindows 命中: hwnd={best_hwnd}, score={best_score}, "
                f"class={cls}, proc={proc}, title={title}"
            )
            return best_hwnd

        logger.warning(
            f"未找到微信窗口（window_class={self.window_class}, process_name={self.process_name}）"
        )
        return None
    
    def is_wechat_running(self) -> bool:
        """检查微信是否运行"""
        hwnd = self.find_wechat_window()
        return hwnd is not None and hwnd != 0
    
    def get_client_rect(self, hwnd: int = None) -> Optional[WindowRect]:
        """
        获取窗口客户区矩形（窗口内部，不含标题栏和边框）
        
        Returns:
            WindowRect: 客户区屏幕坐标和尺寸
        """
        if hwnd is None:
            hwnd = self._hwnd or self.find_wechat_window()
        
        if not hwnd:
            return None
        
        # 定义 RECT 结构
        class RECT(ctypes.Structure):
            _fields_ = [
                ("left", wintypes.LONG),
                ("top", wintypes.LONG),
                ("right", wintypes.LONG),
                ("bottom", wintypes.LONG),
            ]
        
        class POINT(ctypes.Structure):
            _fields_ = [
                ("x", wintypes.LONG),
                ("y", wintypes.LONG),
            ]
        
        # 获取客户区大小
        client_rect = RECT()
        if not self.user32.GetClientRect(hwnd, ctypes.byref(client_rect)):
            logger.error("获取客户区大小失败")
            return None
        
        # 将客户区坐标转换为屏幕坐标
        point = POINT(0, 0)
        if not self.user32.ClientToScreen(hwnd, ctypes.byref(point)):
            logger.error("坐标转换失败")
            return None
        
        width = client_rect.right - client_rect.left
        height = client_rect.bottom - client_rect.top
        
        result = WindowRect(
            left=point.x,
            top=point.y,
            width=width,
            height=height
        )
        
        logger.debug(f"客户区: {result}")
        return result
    
    def get_window_rect(self, hwnd: int = None) -> Optional[WindowRect]:
        """
        获取窗口矩形（包含标题栏和边框）
        """
        if hwnd is None:
            hwnd = self._hwnd or self.find_wechat_window()
        
        if not hwnd:
            return None
        
        class RECT(ctypes.Structure):
            _fields_ = [
                ("left", wintypes.LONG),
                ("top", wintypes.LONG),
                ("right", wintypes.LONG),
                ("bottom", wintypes.LONG),
            ]
        
        rect = RECT()
        
        # 使用 DwmGetWindowAttribute 获取更准确的窗口边界
        DWMWA_EXTENDED_FRAME_BOUNDS = 9
        result = self.dwmapi.DwmGetWindowAttribute(
            hwnd,
            DWMWA_EXTENDED_FRAME_BOUNDS,
            ctypes.byref(rect),
            ctypes.sizeof(rect)
        )
        
        if result != 0:
            # fallback 到 GetWindowRect
            if not self.user32.GetWindowRect(hwnd, ctypes.byref(rect)):
                logger.error("获取窗口矩形失败")
                return None
        
        return WindowRect(
            left=rect.left,
            top=rect.top,
            width=rect.right - rect.left,
            height=rect.bottom - rect.top
        )
    
    def ensure_window_visible(self, hwnd: int = None) -> bool:
        """确保窗口可见（不最小化）"""
        if hwnd is None:
            hwnd = self._hwnd or self.find_wechat_window()
        
        if not hwnd:
            return False
        
        # 检查窗口是否最小化
        if self.user32.IsIconic(hwnd):
            logger.info("微信窗口已最小化，正在恢复...")
            self.user32.ShowWindow(hwnd, SW_RESTORE)
            import time
            time.sleep(0.3)  # 等待窗口恢复
        
        return True
    
    def ensure_wechat_foreground(self) -> Tuple[bool, Optional[str]]:
        """
        确保微信窗口存在且处于前台（激活状态）
        
        流程：
        1. 查找微信窗口句柄
        2. 若最小化则恢复
        3. 使用 AttachThreadInput + SetForegroundWindow 强制激活
        4. 可选：临时置顶再取消，确保在最上层
        
        Returns:
            Tuple[bool, Optional[str]]: (成功与否, 错误信息)
        """
        import time
        
        logger.debug("[WINDOW] 开始确保微信窗口在前台...")
        
        # 1. 查找窗口
        hwnd = self.find_wechat_window()
        if not hwnd:
            logger.warning("[WINDOW] 未找到微信窗口")
            return False, "未找到微信窗口，请先打开并登录微信"
        
        logger.debug(f"[WINDOW] 找到微信窗口句柄: {hwnd}")
        
        # 2. 恢复最小化
        if self.user32.IsIconic(hwnd):
            logger.info("[WINDOW] 微信窗口已最小化，正在恢复...")
            self.user32.ShowWindow(hwnd, SW_RESTORE)
            time.sleep(0.3)
        
        # 3. 获取当前前台窗口的线程 ID 和目标窗口的线程 ID
        foreground_hwnd = self.user32.GetForegroundWindow()
        foreground_thread_id = self.user32.GetWindowThreadProcessId(foreground_hwnd, None)
        target_thread_id = self.user32.GetWindowThreadProcessId(hwnd, None)
        current_thread_id = ctypes.windll.kernel32.GetCurrentThreadId()
        
        attached = False
        try:
            # 4. 如果前台窗口线程和目标窗口线程不同，需要 AttachThreadInput
            if foreground_thread_id != target_thread_id:
                # 先把当前线程附加到前台线程
                if foreground_thread_id != current_thread_id:
                    self.user32.AttachThreadInput(current_thread_id, foreground_thread_id, True)
                # 再把当前线程附加到目标线程
                if target_thread_id != current_thread_id:
                    self.user32.AttachThreadInput(current_thread_id, target_thread_id, True)
                attached = True
            
            # 5. 激活窗口
            self.user32.ShowWindow(hwnd, SW_SHOW)
            self.user32.BringWindowToTop(hwnd)
            result = self.user32.SetForegroundWindow(hwnd)
            
            if not result:
                # 尝试使用临时置顶技巧
                logger.debug("SetForegroundWindow 返回 0，尝试临时置顶...")
                self.user32.SetWindowPos(
                    hwnd, HWND_TOPMOST,
                    0, 0, 0, 0,
                    SWP_NOMOVE | SWP_NOSIZE | SWP_SHOWWINDOW
                )
                time.sleep(0.05)
                self.user32.SetWindowPos(
                    hwnd, HWND_NOTOPMOST,
                    0, 0, 0, 0,
                    SWP_NOMOVE | SWP_NOSIZE | SWP_SHOWWINDOW
                )
                self.user32.SetForegroundWindow(hwnd)
            
            # 6. 设置焦点
            self.user32.SetFocus(hwnd)
            
            # 等待窗口完成激活
            time.sleep(0.1)
            
            # 验证是否成功
            new_foreground = self.user32.GetForegroundWindow()
            if new_foreground == hwnd:
                logger.info("微信窗口已切换到前台")
                return True, None
            else:
                # 即使没有完全获得前台，窗口可能已经可见且在顶层，仍然可以操作
                logger.warning("微信窗口可能未完全获得前台焦点，但尝试继续")
                return True, None
                
        except Exception as e:
            logger.exception(f"切换微信窗口到前台失败: {e}")
            return False, f"切换微信窗口到前台失败: {e}"
            
        finally:
            # 7. 解除 AttachThreadInput
            if attached:
                if foreground_thread_id != current_thread_id:
                    self.user32.AttachThreadInput(current_thread_id, foreground_thread_id, False)
                if target_thread_id != current_thread_id:
                    self.user32.AttachThreadInput(current_thread_id, target_thread_id, False)
    
    def get_primary_screen_rect(self) -> WindowRect:
        """
        获取主显示器（Primary Monitor）的矩形区域
        
        使用 Win32 GetSystemMetrics 获取主屏宽高，
        主屏左上角固定为 (0, 0)。
        
        Returns:
            WindowRect: 主屏矩形 (left=0, top=0, width, height)
        """
        width = self.user32.GetSystemMetrics(SM_CXSCREEN)
        height = self.user32.GetSystemMetrics(SM_CYSCREEN)
        result = WindowRect(left=0, top=0, width=width, height=height)
        logger.debug(f"主屏尺寸: {result}")
        return result
    
    def capture_primary_screen(self) -> Optional[Tuple[bytes, WindowRect]]:
        """
        截取主显示器整个屏幕
        
        Returns:
            Tuple[bytes, WindowRect]: (PNG 图片字节, 屏幕元数据) 或 None
        """
        if not HAS_MSS:
            logger.error("mss 库未安装，无法截图")
            return None
        
        # 获取主屏矩形
        rect = self.get_primary_screen_rect()
        
        # 验证尺寸
        if rect.width <= 0 or rect.height <= 0:
            logger.error(f"主屏尺寸无效: {rect}")
            return None
        
        # 使用 mss 截取主屏
        try:
            with mss.mss() as sct:
                monitor = {
                    "left": rect.left,
                    "top": rect.top,
                    "width": rect.width,
                    "height": rect.height,
                }
                
                screenshot = sct.grab(monitor)
                
                # 转换为 PNG 字节
                if HAS_PIL:
                    img = Image.frombytes("RGB", screenshot.size, screenshot.bgra, "raw", "BGRX")
                    buffer = BytesIO()
                    img.save(buffer, format="PNG", optimize=True)
                    png_bytes = buffer.getvalue()
                else:
                    # 使用 mss 内置的 PNG 转换
                    png_bytes = mss.tools.to_png(screenshot.rgb, screenshot.size)
                
                logger.info(f"主屏截图成功: {rect.width}x{rect.height}, {len(png_bytes)} bytes")
                return png_bytes, rect
                
        except Exception as e:
            logger.exception(f"主屏截图失败: {e}")
            return None
    
    def capture_client_area(self) -> Optional[Tuple[bytes, WindowRect]]:
        """
        截取微信窗口客户区（内部内容）
        
        Returns:
            Tuple[bytes, WindowRect]: (PNG 图片字节, 窗口元数据) 或 None
        """
        if not HAS_MSS:
            logger.error("mss 库未安装，无法截图")
            return None
        
        hwnd = self.find_wechat_window()
        if not hwnd:
            logger.error("未找到微信窗口")
            return None
        
        # 确保窗口可见
        self.ensure_window_visible(hwnd)
        
        # 获取客户区矩形
        rect = self.get_client_rect(hwnd)
        if not rect:
            logger.error("无法获取客户区矩形")
            return None
        
        # 验证尺寸
        if rect.width <= 0 or rect.height <= 0:
            logger.error(f"客户区尺寸无效: {rect}")
            return None
        
        # 使用 mss 截取指定区域
        try:
            with mss.mss() as sct:
                monitor = {
                    "left": rect.left,
                    "top": rect.top,
                    "width": rect.width,
                    "height": rect.height,
                }
                
                screenshot = sct.grab(monitor)
                
                # 转换为 PNG 字节
                if HAS_PIL:
                    img = Image.frombytes("RGB", screenshot.size, screenshot.bgra, "raw", "BGRX")
                    buffer = BytesIO()
                    img.save(buffer, format="PNG", optimize=True)
                    png_bytes = buffer.getvalue()
                else:
                    # 使用 mss 内置的 PNG 转换
                    png_bytes = mss.tools.to_png(screenshot.rgb, screenshot.size)
                
                logger.info(f"截图成功: {rect.width}x{rect.height}, {len(png_bytes)} bytes")
                return png_bytes, rect
                
        except Exception as e:
            logger.exception(f"截图失败: {e}")
            return None

    def capture_to_base64(self, use_primary_screen: bool = True) -> Optional[Tuple[str, dict]]:
        """
        截取屏幕并返回 base64 编码
        
        Args:
            use_primary_screen: 是否截取主屏整屏（默认 True）。
                               设为 False 时截取微信窗口客户区。
        
        Returns:
            Tuple[str, dict]: (base64 编码的 PNG, 窗口/屏幕元数据) 或 None
        """
        if use_primary_screen:
            result = self.capture_primary_screen()
        else:
            result = self.capture_client_area()
        
        if not result:
            return None
        
        png_bytes, rect = result
        base64_str = base64.b64encode(png_bytes).decode("utf-8")
        
        return base64_str, rect.to_dict()


# 测试代码
if __name__ == "__main__":
    import sys
    
    capture = WeChatWindowCapture()
    
    # 测试主屏截图（默认模式）
    print("测试主屏整屏截图...")
    result = capture.capture_to_base64(use_primary_screen=True)
    if result:
        base64_str, meta = result
        print(f"主屏截图成功!")
        print(f"屏幕信息: {meta}")
        print(f"Base64 长度: {len(base64_str)}")
    else:
        print("主屏截图失败")
    
    # 测试微信窗口截图（需要微信运行）
    if capture.is_wechat_running():
        print("\n微信已运行，测试窗口截图...")
        result = capture.capture_to_base64(use_primary_screen=False)
        if result:
            base64_str, meta = result
            print(f"窗口截图成功!")
            print(f"窗口信息: {meta}")
            print(f"Base64 长度: {len(base64_str)}")
        else:
            print("窗口截图失败")
    else:
        print("\n微信未运行，跳过窗口截图测试")
    
    # 如需本地落盘调试，请在 Server 侧查看 logs/screenshots/ 目录

