"""
Action worker executed in a separate process.

Why: Some UI automation calls (pyautogui/ctypes) may hang and hold the GIL,
which can freeze the Agent's asyncio loop and prevent command_result from being sent.

This worker runs the actions and prints a single JSON line result to stdout.
Parent process can kill it on timeout and still respond to Server.
"""

from __future__ import annotations

import json
import sys


def _setup_dpi_awareness():
    """
    关键：action_worker 是独立子进程，必须在此处单独设置 DPI Awareness，
    否则高 DPI/缩放场景下 pyautogui 的坐标系可能与截图坐标系不一致。
    """
    if sys.platform != "win32":
        return
    try:
        import ctypes

        # 优先使用 Per-Monitor DPI Aware
        try:
            shcore = ctypes.windll.shcore
            shcore.SetProcessDpiAwareness(2)  # PROCESS_PER_MONITOR_DPI_AWARE
            return
        except Exception:
            pass

        # fallback：系统 DPI aware
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass
    except Exception:
        pass


def _main() -> int:
    try:
        _setup_dpi_awareness()
        
        # 关键修复：Windows 上 stdin 默认编码可能是 GBK，导致中文乱码
        # 必须以二进制模式读取并显式使用 UTF-8 解码
        if sys.platform == "win32":
            import msvcrt
            import os
            # 设置 stdin 为二进制模式
            msvcrt.setmode(sys.stdin.fileno(), os.O_BINARY)
            raw_bytes = sys.stdin.buffer.read()
            raw = raw_bytes.decode("utf-8")
        else:
            raw = sys.stdin.read()
        
        payload = json.loads(raw or "{}")
        window_offset = payload.get("window_offset") or [0, 0]
        window_meta = payload.get("window_meta") or {}
        actions = payload.get("actions") or []

        left = int(window_offset[0]) if len(window_offset) >= 1 else 0
        top = int(window_offset[1]) if len(window_offset) >= 2 else 0
        meta_scale = float(window_meta.get("scale") or 1.0)

        # Import inside subprocess only
        from agent.ui_actions import UIActionExecutor

        # scale 固定为 1.0：
        # 因为本进程已设置 DPI Awareness，截图和 pyautogui 坐标系都是物理像素，无需缩放。
        executor = UIActionExecutor(window_offset=(left, top), scale=meta_scale)
        result = executor.execute_actions(actions)

        sys.stdout.write(json.dumps(result, ensure_ascii=False))
        sys.stdout.flush()
        return 0
    except Exception as e:
        # Always return a machine-readable result
        err = {"success": False, "completed": 0, "total": 0, "errors": [{"index": 0, "action": "worker", "error": str(e)}]}
        try:
            sys.stdout.write(json.dumps(err, ensure_ascii=False))
            sys.stdout.flush()
        except Exception:
            pass
        return 1


if __name__ == "__main__":
    raise SystemExit(_main())


