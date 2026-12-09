"""Deliver ordered input to the configured BLE HID host."""

from __future__ import annotations

import math
import threading
import time

from rdp_center.core.motion import MotionEngine


MAX_CURSOR_CORRECTION_PX = 64


class InputUnavailable(RuntimeError):
    pass


class CursorNotInside(InputUnavailable):
    pass


class HidInput:
    def __init__(self, open_dongle, host_address, desktop_wh, roi, find_cursor, wait_for_cursor):
        self.open_dongle = open_dongle
        self.host_address = host_address.casefold()
        self.desktop_wh = desktop_wh
        self.roi = roi
        self.find_cursor = find_cursor
        self.wait_for_cursor = wait_for_cursor
        self.motion = MotionEngine()
        self.lock = threading.Lock()
        self.last_health = {"connected": False, "coordinates": False, "reason": "Input status is being checked"}

    def check_host(self, dongle, *, require_encryption=True):
        hosts = [host.address.casefold() for host in dongle.hosts() if host.connected]
        if hosts != [self.host_address] or (require_encryption and int(dongle.status().get("sec", 0)) < 2):
            raise InputUnavailable("The configured BLE host is not connected and encrypted")

    def health(self):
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

    def execute(self, batch):
        if not 1 <= len(batch.actions) <= 16:
            raise ValueError("Expected 1 to 16 input actions")
        actions = []
        index = 0
        while index < len(batch.actions):
            action = batch.actions[index]
            if action.type == "mouse_down":
                if index + 1 == len(batch.actions):
                    raise ValueError("Mouse press requires a matching release in the same batch")
                release = batch.actions[index + 1]
                if release.type != "mouse_up" or release.button != action.button:
                    raise ValueError("Mouse press requires a matching release in the same batch")
                actions.append((action.model_copy(update={
                    "type": "click_current", "hold_ms": action.wait_ms, "wait_ms": release.wait_ms,
                }), 2))
                index += 2
            else:
                actions.append((action, 1))
                index += 1
        supported = {"move", "hover", "click", "click_in_bounds", "click_current_if_inside", "drag",
                     "key_press", "hotkey", "text", "scroll", "wait"}
        pointer_actions = {"move", "hover", "click", "click_in_bounds", "click_current_if_inside", "drag"}
        for action, count in actions:
            if (action.type not in supported and count != 2) or not 0 <= action.wait_ms <= 2000:
                raise ValueError("Unsupported input action or delay")
            if action.type in pointer_actions:
                self.target_xy(action, batch.slot_id)
            if action.type in {"drag", "click_current_if_inside"}:
                self.target_xy(action, batch.slot_id, endpoint=True)
            if (action.type in pointer_actions or count == 2) and (action.button not in {"left", "right", "middle"}
                                                                  or not 0 <= action.hold_ms <= 2000):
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
        servo_reports = []
        executed = 0
        with self.lock, self.open_dongle() as dongle:
            previous_move_xy = None
            for action, count in actions:
                self.check_host(dongle, require_encryption=executed == 0)
                try:
                    report = self.execute_action(dongle, action, batch.slot_id, previous_move_xy)
                except CursorNotInside:
                    return {"ok": False, "reason": "cursor_not_inside", "executed": executed}
                previous_move_xy = (self.target_xy(action, batch.slot_id)
                                    if action.type == "move" and not action.precise else None)
                if report is not None:
                    servo_reports.append(report)
                executed += count
                time.sleep(action.wait_ms / 1000)
        return {"ok": True, "executed": executed, **({"servo": servo_reports} if servo_reports else {})}

    def target_xy(self, action, slot_id, *, endpoint=False):
        x_px, y_px = (action.end_x, action.end_y) if endpoint else (action.x, action.y)
        if x_px is None or y_px is None:
            raise ValueError("Coordinate input requires x/y")
        desktop_rect = (0, 0, *self.desktop_wh)
        left_px, top_px, width_px, height_px = (self.roi or desktop_rect) if slot_id else desktop_rect
        if action.coord_mode == "norm":
            x_px, y_px = x_px * (width_px - 1), y_px * (height_px - 1)
        elif action.coord_mode != "pixel":
            raise ValueError("Invalid coordinate mode")
        if not (0 <= x_px <= width_px - 1 and 0 <= y_px <= height_px - 1):
            raise ValueError("Coordinate outside the target")
        return round(left_px + x_px), round(top_px + y_px)

    def execute_action(self, dongle, action, slot_id, previous_move_xy=None):
        if action.type in {"click_current", "click_current_if_inside"}:
            if action.type == "click_current_if_inside":
                left_px, top_px = self.target_xy(action, slot_id)
                right_px, bottom_px = self.target_xy(action, slot_id, endpoint=True)
                cursor_xy, previous_move_xy = self.confirm_rectangle(
                    dongle, (left_px, top_px, right_px, bottom_px), previous_move_xy,
                )
            else:
                cursor_xy = self.find_cursor()
                if cursor_xy is None:
                    raise InputUnavailable("No trustworthy cursor position in HDMI frame")
            dongle.hold(*self.to_fraction(previous_move_xy or cursor_xy), round(action.hold_ms), button=action.button)
        elif action.type in {"move", "hover", "click", "click_in_bounds", "drag"}:
            return self.move_pointer(dongle, action, slot_id)
        elif action.type in {"key_press", "hotkey"}:
            dongle.key("+".join(action.keys).lower() if action.keys else action.key.lower())
        elif action.type == "text":
            dongle.type_text(action.text)
        elif action.type == "scroll":
            dongle.wheel(int(math.copysign(max(1, round(abs(action.delta) / 120)), action.delta)))

    def confirm_rectangle(self, dongle, bounds, command_xy):
        left_px, top_px, right_px, bottom_px = bounds
        center_xy = ((left_px + right_px) // 2, (top_px + bottom_px) // 2)
        cursor_xy = self.wait_for_cursor(center_xy)
        previous_error_px = MAX_CURSOR_CORRECTION_PX + 1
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
            self.send_path(dongle, cursor_xy, adjusted_xy)
            command_xy = adjusted_xy
            cursor_xy = self.wait_for_cursor(center_xy)
            previous_error_px = error_px
        raise CursorNotInside()

    def correct_point(self, command_xy, target_xy, cursor_xy):
        return tuple(
            max(0, min(limit - 1, command + target - actual))
            for command, target, actual, limit in zip(command_xy, target_xy, cursor_xy, self.desktop_wh)
        )

    def to_fraction(self, desktop_xy):
        return tuple(max(0, min(1, value / (size - 1))) for value, size in zip(desktop_xy, self.desktop_wh))

    def move_pointer(self, dongle, action, slot_id):
        start_xy = self.find_cursor()
        if start_xy is None:
            raise InputUnavailable("No trustworthy cursor position in HDMI frame")
        target_xy = self.target_xy(action, slot_id)
        command_xy = target_xy
        self.send_path(dongle, start_xy, command_xy)
        if action.type == "hover":
            time.sleep(action.hold_ms / 1000)
        needs_verification = action.precise or action.type in {"click", "click_in_bounds", "drag"}
        if needs_verification:
            tolerance_px = min(8, action.tolerance_px or 3)
            cursor_xy = self.wait_for_cursor(target_xy)
            previous_error_px = MAX_CURSOR_CORRECTION_PX + 1
            for _ in range(2):
                if cursor_xy is None:
                    break
                error_px = self.landing_error(action, cursor_xy, target_xy)
                if error_px <= tolerance_px or error_px >= previous_error_px:
                    break
                adjusted_xy = self.correct_point(command_xy, target_xy, cursor_xy)
                if adjusted_xy == command_xy:
                    break
                self.check_host(dongle, require_encryption=False)
                command_xy = adjusted_xy
                self.send_path(dongle, cursor_xy, command_xy)
                cursor_xy = self.wait_for_cursor(target_xy)
                previous_error_px = error_px
            if cursor_xy is None or self.landing_error(action, cursor_xy, target_xy) > tolerance_px:
                if action.type == "click_in_bounds":
                    raise CursorNotInside()
                raise InputUnavailable(f"Cursor landing could not be verified: target={target_xy}, observed={cursor_xy}")
        else:
            return None
        if action.type in {"click", "click_in_bounds", "drag"}:
            self.check_host(dongle, require_encryption=False)
            if action.type == "drag":
                end_xy = self.target_xy(action, slot_id, endpoint=True)
                dongle.swipe(self.to_fraction(command_xy), self.to_fraction(end_xy), round(action.duration_ms))
                return None
            if action.double:
                dongle.tap(*self.to_fraction(command_xy), button=action.button, count=2)
            else:
                dongle.hold(*self.to_fraction(command_xy), round(action.hold_ms), button=action.button)
        left_px, top_px = self.roi[:2] if slot_id and self.roi else (0, 0)
        return {
            "converged": True,
            "final_cmd_xy": [command_xy[0] - left_px, command_xy[1] - top_px],
            "final_cursor_xy": [cursor_xy[0] - left_px, cursor_xy[1] - top_px],
        }

    def send_path(self, dongle, start_xy, end_xy):
        for point in self.motion.build_move_path(start_xy, end_xy):
            dongle.move(*self.to_fraction((point["x"], point["y"])))
            time.sleep(point["delay_ms"] / 1000)

    @staticmethod
    def landing_error(action, cursor_xy, target_xy):
        if action.type == "click_in_bounds":
            return max(abs(cursor_xy[0] - target_xy[0]), abs(cursor_xy[1] - target_xy[1]))
        return math.dist(cursor_xy, target_xy)
