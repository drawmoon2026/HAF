"""Deliver ordered mouse and keyboard input to the paired BLE HID host."""

from __future__ import annotations

import json
import math
import os
from pathlib import Path
import threading
import time
from typing import Any, Callable, Final, Sequence

from rdp_center.core.motion import MotionEngine

MAX_CURSOR_CORRECTION_PX: Final[int] = 64
BLE_SHORT_MOVE_DIRECT_PX: Final[float] = 12.0
BLE_SHORT_MOVE_MICRO_PX: Final[float] = 60.0
BLE_MICRO_PATH_STEPS: Final[tuple[float, ...]] = (0.4, 0.75, 1.0)
BLE_MICRO_PATH_DELAY_S: Final[float] = 0.012
BLE_LONG_PATH_MAX_STEPS: Final[int] = 18

BLE_HID_KEY_ALIASES: Final[dict[str, str]] = {
    "back_space": "backspace",
    "bksp": "backspace",
    "caps_lock": "capslock",
    "num_lock": "numlock",
    "scroll_lock": "scrolllock",
    "page_up": "pageup",
    "pgup": "pageup",
    "prior": "pageup",
    "page_down": "pagedown",
    "pgdn": "pagedown",
    "next": "pagedown",
    "print_screen": "printscreen",
    "prtsc": "printscreen",
    "sysrq": "printscreen",
    "lalt": "alt",
    "ralt": "alt",
    "lctrl": "ctrl",
    "rctrl": "ctrl",
    "lcontrol": "control",
    "rcontrol": "control",
    "lshift": "shift",
    "rshift": "shift",
    "lwin": "win",
    "rwin": "win",
    "super": "win",
    "super_l": "win",
    "super_r": "win",
}


def normalize_ble_hid_key(raw_key: str) -> str:
    """Normalize X11/RDP/Windows key tokens to AirHand's lowercase BLE HID key table."""
    token = str(raw_key or "").strip().lower()
    if not token:
        raise ValueError("Expected a non-empty key token")
    if "+" in token:
        return "+".join(normalize_ble_hid_key(part) for part in token.split("+") if part.strip())
    return BLE_HID_KEY_ALIASES.get(token, token)


