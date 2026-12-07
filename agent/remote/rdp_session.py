"""
RDP 会话生命周期管理（Windows 原生 mstsc.exe）
- 生成标准化 .rdp 配置文件（窗口模式、1:1 不缩放、关闭冗余特效）
- 通过 cmdkey 写入临时凭据（避免明文密码落盘）
- 支持挂接已有 mstsc 窗口（attach_existing）或拉起新会话（launch）
- 自动按目标客户区尺寸摆放窗口位置（SetWindowPos）
"""
from __future__ import annotations

import ctypes
import logging
import os
import subprocess
import time
from ctypes import wintypes
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Tuple

from agent.remote.viewport import RdpViewport, Rect, get_window_client_rect

logger = logging.getLogger(__name__)

MSTSC_CLASS = "TscShellContainerClass"
SW_RESTORE = 9
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010


@dataclass
class RdpWindowInfo:
    hwnd: int
    pid: int
    title: str
    class_name: str
    visible: bool
    minimized: bool
    client_rect: Optional[Rect]


def find_rdp_windows(
    title_substr: str = "",
    pid: Optional[int] = None,
    include_minimized: bool = True,
) -> List[RdpWindowInfo]:
    """枚举当前桌面上的 mstsc 远程桌面窗口。"""
    u32 = ctypes.windll.user32
    found: List[RdpWindowInfo] = []
    needle = title_substr.lower()

    def _callback(hwnd, _):
        cls_buf = ctypes.create_unicode_buffer(256)
        u32.GetClassNameW(hwnd, cls_buf, 256)
        cls_name = cls_buf.value
        if MSTSC_CLASS not in cls_name:
            return True

        visible = bool(u32.IsWindowVisible(hwnd))
        minimized = bool(u32.IsIconic(hwnd))
        if not visible and not (include_minimized and minimized):
            return True

        win_pid = wintypes.DWORD(0)
        u32.GetWindowThreadProcessId(hwnd, ctypes.byref(win_pid))
        if pid is not None and win_pid.value != pid:
            return True

        length = u32.GetWindowTextLengthW(hwnd)
        title_buf = ctypes.create_unicode_buffer(length + 1)
        if length > 0:
            u32.GetWindowTextW(hwnd, title_buf, length + 1)
        title = title_buf.value

        if needle and needle not in title.lower():
            return True

        found.append(
            RdpWindowInfo(
                hwnd=int(hwnd),
                pid=int(win_pid.value),
                title=title,
                class_name=cls_name,
                visible=visible,
                minimized=minimized,
                client_rect=get_window_client_rect(int(hwnd)),
            )
        )
        return True

    WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
    u32.EnumWindows(WNDENUMPROC(_callback), 0)
    return found


def build_rdp_file_content(
    host: str,
    username: str = "Administrator",
    width: int = 1280,
    height: int = 720,
    smart_sizing: bool = False,
    keyboard_hook: int = 1,
    audio_mode: int = 2,
    auto_reconnect: bool = True,
) -> str:
    """生成标准化 .rdp 文件内容（UTF-8 / CRLF）。"""
    lines = [
        f"full address:s:{host}",
        f"username:s:{username}",
        "screen mode id:i:1",  # 1 = 窗口模式
        "use multimon:i:0",
        f"desktopwidth:i:{int(width)}",
        f"desktopheight:i:{int(height)}",
        "session bpp:i:32",
        f"smart sizing:i:{1 if smart_sizing else 0}",
        "compression:i:1",
        f"keyboardhook:i:{int(keyboard_hook)}",
        f"audiomode:i:{int(audio_mode)}",  # 2 = 不播放远端音频
        "audiocapturemode:i:0",
        "disable wallpaper:i:1",
        "allow font smoothing:i:1",
        "allow desktop composition:i:0",
        "disable full window drag:i:1",
        "disable menu anims:i:1",
        "disable themes:i:0",
        "disable cursor setting:i:0",
        "bitmapcachepersistenable:i:1",
        f"autoreconnection enabled:i:{1 if auto_reconnect else 0}",
        "authentication level:i:2",
        "prompt for credentials:i:0",
        "negotiate security layer:i:1",
        "redirectclipboard:i:1",
        "redirectprinters:i:0",
        "redirectcomports:i:0",
        "redirectsmartcards:i:0",
    ]
    return "\r\n".join(lines) + "\r\n"


