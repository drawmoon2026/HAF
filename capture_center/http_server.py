"""Standalone loopback HTTP server for HDMI video frames and BLE HID input batches."""

from __future__ import annotations

import base64
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import socket
import time
from typing import Any, Sequence
from urllib.parse import parse_qs, unquote, urlsplit

import cv2
from pydantic import ValidationError

from capture_center.ble_hid_input import BleHidInputController, BleHidUnavailable
from capture_center.frame_vision import HdmiFrameVision
from rdp_center.core.models import ActionBatchReq

PROVIDER_HDMI_HID = "hdmi_hid"


class HdmiHidHttpServer(ThreadingHTTPServer):
    """Loopback ThreadingHTTPServer enforcing exclusive port binding on Windows."""

    def server_bind(self) -> None:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.allow_reuse_address = False
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def build_health_payload(
    *,
    capture: Any,
    vision: HdmiFrameVision,
    machine_id: str,
    slot_id: str | None,
    roi: Sequence[int] | None,
    input_controller: BleHidInputController | None,
) -> tuple[bool, dict[str, Any]]:
    frame = capture.get_frame()
    video_available = frame is not None
    input_state = (
        input_controller.health()
        if input_controller is not None
        else {"connected": False, "coordinates": False}
    )
    if input_controller is not None:
        input_state["window_verified"] = vision.window_matches_roi(frame)
    roi_list = list(roi) if roi is not None else None
    payload = {
        "status": "ok" if video_available else "unavailable",
        "provider": PROVIDER_HDMI_HID,
        "video": video_available,
        "input": bool(input_state.get("connected")),
        "input_state": input_state,
        "input_protocol": 2 if input_controller is not None else None,
        "machine_id": machine_id,
        "slot_id": slot_id,
        "roi": roi_list,
    }
    return video_available, payload