class BleHidUnavailable(RuntimeError):
    """Raised when the BLE HID link, host encryption, or cursor feedback is unavailable."""

    def __init__(
        self,
        message: str,
        *,
        reason: str = "ble_disconnected",
        diagnostics: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.reason = str(reason or "ble_disconnected")
        self.diagnostics: dict[str, Any] = dict(diagnostics or {})


class CursorOutsideBounds(BleHidUnavailable):
    """Raised when the observed HDMI cursor does not land inside the requested HitBox."""

    def __init__(self, reason: str = "cursor_not_inside", servo: list[dict[str, Any]] | None = None) -> None:
        super().__init__(reason, reason=reason)
        self.servo = servo or []


class BleHidInputController:
    """Execute ordered coordinate/keyboard batches over BLE HID with visual cursor servo feedback."""

    def __init__(
        self,
        open_dongle: Callable[[], Any],
        host_address: str,
        desktop_wh: tuple[int, int],
        roi: Sequence[int] | None,
        find_cursor: Callable[..., tuple[int, int] | None],
        wait_for_cursor: Callable[[tuple[int, int]], tuple[int, int] | None],
        calibration_cache_path: Path | str | None = None,
    ) -> None:
        self.open_dongle = open_dongle
        self.host_address = host_address.casefold()
        self.desktop_wh = (int(desktop_wh[0]), int(desktop_wh[1]))
        self.roi = tuple(int(v) for v in roi) if roi is not None else None
        self.find_cursor = find_cursor
        self.wait_for_cursor = wait_for_cursor
        self.motion = MotionEngine()
        self.lock = threading.Lock()
        self._calibration_cache_path: Path | None = (
            Path(calibration_cache_path) if calibration_cache_path is not None else None
        )
        self._hid_cal_samples: list[tuple[tuple[int, int], tuple[int, int]]] = []
        self._last_command_xy: tuple[int, int] | None = None
        self._load_hid_samples()
        self.last_health: dict[str, Any] = {
            "connected": False,
            "coordinates": False,
            "reason": "Input status is being checked",
        }

    def configure_slot(self, *, roi: Sequence[int] | None) -> None:
        """Thread-safely update the active game slot ROI after :8800 calibration."""
        with self.lock:
            self.roi = tuple(int(v) for v in roi) if roi is not None else None

    def release_all(self) -> dict[str, Any]:
        """Best-effort release of any held BLE HID keys/buttons on emergency stop or manual takeover."""
        if not self.lock.acquire(timeout=0.5):
            return {"ok": False, "reason": "busy"}
        try:
            with self.open_dongle() as dongle:
                release_fn = getattr(dongle, "release_all", None)
                if callable(release_fn):
                    release_fn()
                return {"ok": True}
        except (OSError, RuntimeError, ValueError):
            return {"ok": False}
        finally:
            self.lock.release()

    def check_host(self, dongle: Any, *, require_encryption: bool = True) -> None:
        hosts = [host.address.casefold() for host in dongle.hosts() if host.connected]
        if hosts != [self.host_address] or (require_encryption and int(dongle.status().get("sec", 0)) < 2):
            raise BleHidUnavailable(
                "The configured BLE host is not connected and encrypted",
                reason="ble_disconnected",
            )

    def health(self) -> dict[str, Any]:
        if not self.lock.acquire(blocking=False):
            return dict(self.last_health)
        try:
            with self.open_dongle() as dongle:
                self.check_host(dongle)
                self.last_health = {"connected": True, "coordinates": self.find_cursor() is not None}
        except (OSError, RuntimeError, ValueError) as error:
            self.last_health = {"connected": False, "coordinates": False, "reason": str(error)}
        finally:
            self.lock.release()
        return dict(self.last_health)

    def execute(self, batch: Any) -> dict[str, Any]:
        if not 1 <= len(batch.actions) <= 16:
            raise ValueError("Expected 1 to 16 input actions")
        actions: list[tuple[Any, int]] = []
        index = 0
        while index < len(batch.actions):
            action = batch.actions[index]
            if action.type == "mouse_down":
                if index + 1 == len(batch.actions):
                    raise ValueError("Mouse press requires a matching release in the same batch")
                release = batch.actions[index + 1]
                if release.type != "mouse_up" or release.button != action.button:
                    raise ValueError("Mouse press requires a matching release in the same batch")
                actions.append(
                    (
                        action.model_copy(
                            update={
                                "type": "click_current",
                                "hold_ms": action.wait_ms,
                                "wait_ms": release.wait_ms,
                            }
                        ),
                        2,
                    )
                )
                index += 2
            else:
                actions.append((action, 1))
                index += 1

        supported = {
            "move",
            "hover",
            "click",
            "click_hitbox",
            "click_in_bounds",
            "click_current_if_inside",
            "drag",
            "key_press",
            "hotkey",
            "text",
            "scroll",
            "wait",
            "release_all",
        }
        pointer_actions = {"move", "hover", "click", "click_hitbox", "click_in_bounds", "click_current_if_inside", "drag"}
        for action, count in actions:
            if (action.type not in supported and count != 2) or not 0 <= action.wait_ms <= 2000:
                raise ValueError("Unsupported input action or delay")
            if action.type == "click_hitbox" or getattr(action, "hitbox", None) is not None:
                self._resolve_hitbox_desktop(action, batch.slot_id)
            if action.type in pointer_actions and not (
                action.type == "click_hitbox" and (action.x is None or action.y is None)
            ):
                self.target_xy(action, batch.slot_id)
            if action.type == "drag":
                self.target_xy(action, batch.slot_id, endpoint=True)
            elif action.type == "click_current_if_inside":
                left_px, top_px = self.target_xy(action, batch.slot_id)
                right_px, bottom_px = self.target_xy(
                    action,
                    batch.slot_id,
                    endpoint=True,
                    exclusive_upper=True,
                )
                if right_px <= left_px or bottom_px <= top_px:
                    raise ValueError("HitBox right/bottom must exceed left/top")
            if (action.type in pointer_actions or count == 2) and (
                action.button not in {"left", "right", "middle"} or not 0 <= action.hold_ms <= 2000
            ):
                raise ValueError("Invalid mouse button or hold")
            if action.type == "drag" and (action.button != "left" or not 0 < action.duration_ms <= 2000):
                raise ValueError("Invalid drag")
            if action.tolerance_px is not None and not 0 < action.tolerance_px <= 100:
                raise ValueError("Invalid cursor tolerance")
            if action.type in {"key_press", "hotkey"} and not (action.key or action.keys):
                raise ValueError("Expected a key")
            if action.type == "text" and (not action.text or len(action.text) > 128):
                raise ValueError("Expected 1 to 128 characters")
            if action.type == "scroll" and not 0 < abs(action.delta) <= 1200:
                raise ValueError("Invalid scroll delta")

        servo_reports: list[dict[str, Any]] = []
        executed = 0
        with self.lock, self.open_dongle() as dongle:
            previous_move_xy: tuple[int, int] | None = None
            for action, count in actions:
                self.check_host(dongle, require_encryption=executed == 0)
                try:
                    report = self.execute_action(dongle, action, batch.slot_id, previous_move_xy)
                except CursorOutsideBounds as outside:
                    combined_servo = [*servo_reports, *outside.servo]
                    return {
                        "ok": False,
                        "reason": outside.reason,
                        "executed": executed,
                        **({"servo": combined_servo} if combined_servo else {}),
                    }
                if action.type == "move":
                    if report is not None and "final_cmd_xy" in report:
                        left_px, top_px = self.roi[:2] if batch.slot_id and self.roi else (0, 0)
                        cmd_rel = report["final_cmd_xy"]
                        previous_move_xy = (int(left_px + cmd_rel[0]), int(top_px + cmd_rel[1]))
                    else:
                        previous_move_xy = self._predict_command_xy(self.target_xy(action, batch.slot_id))
                else:
                    previous_move_xy = None
                if report is not None:
                    servo_reports.append(report)
                executed += count
                time.sleep(action.wait_ms / 1000.0)
        return {"ok": True, "executed": executed, **({"servo": servo_reports} if servo_reports else {})}

    def target_xy(
        self,
        action: Any,
        slot_id: str | None,
        *,
        endpoint: bool = False,
        exclusive_upper: bool = False,
    ) -> tuple[int, int]:
        x_px, y_px = (action.end_x, action.end_y) if endpoint else (action.x, action.y)
        if x_px is None or y_px is None:
            raise ValueError("Coordinate input requires x/y")
        desktop_rect = (0, 0, *self.desktop_wh)
        left_px, top_px, width_px, height_px = (self.roi or desktop_rect) if slot_id else desktop_rect
        if action.coord_mode == "norm":
            scale_w = width_px if exclusive_upper else (width_px - 1)
            scale_h = height_px if exclusive_upper else (height_px - 1)
            x_px, y_px = x_px * scale_w, y_px * scale_h
        elif action.coord_mode != "pixel":
            raise ValueError("Invalid coordinate mode")
        max_x = width_px if exclusive_upper else (width_px - 1)
        max_y = height_px if exclusive_upper else (height_px - 1)
        if not (0 <= x_px <= max_x and 0 <= y_px <= max_y):
            raise ValueError("Coordinate outside the target")
        return round(left_px + x_px), round(top_px + y_px)

    def _resolve_hitbox_desktop(
        self,
        action: Any,
        slot_id: str | None,
    ) -> tuple[int, int, int, int] | None:
        raw = getattr(action, "hitbox", None)
        if raw is None:
            if action.type == "click_hitbox":
                raise ValueError("click_hitbox requires hitbox=[x, y, w, h]")
            return None
        if not isinstance(raw, (list, tuple)) or len(raw) != 4:
            raise ValueError("hitbox must be a 4-element [x, y, w, h] rectangle")
        hx, hy, hw, hh = (int(round(float(v))) for v in raw)
        if hw <= 0 or hh <= 0:
            raise ValueError("hitbox width and height must be positive")
        desktop_rect = (0, 0, *self.desktop_wh)
        left_px, top_px, width_px, height_px = (self.roi or desktop_rect) if slot_id else desktop_rect
        if hx < 0 or hy < 0 or hx + hw > width_px or hy + hh > height_px:
            raise ValueError("hitbox outside target bounds")
        return (left_px + hx, top_px + hy, left_px + hx + hw, top_px + hy + hh)

    def execute_action(
        self,
        dongle: Any,
        action: Any,
        slot_id: str | None,
        previous_move_xy: tuple[int, int] | None = None,
    ) -> dict[str, Any] | None:
        if action.type in {"click_current", "click_current_if_inside"}:
            if action.type == "click_current_if_inside":
                left_px, top_px = self.target_xy(action, slot_id)
                right_px, bottom_px = self.target_xy(
                    action,
                    slot_id,
                    endpoint=True,
                    exclusive_upper=True,
                )
                cursor_xy, previous_move_xy = self.confirm_rectangle(
                    dongle,
                    (left_px, top_px, right_px, bottom_px),
                    previous_move_xy,
                )
                hold_xy = previous_move_xy or self._predict_command_xy(cursor_xy)
            else:
                hold_xy = previous_move_xy or self._last_command_xy
                if hold_xy is None:
                    cursor_xy = self.find_cursor()
                    if cursor_xy is None:
                        raise BleHidUnavailable(
                            "No trustworthy cursor position in HDMI frame",
                            reason="cursor_not_found",
                        )
                    hold_xy = self._predict_command_xy(cursor_xy)
            dongle.hold(*self.to_fraction(hold_xy), round(action.hold_ms), button=action.button)
            return None
        if action.type == "mouse_down":
            hold_xy = previous_move_xy or self._last_command_xy
            if hold_xy is None:
                cursor_xy = self.find_cursor()
                if cursor_xy is not None:
                    hold_xy = self._predict_command_xy(cursor_xy)
            if hold_xy is not None:
                hold_ms = max(60, round(float(action.wait_ms or action.hold_ms or 110)))
                dongle.hold(*self.to_fraction(hold_xy), hold_ms, button=action.button)
            return None
        if action.type == "mouse_up":
            return None
        if action.type in {"move", "hover", "click", "click_hitbox", "click_in_bounds", "drag"}:
            return self.move_pointer(dongle, action, slot_id)
        if action.type in {"key_press", "hotkey"}:
            combo = (
                "+".join(normalize_ble_hid_key(k) for k in action.keys)
                if action.keys
                else normalize_ble_hid_key(action.key)
            )
            dongle.key(combo)
            return None
        if action.type == "text":
            dongle.type_text(action.text)
            return None
        if action.type == "scroll":
            dongle.wheel(int(math.copysign(max(1, round(abs(action.delta) / 120)), action.delta)))
            return None
        if action.type == "release_all":
            release_fn = getattr(dongle, "release_all", None)
            if callable(release_fn):
                release_fn()
            return None
        return None

    def confirm_rectangle(
        self,
        dongle: Any,
        bounds: tuple[int, int, int, int],
        command_xy: tuple[int, int] | None,
    ) -> tuple[tuple[int, int], tuple[int, int] | None]:
        left_px, top_px, right_px, bottom_px = bounds
        center_xy = ((left_px + right_px) // 2, (top_px + bottom_px) // 2)
        cursor_xy = self.wait_for_cursor(center_xy)
        previous_error_px: float = MAX_CURSOR_CORRECTION_PX + 1
        for attempt in range(3):
            if cursor_xy is None:
                break
            if left_px <= cursor_xy[0] < right_px and top_px <= cursor_xy[1] < bottom_px:
                return cursor_xy, command_xy
            error_px = math.dist(cursor_xy, center_xy)
            if command_xy is None or attempt == 2 or error_px >= previous_error_px:
                break
            adjusted_xy = self.correct_point(command_xy, center_xy, cursor_xy)
            if adjusted_xy == command_xy:
                break
            self.check_host(dongle, require_encryption=False)
            prev_command_xy = command_xy
            command_xy = adjusted_xy
            self.send_path(dongle, prev_command_xy, command_xy)
            cursor_xy = self.wait_for_cursor(center_xy)
            previous_error_px = error_px
        raise CursorOutsideBounds()

    def correct_point(
        self,
        command_xy: tuple[int, int],
        target_xy: tuple[int, int],
        cursor_xy: tuple[int, int],
    ) -> tuple[int, int]:
        return (
            max(0, min(self.desktop_wh[0] - 1, command_xy[0] + target_xy[0] - cursor_xy[0])),
            max(0, min(self.desktop_wh[1] - 1, command_xy[1] + target_xy[1] - cursor_xy[1])),
        )

    def to_fraction(self, desktop_xy: tuple[int, int]) -> tuple[float, float]:
        return (
            max(0.0, min(1.0, desktop_xy[0] / (self.desktop_wh[0] - 1))),
            max(0.0, min(1.0, desktop_xy[1] / (self.desktop_wh[1] - 1))),
        )

    def _load_hid_samples(self) -> None:
        """Load persisted (command_xy, cursor_xy) samples for this BLE host if cache exists and matches desktop_wh."""
        if self._calibration_cache_path is None or not self._calibration_cache_path.is_file():
            return
        try:
            payload = json.loads(self._calibration_cache_path.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            return
        if not isinstance(payload, dict):
            return
        hosts = payload.get("hosts")
        if not isinstance(hosts, dict):
            return
        entry = hosts.get(self.host_address)
        if entry is None:
            for key, value in hosts.items():
                if isinstance(key, str) and key.casefold() == self.host_address:
                    entry = value
                    break
        if not isinstance(entry, dict):
            return
        cached_wh = entry.get("desktop_wh")
        if not isinstance(cached_wh, list) or len(cached_wh) != 2:
            return
        try:
            if (int(cached_wh[0]), int(cached_wh[1])) != self.desktop_wh:
                return
        except (TypeError, ValueError):
            return
        raw_samples = entry.get("samples")
        if not isinstance(raw_samples, list):
            return
        max_w, max_h = self.desktop_wh
        loaded: list[tuple[tuple[int, int], tuple[int, int]]] = []
        for item in raw_samples:
            if not isinstance(item, (list, tuple)) or len(item) != 2:
                continue
            cmd_raw, obs_raw = item
            if (
                not isinstance(cmd_raw, (list, tuple))
                or not isinstance(obs_raw, (list, tuple))
                or len(cmd_raw) != 2
                or len(obs_raw) != 2
            ):
                continue
            try:
                cx, cy = int(cmd_raw[0]), int(cmd_raw[1])
                ox, oy = int(obs_raw[0]), int(obs_raw[1])
            except (TypeError, ValueError):
                continue
            if not (0 <= cx < max_w and 0 <= cy < max_h and 0 <= ox < max_w and 0 <= oy < max_h):
                continue
            if abs(ox - cx) > 160 or abs(oy - cy) > 160:
                continue
            loaded.append(((cx, cy), (ox, oy)))
        if loaded:
            self._hid_cal_samples = loaded[-16:]

    def _save_hid_samples(self) -> None:
        """Atomically persist current host's HID calibration samples to calibration_cache_path."""
        if self._calibration_cache_path is None:
            return
        cache_path = self._calibration_cache_path
        data: dict[str, Any] = {"version": 1, "hosts": {}}
        if cache_path.is_file():
            try:
                existing = json.loads(cache_path.read_text(encoding="utf-8"))
                if isinstance(existing, dict) and isinstance(existing.get("hosts"), dict):
                    data = existing
            except (OSError, ValueError, TypeError):
                pass
        hosts = data.setdefault("hosts", {})
        hosts[self.host_address] = {
            "desktop_wh": [self.desktop_wh[0], self.desktop_wh[1]],
            "updated_at": round(time.time(), 3),
            "samples": [[[c[0], c[1]], [o[0], o[1]]] for c, o in self._hid_cal_samples],
        }
        tmp_path = cache_path.with_name(f"{cache_path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
        try:
            cache_path.parent.mkdir(parents=True, exist_ok=True)
            tmp_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(tmp_path, cache_path)
        except OSError:
            try:
                if tmp_path.exists():
                    tmp_path.unlink()
            except OSError:
                pass

    def _record_hid_sample(self, command_xy: tuple[int, int], cursor_xy: tuple[int, int]) -> None:
        """Record a verified (command_xy -> observed cursor_xy) pair for linear HID pre-compensation."""
        dx = cursor_xy[0] - command_xy[0]
        dy = cursor_xy[1] - command_xy[1]
        if abs(dx) > 160 or abs(dy) > 160:
            return
        bx, by = cursor_xy[0] // 48, cursor_xy[1] // 48
        self._hid_cal_samples = [
            pair for pair in self._hid_cal_samples
            if (pair[1][0] // 48, pair[1][1] // 48) != (bx, by)
        ]
        self._hid_cal_samples.append((command_xy, cursor_xy))
        if len(self._hid_cal_samples) > 16:
            self._hid_cal_samples = self._hid_cal_samples[-16:]
        self._save_hid_samples()

    @staticmethod
    def _fit_axis(samples: list[tuple[int, int]], target: int, limit: int) -> int:
        # samples: [(cmd, obs), ...]; fit cmd = a * obs + b
        if not samples:
            return target
        obs_vals = [float(o) for _, o in samples]
        cmd_vals = [float(c) for c, _ in samples]
        mean_o = sum(obs_vals) / len(obs_vals)
        mean_c = sum(cmd_vals) / len(cmd_vals)
        if len(samples) >= 3 and (max(obs_vals) - min(obs_vals)) >= 120.0:
            var_o = sum((o - mean_o) ** 2 for o in obs_vals)
            if var_o > 1.0:
                cov = sum((o - mean_o) * (c - mean_c) for o, c in zip(obs_vals, cmd_vals))
                slope = max(0.85, min(1.15, cov / var_o))
                intercept = mean_c - slope * mean_o
                pred = slope * float(target) + intercept
                if abs(pred - float(target)) <= 140.0:
                    return max(0, min(limit - 1, int(round(pred))))
        offset = max(-100.0, min(100.0, mean_c - mean_o))
        return max(0, min(limit - 1, int(round(float(target) + offset))))

    def _predict_command_xy(self, target_xy: tuple[int, int]) -> tuple[int, int]:
        if not self._hid_cal_samples:
            return target_xy
        xs = [(c[0], o[0]) for c, o in self._hid_cal_samples]
        ys = [(c[1], o[1]) for c, o in self._hid_cal_samples]
        return (
            self._fit_axis(xs, target_xy[0], self.desktop_wh[0]),
            self._fit_axis(ys, target_xy[1], self.desktop_wh[1]),
        )

    def move_pointer(self, dongle: Any, action: Any, slot_id: str | None) -> dict[str, Any] | None:
        hitbox_bounds = self._resolve_hitbox_desktop(action, slot_id)
        prefetched_cursor = False
        start_xy: tuple[int, int] | None = None
        if action.type == "click_hitbox" and getattr(action, "prefer_inplace", False) and hitbox_bounds is not None:
            start_xy = self.find_cursor()
            prefetched_cursor = True
            if (
                start_xy is not None
                and hitbox_bounds[0] <= start_xy[0] < hitbox_bounds[2]
                and hitbox_bounds[1] <= start_xy[1] < hitbox_bounds[3]
            ):
                hold_xy = self._predict_command_xy(start_xy)
                self._last_command_xy = hold_xy
                if action.double:
                    dongle.tap(*self.to_fraction(hold_xy), button=action.button, count=2)
                else:
                    dongle.hold(*self.to_fraction(hold_xy), round(action.hold_ms), button=action.button)
                left_px, top_px = self.roi[:2] if slot_id and self.roi else (0, 0)
                return {
                    "converged": True,
                    "inplace": True,
                    "final_cmd_xy": [hold_xy[0] - left_px, hold_xy[1] - top_px],
                    "final_cursor_xy": [start_xy[0] - left_px, start_xy[1] - top_px],
                }
        if hitbox_bounds is not None and (action.x is None or action.y is None):
            target_xy = ((hitbox_bounds[0] + hitbox_bounds[2]) // 2, (hitbox_bounds[1] + hitbox_bounds[3]) // 2)
        else:
            target_xy = self.target_xy(action, slot_id)
        command_xy = self._predict_command_xy(target_xy)
        verify_cursor = bool(getattr(action, "verify_cursor", True))
        if not prefetched_cursor:
            start_xy = self.find_cursor()
        if start_xy is None:
            # 蓝牙指针为绝对坐标：若本会话从未观测到光标则严禁盲移；
            # 若已建立有效光标样本，仅偶发停在商会蓝色选中行短暂隐身，则直接绝对跳到目标再做落点视觉核验。
            # 若 click_hitbox 显式声明 verify_cursor=False（文本输入框青色 I-beam 场景），亦允许直达框心点击。
            if not self._hid_cal_samples and not (action.type == "click_hitbox" and not verify_cursor):
                raise BleHidUnavailable(
                    "No trustworthy cursor position in HDMI frame",
                    reason="cursor_not_found",
                )
            dongle.move(*self.to_fraction(command_xy))
        else:
            start_cmd_xy = self._predict_command_xy(start_xy)
            self.send_path(dongle, start_cmd_xy, command_xy)
        self._last_command_xy = command_xy
        if action.type == "click_hitbox" and not verify_cursor:
            self.check_host(dongle, require_encryption=False)
            if action.double:
                dongle.tap(*self.to_fraction(command_xy), button=action.button, count=2)
            else:
                dongle.hold(*self.to_fraction(command_xy), round(action.hold_ms), button=action.button)
            left_px, top_px = self.roi[:2] if slot_id and self.roi else (0, 0)
            return {
                "converged": True,
                "verify_cursor": False,
                "final_cmd_xy": [command_xy[0] - left_px, command_xy[1] - top_px],
                "final_cursor_xy": None,
            }
        if action.type == "hover":
            time.sleep(action.hold_ms / 1000.0)
        needs_verification = action.precise or action.type in {"click", "click_hitbox", "click_in_bounds", "drag"}
        cursor_xy: tuple[int, int] | None = None
        if needs_verification:
            if action.type == "click_in_bounds":
                tolerance_px = min(8.0, float(action.tolerance_px or 3.0))
            elif action.type == "drag":
                tolerance_px = min(10.0, float(action.tolerance_px or 5.0))
            else:
                tolerance_px = min(10.0, float(action.tolerance_px or 4.0))
            max_iters = min(5, max(2, int(getattr(action, "max_iters", None) or 4)))
            cursor_xy = self.wait_for_cursor(target_xy)
            previous_error_px: float = float("inf")
            iters_used = 0

            def _is_accepted(pos: tuple[int, int] | None) -> bool:
                if pos is None:
                    return False
                if hitbox_bounds is not None:
                    bx1, by1, bx2, by2 = hitbox_bounds
                    return bx1 <= pos[0] < bx2 and by1 <= pos[1] < by2
                return self.landing_error(action, pos, target_xy) <= tolerance_px

            for idx in range(max_iters):
                if cursor_xy is None or _is_accepted(cursor_xy):
                    break
                error_px = self.landing_error(action, cursor_xy, target_xy)
                if error_px >= previous_error_px:
                    break
                adjusted_xy = self.correct_point(command_xy, target_xy, cursor_xy)
                if adjusted_xy == command_xy:
                    break
                self.check_host(dongle, require_encryption=False)
                prev_command_xy = command_xy
                command_xy = adjusted_xy
                self.send_path(dongle, prev_command_xy, command_xy)
                self._last_command_xy = command_xy
                cursor_xy = self.wait_for_cursor(target_xy)
                previous_error_px = error_px
                iters_used = idx + 1
            if not _is_accepted(cursor_xy):
                left_px, top_px = self.roi[:2] if slot_id and self.roi else (0, 0)
                if action.type in {"click_hitbox", "click_in_bounds"} or hitbox_bounds is not None:
                    failed_servo = [
                        {
                            "converged": False,
                            "final_cmd_xy": [command_xy[0] - left_px, command_xy[1] - top_px],
                            "final_cursor_xy": (
                                [cursor_xy[0] - left_px, cursor_xy[1] - top_px]
                                if cursor_xy is not None
                                else None
                            ),
                            **({"hitbox": list(action.hitbox)} if getattr(action, "hitbox", None) is not None else {}),
                        }
                    ]
                    raise CursorOutsideBounds("cursor_outside_click_area", servo=failed_servo)
                if cursor_xy is None:
                    raise BleHidUnavailable(
                        f"Cursor lost during landing verification: target={target_xy}",
                        reason="cursor_not_found",
                        diagnostics={
                            "target_xy": [target_xy[0] - left_px, target_xy[1] - top_px],
                            "observed_xy": None,
                            "tolerance_px": tolerance_px,
                            "iters": iters_used,
                        },
                    )
                dx = int(cursor_xy[0] - target_xy[0])
                dy = int(cursor_xy[1] - target_xy[1])
                raise BleHidUnavailable(
                    f"Cursor landing could not be verified: target={target_xy}, observed={cursor_xy}, delta=({dx},{dy})",
                    reason="cursor_outside_target",
                    diagnostics={
                        "target_xy": [target_xy[0] - left_px, target_xy[1] - top_px],
                        "observed_xy": [cursor_xy[0] - left_px, cursor_xy[1] - top_px],
                        "dx": dx,
                        "dy": dy,
                        "tolerance_px": tolerance_px,
                        "iters": iters_used,
                    },
                )
        else:
            return None
        if action.type in {"click", "click_hitbox", "click_in_bounds", "drag"}:
            self.check_host(dongle, require_encryption=False)
            if action.type == "drag":
                end_xy = self.target_xy(action, slot_id, endpoint=True)
                dongle.swipe(self.to_fraction(command_xy), self.to_fraction(end_xy), round(action.duration_ms))
                return None
            if action.double:
                dongle.tap(*self.to_fraction(command_xy), button=action.button, count=2)
            else:
                dongle.hold(*self.to_fraction(command_xy), round(action.hold_ms), button=action.button)
        assert cursor_xy is not None
        self._record_hid_sample(command_xy, cursor_xy)
        left_px, top_px = self.roi[:2] if slot_id and self.roi else (0, 0)
        return {
            "converged": True,
            "final_cmd_xy": [command_xy[0] - left_px, command_xy[1] - top_px],
            "final_cursor_xy": [cursor_xy[0] - left_px, cursor_xy[1] - top_px],
        }

    def send_path(self, dongle: Any, start_xy: tuple[int, int], end_xy: tuple[int, int]) -> None:
        dx = end_xy[0] - start_xy[0]
        dy = end_xy[1] - start_xy[1]
        dist = math.hypot(dx, dy)
        if dist <= BLE_SHORT_MOVE_DIRECT_PX:
            dongle.move(*self.to_fraction(end_xy))
            return
        if dist < BLE_SHORT_MOVE_MICRO_PX:
            last_idx = len(BLE_MICRO_PATH_STEPS) - 1
            for idx, t in enumerate(BLE_MICRO_PATH_STEPS):
                pt_xy = (
                    end_xy
                    if idx == last_idx
                    else (round(start_xy[0] + dx * t), round(start_xy[1] + dy * t))
                )
                dongle.move(*self.to_fraction(pt_xy))
                if idx < last_idx:
                    time.sleep(BLE_MICRO_PATH_DELAY_S)
            return
        steps = min(BLE_LONG_PATH_MAX_STEPS, max(10, int(dist / 22) + 8))
        for point in self.motion.build_move_path(start_xy, end_xy, steps=steps):
            dongle.move(*self.to_fraction((point["x"], point["y"])))
            if point["delay_ms"] > 0:
                time.sleep(point["delay_ms"] / 1000.0)

    def warmup_linear_compensation(self, slot_id: str | None = None) -> dict[str, Any]:
        """Run 3 zero-click verified moves inside the active slot to seed HID linear pre-compensation."""
        _ = slot_id
        left_px, top_px, width_px, height_px = self.roi if self.roi is not None else (0, 0, *self.desktop_wh)
        max_x = max(0, width_px - 1)
        max_y = max(0, height_px - 1)
        margin_x = min(20, width_px // 4)
        margin_y = min(20, height_px // 4)
        rel_points = [
            (
                max(margin_x, min(max_x - margin_x, rx)),
                max(margin_y, min(max_y - margin_y, ry)),
            )
            for rx, ry in ((200, 200), (512, 384), (820, 120))
        ]

        points: list[dict[str, Any]] = []
        with self.lock:
            try:
                with self.open_dongle() as dongle:
                    self.check_host(dongle, require_encryption=True)
                    for rel_x, rel_y in rel_points:
                        target_xy = (left_px + rel_x, top_px + rel_y)
                        command_xy = self._predict_command_xy(target_xy)
                        start_xy = self.find_cursor()
                        if start_xy is not None:
                            start_cmd_xy = self._predict_command_xy(start_xy)
                            self.send_path(dongle, start_cmd_xy, command_xy)
                        else:
                            dongle.move(*self.to_fraction(command_xy))
                        cursor_xy = self.wait_for_cursor(target_xy)
                        if cursor_xy is not None:
                            recorded = (
                                abs(cursor_xy[0] - command_xy[0]) <= 160
                                and abs(cursor_xy[1] - command_xy[1]) <= 160
                            )
                            self._record_hid_sample(command_xy, cursor_xy)
                            points.append(
                                {
                                    "target_xy": [rel_x, rel_y],
                                    "command_xy": [command_xy[0] - left_px, command_xy[1] - top_px],
                                    "observed_xy": [cursor_xy[0] - left_px, cursor_xy[1] - top_px],
                                    "recorded": recorded,
                                }
                            )
                        else:
                            points.append(
                                {
                                    "target_xy": [rel_x, rel_y],
                                    "command_xy": [command_xy[0] - left_px, command_xy[1] - top_px],
                                    "observed_xy": None,
                                    "recorded": False,
                                }
                            )
            except (BleHidUnavailable, OSError, RuntimeError, ValueError) as exc:
                return {
                    "ok": False,
                    "samples": len(self._hid_cal_samples),
                    "points": points,
                    "reason": str(exc),
                }
        return {
            "ok": True,
            "samples": len(self._hid_cal_samples),
            "points": points,
        }

    def diagnose_grid(
        self,
        slot_id: str | None = None,
        *,
        margin_px: int = 120,
        tolerance_px: float = 3.0,
        max_iters: int = 4,
    ) -> dict[str, Any]:
        """Run a zero-click 3x3 pointer accuracy check inside the active slot or desktop."""
        left_px, top_px, width_px, height_px = (self.roi or (0, 0, *self.desktop_wh)) if slot_id else (0, 0, *self.desktop_wh)
        mx = max(20, min(int(margin_px), width_px // 3))
        my = max(20, min(int(margin_px), height_px // 3))
        xs = [mx, width_px // 2, width_px - 1 - mx]
        ys = [my, height_px // 2, height_px - 1 - my]
        grid_points = [(x, y) for y in ys for x in xs]

        samples: list[dict[str, Any]] = []
        with self.lock, self.open_dongle() as dongle:
            self.check_host(dongle, require_encryption=True)
            for rel_x, rel_y in grid_points:
                start_xy = self.find_cursor()
                if start_xy is None:
                    raise BleHidUnavailable(
                        "No trustworthy cursor position in HDMI frame",
                        reason="cursor_not_found",
                    )
                target_xy = (left_px + rel_x, top_px + rel_y)
                command_xy = target_xy
                self.send_path(dongle, start_xy, command_xy)
                cursor_xy = self.wait_for_cursor(target_xy)
                initial_err = math.dist(cursor_xy, target_xy) if cursor_xy is not None else None
                previous_error_px: float = float("inf")
                iters = 0
                for idx in range(max(1, int(max_iters))):
                    if cursor_xy is None:
                        break
                    error_px = math.dist(cursor_xy, target_xy)
                    if error_px <= tolerance_px or error_px >= previous_error_px:
                        break
                    adjusted_xy = self.correct_point(command_xy, target_xy, cursor_xy)
                    if adjusted_xy == command_xy:
                        break
                    self.check_host(dongle, require_encryption=False)
                    prev_command_xy = command_xy
                    command_xy = adjusted_xy
                    self.send_path(dongle, prev_command_xy, command_xy)
                    cursor_xy = self.wait_for_cursor(target_xy)
                    previous_error_px = error_px
                    iters = idx + 1

                if cursor_xy is None:
                    samples.append(
                        {
                            "target_xy": [rel_x, rel_y],
                            "observed_xy": None,
                            "dx": None,
                            "dy": None,
                            "error_px": None,
                            "initial_error_px": round(initial_err, 2) if initial_err is not None else None,
                            "iters": iters,
                            "converged": False,
                        }
                    )
                else:
                    dx = int(cursor_xy[0] - target_xy[0])
                    dy = int(cursor_xy[1] - target_xy[1])
                    err = round(math.dist(cursor_xy, target_xy), 2)
                    samples.append(
                        {
                            "target_xy": [rel_x, rel_y],
                            "observed_xy": [cursor_xy[0] - left_px, cursor_xy[1] - top_px],
                            "dx": dx,
                            "dy": dy,
                            "error_px": err,
                            "initial_error_px": round(initial_err, 2) if initial_err is not None else None,
                            "iters": iters,
                            "converged": err <= tolerance_px,
                        }
                    )

        valid = [s for s in samples if s["error_px"] is not None]
        if valid:
            mean_dx = round(sum(s["dx"] for s in valid) / len(valid), 2)
            mean_dy = round(sum(s["dy"] for s in valid) / len(valid), 2)
            max_err = round(max(s["error_px"] for s in valid), 2)
            mean_err = round(sum(s["error_px"] for s in valid) / len(valid), 2)
            init_errs = [s["initial_error_px"] for s in valid if s["initial_error_px"] is not None]
            # Large non-uniform initial jump errors across the 3x3 grid strongly indicate OS pointer acceleration
            suspected_accel = bool(
                len(init_errs) >= 4 and (max(init_errs) - min(init_errs)) >= 12.0 and max(init_errs) >= 18.0
            )
        else:
            mean_dx = mean_dy = max_err = mean_err = 0.0
            suspected_accel = False

        return {
            "ok": bool(valid) and all(s["converged"] for s in samples),
            "slot_id": slot_id or "full",
            "roi": [left_px, top_px, width_px, height_px],
            "tolerance_px": float(tolerance_px),
            "total_points": len(samples),
            "converged_points": sum(1 for s in samples if s["converged"]),
            "max_error_px": max_err,
            "mean_error_px": mean_err,
            "bias_xy": [mean_dx, mean_dy],
            "suspected_mouse_acceleration": suspected_accel,
            "samples": samples,
        }

    @staticmethod
    def landing_error(action: Any, cursor_xy: tuple[int, int], target_xy: tuple[int, int]) -> float:
        if action.type == "click_in_bounds":
            return float(max(abs(cursor_xy[0] - target_xy[0]), abs(cursor_xy[1] - target_xy[1])))
        return math.dist(cursor_xy, target_xy)
