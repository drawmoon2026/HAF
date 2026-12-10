"""HDMI NV12 single-frame decode cache, slot ROI cropping, window verification, and cursor tracking."""

from __future__ import annotations

from pathlib import Path
import threading
import time
from typing import Any, Final, Sequence

import cv2
import numpy as np
import yaml

from capture_center.ble_hid_input import MAX_CURSOR_CORRECTION_PX
from capture_center.hdmi_video import HdmiRawFrame
from rdp_center.core.cursor_servo import MultiCursorMatcher
from rdp_center.core.models import AnchorSpec, CursorServoSpec, CursorTemplateSpec
from rdp_center.core.window_calibrator import locate_anchor

_CURSOR_CROP_EXTRA_MARGIN_PX: Final[int] = 32
_WINDOW_ANCHOR_PAD_TOPLEFT_PX: Final[int] = 8
_WINDOW_ANCHOR_PAD_BOTTOMRIGHT_PX: Final[int] = 40
_DEFAULT_DESKTOP_CURSOR_MAX_SQDIFF: Final[float] = 0.008


class HdmiFrameVision:
    """Decode HDMI NV12 frames with sequence-level caching and locate window anchor & cursor tips."""

    def __init__(
        self,
        capture: Any,
        *,
        roi: Sequence[int] | None = None,
        repo_root: Path | None = None,
        slot_config_rel: str = "rdp_center/config/mhxy_slot.yaml",
        desktop_cursor_template: Path | None = None,
        desktop_cursor_mask: Path | None = None,
        enable_cursor_and_anchor: bool = True,
    ) -> None:
        self.capture = capture
        self.roi = tuple(int(v) for v in roi) if roi is not None else None
        self.repo_root = (repo_root or Path(__file__).resolve().parent.parent).resolve()

        self._decode_lock = threading.Lock()
        self._cached_seq: int = -1
        self._cached_bgr: np.ndarray | None = None

        self.anchor_spec: AnchorSpec | None = None
        self.matcher: MultiCursorMatcher | None = None
        self.desktop_matcher: MultiCursorMatcher | None = None

        if enable_cursor_and_anchor:
            settings_path = self.repo_root / slot_config_rel
            settings = yaml.safe_load(settings_path.read_text(encoding="utf-8"))
            self.anchor_spec = AnchorSpec.model_validate(settings["anchor"])
            cursor_spec = CursorServoSpec.model_validate(settings["cursor"])
            self.matcher = MultiCursorMatcher(cursor_spec, base_dir=self.repo_root)
            if desktop_cursor_template is not None:
                if desktop_cursor_mask is None or not Path(desktop_cursor_mask).is_file():
                    raise ValueError("The desktop cursor requires a readable mask")
                desktop_tpl = CursorTemplateSpec(
                    name="desktop-arrow",
                    template_path=str(desktop_cursor_template),
                    mask_path=str(desktop_cursor_mask),
                    hotspot_offset=[0, 0],
                    max_sqdiff=_DEFAULT_DESKTOP_CURSOR_MAX_SQDIFF,
                )
                desktop_spec = cursor_spec.model_copy(update={"templates": [desktop_tpl]})
                self.desktop_matcher = MultiCursorMatcher(desktop_spec, base_dir=self.repo_root)

    @property
    def decode_cache_sequence(self) -> int:
        return self._cached_seq

    def decode_bgr(self, frame: HdmiRawFrame) -> np.ndarray:
        """Convert NV12 bytes to BGR once per frame.sequence and reuse across health/cursor/frame reads."""
        with self._decode_lock:
            if frame.sequence == self._cached_seq and self._cached_bgr is not None:
                return self._cached_bgr
            raw = np.frombuffer(frame.nv12, dtype=np.uint8).reshape(
                (self.capture.height * 3 // 2, self.capture.width)
            )
            bgr = cv2.cvtColor(raw, cv2.COLOR_YUV2BGR_NV12)
            self._cached_seq = frame.sequence
            self._cached_bgr = bgr
            return bgr

    def crop_slot(self, frame: HdmiRawFrame, slot_id: str | None) -> np.ndarray:
        image = self.decode_bgr(frame)
        if slot_id is not None and self.roi is not None:
            x_px, y_px, width_px, height_px = self.roi
            return image[y_px : y_px + height_px, x_px : x_px + width_px]
        return image

    def find_cursor(
        self,
        expected_xy: tuple[int, int] | None = None,
        *,
        after: int = 0,
    ) -> tuple[int, int] | None:
        if self.matcher is None:
            return None
        frame = self.capture.get_frame(after=after, timeout=0.5 if after else 0, max_age=0.5)
        if frame is None:
            return None
        image = self.decode_bgr(frame)
        if expected_xy is not None:
            x_px, y_px = expected_xy
            left_px = max(0, x_px - MAX_CURSOR_CORRECTION_PX)
            top_px = max(0, y_px - MAX_CURSOR_CORRECTION_PX)
            margin_px = MAX_CURSOR_CORRECTION_PX + _CURSOR_CROP_EXTRA_MARGIN_PX
            crop = image[top_px : y_px + margin_px, left_px : x_px + margin_px]
            cursor = self.matcher.match_crop(crop, (left_px, top_px))
            if cursor is None and self.desktop_matcher is not None:
                cursor = self.desktop_matcher.match_crop(crop, (left_px, top_px))
        else:
            cursor = None
            if self.roi is not None:
                x_px, y_px, width_px, height_px = self.roi
                cursor = self.matcher.match_crop(
                    image[y_px : y_px + height_px, x_px : x_px + width_px],
                    (x_px, y_px),
                    used_local=False,
                )
            if cursor is None and self.desktop_matcher is not None:
                cursor = self.desktop_matcher.match_crop(image, used_local=False)
            if cursor is None and self.roi is None:
                cursor = self.matcher.match_crop(image, used_local=False)
        return (int(cursor.tip_x), int(cursor.tip_y)) if cursor else None

    def wait_for_cursor(self, expected_xy: tuple[int, int]) -> tuple[int, int] | None:
        if self.matcher is None:
            return None
        time.sleep(self.matcher.spec.settle_ms / 1000.0)
        frame = self.capture.get_frame()
        return self.find_cursor(expected_xy, after=frame.sequence) if frame else None

    def window_matches_roi(self, frame: HdmiRawFrame | None = None) -> bool:
        target_frame = frame if frame is not None else self.capture.get_frame()
        if target_frame is None or self.roi is None or self.anchor_spec is None:
            return False
        x_px, y_px, _, _ = self.roi
        anchor_x = x_px - self.anchor_spec.client_offset[0]
        anchor_y = y_px - self.anchor_spec.client_offset[1]
        left_px = max(0, anchor_x - _WINDOW_ANCHOR_PAD_TOPLEFT_PX)
        top_px = max(0, anchor_y - _WINDOW_ANCHOR_PAD_TOPLEFT_PX)
        crop = self.decode_bgr(target_frame)[
            top_px : anchor_y + _WINDOW_ANCHOR_PAD_BOTTOMRIGHT_PX,
            left_px : anchor_x + _WINDOW_ANCHOR_PAD_BOTTOMRIGHT_PX,
        ]
        try:
            found = locate_anchor(crop, self.anchor_spec, base_dir=self.repo_root)
        except (ValueError, RuntimeError):
            return False
        return (found.client_roi[0] + left_px, found.client_roi[1] + top_px) == (x_px, y_px)
