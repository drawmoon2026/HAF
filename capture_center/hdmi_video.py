"""FFmpeg DirectShow HDMI video capture with latest-frame delivery."""

from __future__ import annotations

import re
import subprocess
import threading
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Final

_WATCHDOG_POLL_SEC: Final[float] = 0.25
_FRAME_TIMEOUT_SEC: Final[float] = 5.0
_MAX_RESTART_FAILURES: Final[int] = 4


@dataclass(frozen=True)
class HdmiRawFrame:
    """Single full NV12 frame read from the FFmpeg DirectShow pipe."""

    sequence: int
    received_ns: int
    nv12: bytes


def list_dshow_video_devices(ffmpeg_path: Path) -> list[tuple[str, str]]:
    """Enumerate DirectShow video capture devices and their unique alternative IDs."""
    result = subprocess.run(
        [str(ffmpeg_path), "-hide_banner", "-list_devices", "true", "-f", "dshow", "-i", "dummy"],
        capture_output=True,
        timeout=10,
        check=False,
    )
    devices: list[tuple[str, str]] = []
    current_name: str | None = None
    diagnostic = result.stderr.decode("utf-8", errors="replace")
    for line in diagnostic.splitlines():
        entry = re.search(r'"(.*)" \((video|audio|none)\)', line)
        if entry:
            current_name = entry[1] if entry[2] == "video" else None
        alternative = re.search(r'Alternative name "(.*)"', line)
        if current_name and alternative:
            devices.append((current_name, alternative[1]))
            current_name = None
    if not devices and "DirectShow video devices" not in diagnostic:
        raise RuntimeError(diagnostic.strip())
    return devices


class HdmiVideoCapture:
    """Manage a single FFmpeg DirectShow NV12 capture subprocess with capacity-1 latest frame buffering."""

    def __init__(
        self,
        ffmpeg: Path | str,
        device: str,
        width: int = 1920,
        height: int = 1080,
        fps: int = 60,
    ) -> None:
        if min(width, height, fps) <= 0 or width % 2 or height % 2:
            raise ValueError("NV12 requires positive even dimensions and positive FPS")
        self.width = width
        self.height = height
        self._frame_bytes = width * height * 3 // 2
        self._command = [
            str(ffmpeg),
            "-hide_banner",
            "-nostdin",
            "-nostats",
            "-f",
            "dshow",
            "-video_size",
            f"{width}x{height}",
            "-framerate",
            str(fps),
            "-vcodec",
            "mjpeg",
            "-i",
            f"video={device}",
            "-map",
            "0:v:0",
            "-fps_mode",
            "passthrough",
            "-vf",
            "scale=out_range=tv",
            "-c:v",
            "rawvideo",
            "-pix_fmt",
            "nv12",
            "-color_range",
            "tv",
            "-threads:v",
            "1",
            "-f",
            "rawvideo",
            "pipe:1",
        ]
        self._stopped = threading.Event()
        self._condition = threading.Condition()
        self._frame: HdmiRawFrame | None = None
        self._process: subprocess.Popen[bytes] | None = None
        self._sequence = 0
        self._last_frame_at = 0.0
        self.errors: deque[str] = deque(maxlen=20)
        self._reader = threading.Thread(target=self._run, name="hdmi-video-reader", daemon=True)
        self._watchdog = threading.Thread(target=self._watch, name="hdmi-video-watchdog", daemon=True)

    def start(self, *, first_frame_timeout: float = 5.0) -> HdmiVideoCapture:
        if not self._reader.is_alive():
            self._reader.start()
        if not self._watchdog.is_alive():
            self._watchdog.start()
        if first_frame_timeout > 0 and self.get_frame(timeout=first_frame_timeout) is None:
            last_err = self.errors[-1] if self.errors else "Timed out waiting for first HDMI video frame"
            self.close()
            raise RuntimeError(last_err)
        return self

    def close(self) -> None:
        self._stopped.set()
        with self._condition:
            self._kill()
            self._condition.notify_all()
        if self._reader.is_alive():
            self._reader.join(timeout=5)
        if self._watchdog.is_alive():
            self._watchdog.join(timeout=1)

    def diagnostics(self) -> dict[str, str | int]:
        return {
            "sequence": self._sequence,
            "last_error": self.errors[-1] if self.errors else "",
        }

    def __enter__(self) -> HdmiVideoCapture:
        self._reader.start()
        self._watchdog.start()
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def _kill(self) -> None:
        if self._process is not None and self._process.poll() is None:
            self._process.kill()

    def _watch(self) -> None:
        while not self._stopped.wait(_WATCHDOG_POLL_SEC):
            with self._condition:
                if self._process and time.monotonic() - self._last_frame_at > _FRAME_TIMEOUT_SEC:
                    self.errors.append("FFmpeg frame timeout")
                    self._kill()

    def _drain_errors(self, stream: object) -> None:
        if stream is None:
            return
        for line in stream:  # type: ignore[attr-defined]
            self.errors.append(line.decode("utf-8", errors="replace").strip())

    def _run(self) -> None:
        failures = 0
        while failures < _MAX_RESTART_FAILURES:
            if self._stopped.is_set():
                return
            first_frame_at: float | None = None
            try:
                with self._condition:
                    if self._stopped.is_set():
                        return
                    process = subprocess.Popen(self._command, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                    self._process = process
                    self._last_frame_at = time.monotonic()
                with process:
                    stderr = threading.Thread(target=self._drain_errors, args=(process.stderr,), daemon=True)
                    stderr.start()
                    try:
                        assert process.stdout is not None
                        while not self._stopped.is_set():
                            raw = process.stdout.read(self._frame_bytes)
                            if len(raw) != self._frame_bytes:
                                break
                            with self._condition:
                                self._sequence += 1
                                self._last_frame_at = time.monotonic()
                                if first_frame_at is None:
                                    first_frame_at = self._last_frame_at
                                self._frame = HdmiRawFrame(self._sequence, time.monotonic_ns(), raw)
                                self._condition.notify_all()
                    finally:
                        with self._condition:
                            self._kill()
                            self._frame = None
                            self._process = None
                            self._condition.notify_all()
                        stderr.join(timeout=2)
            except OSError as error:
                self.errors.append(str(error))
            if first_frame_at is not None and self._last_frame_at - first_frame_at >= _FRAME_TIMEOUT_SEC:
                failures = 0
            failures += 1
            if self._stopped.wait(1):
                return

    def get_frame(self, *, after: int = 0, timeout: float = 0, max_age: float = 1) -> HdmiRawFrame | None:
        deadline = time.monotonic() + timeout
        with self._condition:
            while not self._stopped.is_set():
                frame = self._frame
                if frame and frame.sequence > after and time.monotonic_ns() - frame.received_ns <= max_age * 1e9:
                    return frame
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                self._condition.wait(remaining)
        return None