def create_hdmi_hid_server(
    *,
    host: str = "127.0.0.1",
    port: int = 8810,
    capture: Any,
    vision: HdmiFrameVision,
    machine_id: str,
    slot_id: str | None = None,
    roi: Sequence[int] | None = None,
    input_controller: BleHidInputController | None = None,
) -> HdmiHidHttpServer:
    """Create a configured HdmiHidHttpServer ready for serve_forever() or unit testing."""
    roi_list = [int(v) for v in roi] if roi is not None else None
    if roi_list is not None:
        x_px, y_px, width_px, height_px = roi_list
        if (
            not slot_id
            or min(x_px, y_px) < 0
            or min(width_px, height_px) <= 0
            or (x_px + width_px > capture.width or y_px + height_px > capture.height)
        ):
            raise ValueError("ROI requires --slot-id and must fit within the capture frame")

    class Handler(BaseHTTPRequestHandler):
        def _respond(self, status: int, content_type: str, body: bytes) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def do_GET(self) -> None:
            request = urlsplit(self.path)
            if request.path == "/api/health":
                available, payload = build_health_payload(
                    capture=capture,
                    vision=vision,
                    machine_id=machine_id,
                    slot_id=slot_id,
                    roi=roi_list,
                    input_controller=input_controller,
                )
                self._respond(
                    200 if available else 503,
                    "application/json",
                    json.dumps(payload).encode("utf-8"),
                )
                return

            if request.path == "/api/machines":
                available, health = build_health_payload(
                    capture=capture,
                    vision=vision,
                    machine_id=machine_id,
                    slot_id=slot_id,
                    roi=roi_list,
                    input_controller=input_controller,
                )
                ready = bool(
                    available
                    and health["input"]
                    and health["input_state"].get("window_verified", roi_list is None)
                    and health["input_state"].get("coordinates")
                )
                slots = (
                    [{"slot_id": slot_id, "roi": roi_list, "calibrated": roi_list is not None}]
                    if slot_id
                    else []
                )
                machines = [
                    {
                        "id": machine_id,
                        "provider": PROVIDER_HDMI_HID,
                        "gateway_state": "connected" if ready else ("video_only" if available else "offline"),
                        "manual_override": False,
                        "emergency_stopped": False,
                        "input_available": bool(health["input"]),
                        "input_state": health["input_state"],
                        "slots": slots,
                    }
                ]
                self._respond(200, "application/json", json.dumps(machines).encode("utf-8"))
                return

            segments = request.path.split("/")
            if (
                len(segments) != 5
                or segments[1:3] != ["api", "machines"]
                or unquote(segments[3]) != machine_id
                or segments[4] != "frame"
            ):
                self.send_error(404)
                return

            params = parse_qs(request.query)
            requested_slot = params.get("slot_id", [None])[0]
            if requested_slot is not None and requested_slot != slot_id:
                self.send_error(404, "Unknown slot")
                return
            fmt = params.get("format", ["jpeg"])[0]
            try:
                quality = int(params.get("quality", ["85"])[0])
                scale = float(params.get("scale", ["1"])[0])
                if fmt not in {"jpeg", "jpg", "png"} or not 1 <= quality <= 100 or not 0 < scale <= 1:
                    raise ValueError
            except ValueError:
                self.send_error(400, "Invalid frame options")
                return

            frame = capture.get_frame()
            if frame is None:
                self.send_error(503, "No current video frame")
                return
            image = vision.crop_slot(frame, requested_slot)
            if scale != 1:
                height_px, width_px = image.shape[:2]
                image = cv2.resize(
                    image,
                    (max(1, round(width_px * scale)), max(1, round(height_px * scale))),
                    interpolation=cv2.INTER_AREA,
                )
            if fmt == "png":
                ok, encoded = cv2.imencode(".png", image)
            else:
                ok, encoded = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, quality])
            if not ok:
                self.send_error(500, "Frame encoding failed")
                return
            self._respond(200, "image/png" if fmt == "png" else "image/jpeg", encoded.tobytes())

        def do_POST(self) -> None:
            segments = urlsplit(self.path).path.split("/")
            if (
                len(segments) != 5
                or segments[1:3] != ["api", "machines"]
                or unquote(segments[3]) != machine_id
                or segments[4] != "batch"
            ):
                self.send_error(404)
                return
            if self.headers.get("Origin") or self.headers.get_content_type() != "application/json":
                self.send_error(403)
                return
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 16384:
                    raise ValueError("Invalid input payload length")
                batch = ActionBatchReq.model_validate_json(self.rfile.read(size))
                if batch.slot_id is not None and batch.slot_id != slot_id:
                    self.send_error(404, "Unknown slot")
                    return
                if input_controller is None:
                    raise BleHidUnavailable("BLE HID input is disabled")
                if batch.source == "auto" and batch.slot_id is not None and not vision.window_matches_roi():
                    raise BleHidUnavailable("Game window no longer matches the calibrated HDMI slot")
                if not 0 <= batch.diff_threshold <= 255 or not 0 <= batch.verify_timeout_ms <= 5000:
                    raise ValueError("Invalid frame verification options")
                before = capture.get_frame() if batch.verify_change else None
                if batch.verify_change and before is None:
                    raise BleHidUnavailable("No current frame to verify input")
                result = input_controller.execute(batch)
                if result["ok"] and (batch.verify_change or batch.return_frame):
                    current = capture.get_frame()
                    if before is not None:
                        baseline = vision.crop_slot(before, batch.slot_id)
                        deadline = time.monotonic() + batch.verify_timeout_ms / 1000.0
                        sequence = before.sequence
                        result["screen_changed"] = False
                        while time.monotonic() < deadline:
                            sample = capture.get_frame(
                                after=sequence,
                                timeout=max(0.0, deadline - time.monotonic()),
                            )
                            if sample is None:
                                break
                            current = sample
                            sequence = sample.sequence
                            diff_mean = cv2.absdiff(baseline, vision.crop_slot(sample, batch.slot_id)).mean()
                            if diff_mean >= batch.diff_threshold:
                                result["screen_changed"] = True
                                break
                    if batch.return_frame and current is not None:
                        ok, encoded = cv2.imencode(".jpg", vision.crop_slot(current, batch.slot_id))
                        if ok:
                            result["frame_b64"] = base64.b64encode(encoded).decode("ascii")
            except (ValidationError, ValueError) as error:
                self._respond(400, "application/json", json.dumps({"detail": str(error)}).encode("utf-8"))
            except (BleHidUnavailable, OSError) as error:
                self._respond(409, "application/json", json.dumps({"detail": str(error)}).encode("utf-8"))
            else:
                self._respond(200, "application/json", json.dumps(result).encode("utf-8"))

        def log_message(self, fmt: str, *args: Any) -> None:
            if len(args) >= 2 and args[1] != "200":
                super().log_message(fmt, *args)

    return HdmiHidHttpServer((host, port), Handler)