def register_rdp_credential(host: str, username: str, password: str) -> bool:
    """通过 Windows cmdkey 注册 TERMSRV 凭据，避免把密码写入 .rdp 文件。"""
    target_host = host.split(":")[0].strip()
    if not target_host or not username or not password:
        return False
    cmd = [
        "cmdkey",
        f"/generic:TERMSRV/{target_host}",
        f"/user:{username}",
        f"/pass:{password}",
    ]
    try:
        res = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        if res.returncode != 0:
            logger.warning(f"cmdkey failed for {target_host}: rc={res.returncode}")
            return False
        logger.info(f"Registered Windows RDP credential for TERMSRV/{target_host}")
        return True
    except Exception as e:
        logger.warning(f"cmdkey error for {target_host}: {e}")
        return False


class RdpSession:
    """管理单个 mstsc.exe 远程会话及其对应的 RdpViewport。"""

    def __init__(
        self,
        session_id: str,
        host: str,
        username: str = "Administrator",
        password_env: str = "",
        remote_width: int = 1280,
        remote_height: int = 720,
        local_x: Optional[int] = None,
        local_y: Optional[int] = None,
        window_title_hint: str = "",
        rdp_dir: str | Path = "runs/rdp_profiles",
        auto_reconnect: bool = True,
        max_reconnect_attempts: int = 5,
    ):
        self.session_id = session_id
        self.host = host
        self.username = username
        self.password_env = password_env
        self.remote_width = remote_width
        self.remote_height = remote_height
        self.local_x = local_x
        self.local_y = local_y
        self.window_title_hint = window_title_hint or host.split(":")[0]
        self.rdp_dir = Path(rdp_dir)
        self.auto_reconnect = auto_reconnect
        self.max_reconnect_attempts = max_reconnect_attempts

        self.process: Optional[subprocess.Popen] = None
        self.hwnd: Optional[int] = None
        self.pid: Optional[int] = None
        self.reconnect_count: int = 0

        self.viewport = RdpViewport(
            session_id=session_id,
            remote_width=remote_width,
            remote_height=remote_height,
        )

    def attach_existing(self) -> bool:
        """尝试绑定已经手动打开的 mstsc 窗口（不中断现有会话）。"""
        wins = find_rdp_windows(title_substr=self.window_title_hint, include_minimized=True)
        if not wins:
            return False
        win = wins[0]
        self.hwnd = win.hwnd
        self.pid = win.pid
        if win.minimized:
            self.restore_if_minimized()
        self.viewport.set_hwnd(self.hwnd)
        logger.info(
            f"[{self.session_id}] Attached to existing RDP window hwnd={self.hwnd} "
            f"title='{win.title}' rect={self.viewport.client_rect}"
        )
        return True

    def launch(
        self,
        password: Optional[str] = None,
        timeout_sec: float = 20.0,
        attach_first: bool = True,
    ) -> bool:
        """
        确保 RDP 会话已就绪：
        - attach_first=True 时优先挂接已存在的 mstsc 窗口
        - 否则生成标准 .rdp 文件并拉起 mstsc.exe
        """
        if attach_first and self.attach_existing():
            if self.local_x is not None and self.local_y is not None:
                self.apply_layout(self.local_x, self.local_y)
            return True

        resolved_pw = password
        if not resolved_pw and self.password_env:
            resolved_pw = os.environ.get(self.password_env, "")
        if resolved_pw:
            register_rdp_credential(self.host, self.username, resolved_pw)

        self.rdp_dir.mkdir(parents=True, exist_ok=True)
        rdp_path = self.rdp_dir / f"{self.session_id}.rdp"
        content = build_rdp_file_content(
            host=self.host,
            username=self.username,
            width=self.remote_width,
            height=self.remote_height,
            auto_reconnect=self.auto_reconnect,
        )
        rdp_path.write_text(content, encoding="utf-8")

        logger.info(f"[{self.session_id}] Launching mstsc -> {self.host} ({rdp_path})")
        self.process = subprocess.Popen(["mstsc.exe", str(rdp_path)])
        self.pid = self.process.pid

        deadline = time.monotonic() + timeout_sec
        while time.monotonic() < deadline:
            # 优先按 PID 匹配；若 mstsc 派生/复用窗口则回退按标题匹配
            wins = find_rdp_windows(pid=self.pid, include_minimized=True)
            if not wins:
                wins = find_rdp_windows(title_substr=self.window_title_hint, include_minimized=True)
            if wins:
                win = wins[0]
                self.hwnd = win.hwnd
                self.pid = win.pid
                self.restore_if_minimized()
                if self.local_x is not None and self.local_y is not None:
                    self.apply_layout(self.local_x, self.local_y)
                self.viewport.set_hwnd(self.hwnd)
                if self.viewport.client_rect is not None:
                    logger.info(
                        f"[{self.session_id}] RDP ready hwnd={self.hwnd} "
                        f"client_rect={self.viewport.client_rect}"
                    )
                    return True
            time.sleep(0.3)

        logger.error(f"[{self.session_id}] Timed out waiting for mstsc window ({timeout_sec}s)")
        return False

    def apply_layout(self, x: int, y: int) -> bool:
        """按目标客户区宽高摆放 mstsc 窗口到 (x, y)，确保 1:1 像素显示。"""
        if not self.hwnd or not self.is_alive():
            return False
        u32 = ctypes.windll.user32
        win_rect = wintypes.RECT()
        cli_rect = wintypes.RECT()
        if not u32.GetWindowRect(self.hwnd, ctypes.byref(win_rect)):
            return False
        if not u32.GetClientRect(self.hwnd, ctypes.byref(cli_rect)):
            return False

        # 计算非客户区（标题栏 + 边框）开销，反推出需要设置的外框尺寸
        border_w = (win_rect.right - win_rect.left) - cli_rect.right
        border_h = (win_rect.bottom - win_rect.top) - cli_rect.bottom
        target_outer_w = self.remote_width + max(0, border_w)
        target_outer_h = self.remote_height + max(0, border_h)

        ok = bool(
            u32.SetWindowPos(
                self.hwnd,
                0,
                int(x),
                int(y),
                int(target_outer_w),
                int(target_outer_h),
                SWP_NOZORDER | SWP_NOACTIVATE,
            )
        )
        self.viewport.refresh()
        logger.debug(
            f"[{self.session_id}] Layout -> ({x},{y}) outer={target_outer_w}x{target_outer_h} "
            f"client={self.viewport.client_rect}"
        )
        return ok

    def is_alive(self) -> bool:
        if not self.hwnd:
            return False
        return bool(ctypes.windll.user32.IsWindow(self.hwnd))

    def is_minimized(self) -> bool:
        if not self.hwnd or not self.is_alive():
            return False
        return bool(ctypes.windll.user32.IsIconic(self.hwnd))

    def restore_if_minimized(self) -> bool:
        if not self.hwnd or not self.is_alive():
            return False
        if self.is_minimized():
            ctypes.windll.user32.ShowWindow(self.hwnd, SW_RESTORE)
            time.sleep(0.15)
            self.viewport.refresh()
            logger.info(f"[{self.session_id}] Restored minimized RDP window hwnd={self.hwnd}")
            return True
        return False

    def reconnect(self, password: Optional[str] = None) -> bool:
        if self.reconnect_count >= self.max_reconnect_attempts:
            logger.error(
                f"[{self.session_id}] Exceeded max_reconnect_attempts={self.max_reconnect_attempts}"
            )
            return False
        self.reconnect_count += 1
        logger.warning(
            f"[{self.session_id}] Reconnecting ({self.reconnect_count}/{self.max_reconnect_attempts})"
        )
        self.close()
        ok = self.launch(password=password, attach_first=False)
        if ok:
            self.reconnect_count = 0
        return ok

    def close(self):
        if self.process is not None and self.process.poll() is None:
            try:
                self.process.terminate()
                self.process.wait(timeout=3)
            except Exception:
                pass
        self.process = None
        self.hwnd = None
        self.pid = None
