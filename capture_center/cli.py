"""Run the external video diagnostic or standalone video service."""

from __future__ import annotations

import argparse
import base64
import json
import math
import os
import signal
import socket
import statistics
import subprocess
import sys
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from itertools import cycle
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from capture_center.video import Capture, list_devices


class CaptureServer(ThreadingHTTPServer):
    def server_bind(self) -> None:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.allow_reuse_address = False
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def _serve(args: argparse.Namespace, capture: Capture) -> None:
    import cv2
    import numpy as np
    from pydantic import ValidationError
    from rdp_center.core.models import ActionBatchReq
    from capture_center.input import MAX_CURSOR_CORRECTION_PX, HidInput, InputUnavailable

    def decode_frame(frame):
        raw = np.frombuffer(frame.nv12, dtype=np.uint8).reshape((capture.height * 3 // 2, capture.width))
        return cv2.cvtColor(raw, cv2.COLOR_YUV2BGR_NV12)

    def crop_frame(frame, slot_id):
        image = decode_frame(frame)
        if slot_id is not None and args.roi:
            x, y, width, height = args.roi
            return image[y:y + height, x:x + width]
        return image

    input_service = None
    dongle = None
    if args.hid_serial or args.hid_host:
        if not args.hid_serial or not args.hid_host:
            raise ValueError("Airhand requires both USB serial and BLE host address")
        from airhand import AirhandError, Dongle, DongleLost
        from rdp_center.core.cursor_servo import MultiCursorMatcher
        from rdp_center.core.models import AnchorSpec, CursorServoSpec, CursorTemplateSpec
        from rdp_center.core.window_calibrator import locate_anchor
        import yaml

        class CaptureDongle(Dongle):
            def __init__(self, **options):
                self.trace_requests = {} if os.environ.get("CAPTURE_HID_TRACE") == "1" else None
                super().__init__(**options)
                if self.identity.split()[:2] == ["airhand", "0.1.6"]:
                    # This firmware loses status replies with three-digit IDs.
                    # Leave the two handshake IDs alone and keep reuse well
                    # outside Airhand's eight-reply result history.
                    self._ids = cycle(range(3, 100))

            def _send(self, words):
                started = time.monotonic()
                request_id = super()._send(words)
                if self.trace_requests is not None:
                    self.trace_requests[request_id] = (words[0], started)
                return request_id

            def _read_reply(self, request_id, wait_s):
                if self.trace_requests is None:
                    return super()._read_reply(request_id, wait_s)
                command, started = self.trace_requests.pop(request_id)
                outcome = "io_error"
                try:
                    reply = super()._read_reply(request_id, wait_s)
                    outcome = reply[0] if reply is not None else "timeout"
                    return reply
                finally:
                    elapsed_ms = round((time.monotonic() - started) * 1000, 1)
                    print(f"airhand id={request_id} cmd={command} result={outcome} ms={elapsed_ms}",
                          file=sys.stderr, flush=True)

            def status(self):
                try:
                    return super().status()
                except DongleLost:
                    # The SDK drops the failed USB connection. Only retry the
                    # read-only query, never a keyboard or mouse report.
                    time.sleep(0.15)
                    return super().status()

        root = Path(__file__).resolve().parent.parent
        settings = yaml.safe_load((root / "rdp_center/config/mhxy_slot.yaml").read_text(encoding="utf-8"))
        anchor_spec = AnchorSpec.model_validate(settings["anchor"])
        cursor_spec = CursorServoSpec.model_validate(settings["cursor"])
        matcher = MultiCursorMatcher(cursor_spec, base_dir=root)
        desktop_matcher = None
        if args.desktop_cursor_template:
            if not args.desktop_cursor_mask or not args.desktop_cursor_mask.is_file():
                raise ValueError("The desktop cursor requires a readable mask")
            desktop_template = CursorTemplateSpec(
                name="desktop-arrow", template_path=str(args.desktop_cursor_template),
                mask_path=str(args.desktop_cursor_mask), hotspot_offset=[0, 0], max_sqdiff=0.008,
            )
            desktop_spec = cursor_spec.model_copy(update={"templates": [desktop_template]})
            desktop_matcher = MultiCursorMatcher(desktop_spec, base_dir=root)

        @contextmanager
        def open_dongle():
            nonlocal dongle
            try:
                # Airhand.close() sends a device reset. Reuse the serial
                # session so health polling never resets the HID pointer.
                if dongle is None:
                    dongle = CaptureDongle(serial=args.hid_serial)
                yield dongle
            except DongleLost as error:
                # The client drops an unresponsive link itself. A fresh client
                # on the next call starts a new USB session without reset.
                dongle = None
                raise InputUnavailable(str(error)) from error
            except AirhandError as error:
                raise InputUnavailable(str(error)) from error

        def find_cursor(expected_xy=None, *, after=0):
            frame = capture.get_frame(after=after, timeout=0.5 if after else 0, max_age=0.5)
            if frame is None:
                return None
            image = decode_frame(frame)
            if expected_xy is not None:
                x, y = expected_xy
                left, top = max(0, x - MAX_CURSOR_CORRECTION_PX), max(0, y - MAX_CURSOR_CORRECTION_PX)
                template_margin = MAX_CURSOR_CORRECTION_PX + 32
                crop = image[top:y + template_margin, left:x + template_margin]
                cursor = matcher.match_crop(crop, (left, top))
                if cursor is None and desktop_matcher is not None:
                    cursor = desktop_matcher.match_crop(crop, (left, top))
            else:
                cursor = None
                if args.roi:
                    x, y, width, height = args.roi
                    cursor = matcher.match_crop(image[y:y + height, x:x + width], (x, y), used_local=False)
                if cursor is None and desktop_matcher is not None:
                    cursor = desktop_matcher.match_crop(image, used_local=False)
                if cursor is None and not args.roi:
                    cursor = matcher.match_crop(image, used_local=False)
            return (cursor.tip_x, cursor.tip_y) if cursor else None

        def wait_for_cursor(expected_xy):
            time.sleep(matcher.spec.settle_ms / 1000)
            frame = capture.get_frame()
            return find_cursor(expected_xy, after=frame.sequence) if frame else None

        def window_matches_roi(frame):
            if frame is None or args.roi is None:
                return False
            x, y, _, _ = args.roi
            anchor_x = x - anchor_spec.client_offset[0]
            anchor_y = y - anchor_spec.client_offset[1]
            left, top = max(0, anchor_x - 8), max(0, anchor_y - 8)
            image = decode_frame(frame)[top:anchor_y + 40, left:anchor_x + 40]
            try:
                found = locate_anchor(image, anchor_spec, base_dir=root)
            except (ValueError, RuntimeError):
                return False
            return (found.client_roi[0] + left, found.client_roi[1] + top) == (x, y)

        input_service = HidInput(open_dongle, args.hid_host, (capture.width, capture.height),
                                 args.roi, find_cursor, wait_for_cursor)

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
                frame = capture.get_frame()
                available = frame is not None
                input_state = input_service.health() if input_service else {"connected": False, "coordinates": False}
                if input_service:
                    input_state["window_verified"] = window_matches_roi(frame)
                self._respond(200 if available else 503, "application/json", json.dumps({
                    "status": "ok" if available else "unavailable", "video": available,
                    "input": input_state["connected"], "input_state": input_state,
                    "input_protocol": 2 if input_service else None,
                    "machine_id": args.machine_id, "slot_id": args.slot_id, "roi": args.roi,
                }).encode())
                return
            segments = request.path.split("/")
            if (len(segments) != 5 or segments[1:3] != ["api", "machines"]
                    or unquote(segments[3]) != args.machine_id or segments[4] != "frame"):
                self.send_error(404)
                return
            params = parse_qs(request.query)
            slot = params.get("slot_id", [None])[0]
            if slot is not None and slot != args.slot_id:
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
            image = crop_frame(frame, slot)
            if scale != 1:
                height, width = image.shape[:2]
                image = cv2.resize(image, (max(1, round(width * scale)), max(1, round(height * scale))),
                                   interpolation=cv2.INTER_AREA)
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
            if (len(segments) != 5 or segments[1:3] != ["api", "machines"]
                    or unquote(segments[3]) != args.machine_id or segments[4] != "batch"):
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
                if batch.slot_id is not None and batch.slot_id != args.slot_id:
                    self.send_error(404, "Unknown slot")
                    return
                if input_service is None:
                    raise InputUnavailable("Input is disabled")
                if batch.source == "auto" and batch.slot_id is not None and not window_matches_roi(capture.get_frame()):
                    raise InputUnavailable("Game window no longer matches the calibrated HDMI slot")
                if not 0 <= batch.diff_threshold <= 255 or not 0 <= batch.verify_timeout_ms <= 5000:
                    raise ValueError("Invalid frame verification options")
                before = capture.get_frame() if batch.verify_change else None
                if batch.verify_change and before is None:
                    raise InputUnavailable("No current frame to verify input")
                result = input_service.execute(batch)
                if result["ok"] and (batch.verify_change or batch.return_frame):
                    current = capture.get_frame()
                    if before is not None:
                        baseline = crop_frame(before, batch.slot_id)
                        deadline = time.monotonic() + batch.verify_timeout_ms / 1000
                        sequence = before.sequence
                        result["screen_changed"] = False
                        while time.monotonic() < deadline:
                            sample = capture.get_frame(after=sequence, timeout=max(0, deadline - time.monotonic()))
                            if sample is None:
                                break
                            current = sample
                            sequence = sample.sequence
                            if cv2.absdiff(baseline, crop_frame(sample, batch.slot_id)).mean() >= batch.diff_threshold:
                                result["screen_changed"] = True
                                break
                    if batch.return_frame and current is not None:
                        ok, encoded = cv2.imencode(".jpg", crop_frame(current, batch.slot_id))
                        if ok:
                            result["frame_b64"] = base64.b64encode(encoded).decode("ascii")
            except (ValidationError, ValueError) as error:
                self._respond(400, "application/json", json.dumps({"detail": str(error)}).encode())
            except (InputUnavailable, OSError) as error:
                self._respond(409, "application/json", json.dumps({"detail": str(error)}).encode())
            else:
                self._respond(200, "application/json", json.dumps(result).encode())

        def log_message(self, format: str, *args) -> None:
            if args[1] != "200":
                super().log_message(format, *args)

    if args.roi:
        x, y, width, height = args.roi
        if not args.slot_id or min(x, y) < 0 or min(width, height) <= 0 or (
            x + width > capture.width or y + height > capture.height
        ):
            raise ValueError("ROI requires --slot-id and must fit within the capture frame")
    try:
        with CaptureServer(("127.0.0.1", args.port), Handler) as server:
            print(f"capture_center listening at http://127.0.0.1:{server.server_port}", flush=True)
            server.serve_forever()
    finally:
        if dongle is not None:
            with input_service.lock:
                dongle.close()


def _probe(capture: Capture, seconds: float) -> None:
    started = time.monotonic_ns()
    deadline = time.monotonic() + seconds
    first = capture.get_frame(timeout=min(8, seconds))
    if first is None:
        raise RuntimeError("No frame received. " + " ".join(list(capture.errors.copy())[-4:]))
    frame = first
    intervals = []
    while time.monotonic() < deadline:
        current = capture.get_frame(after=frame.sequence, timeout=max(0, deadline - time.monotonic()))
        if current is None:
            break
        intervals.append((current.received_ns - frame.received_ns) / 1e6)
        frame = current
    if not intervals or capture.get_frame() is None:
        raise RuntimeError("Capture did not deliver a continuous sample window")
    print(json.dumps({
        "width": capture.width, "height": capture.height, "input_format": "mjpeg", "output_format": "nv12",
        "received_frames": len(intervals) + 1,
        "capture_fps": round((frame.sequence - first.sequence) * 1e9 / (frame.received_ns - first.received_ns), 2),
        "overwritten_frames": frame.sequence - first.sequence - len(intervals),
        "first_frame_ms": round((first.received_ns - started) / 1e6, 2),
        "interval_p95_ms": round(statistics.quantiles(intervals, n=100, method="inclusive")[94], 2)
        if len(intervals) > 1 else round(intervals[0], 2),
    }))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ffmpeg", type=Path, required=True)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list-devices")
    probe = commands.add_parser("probe")
    probe.add_argument("--seconds", type=float, default=30)
    serve = commands.add_parser("serve")
    serve.add_argument("--machine-id", required=True)
    serve.add_argument("--slot-id")
    serve.add_argument("--roi", nargs=4, type=int, metavar=("X", "Y", "WIDTH", "HEIGHT"))
    serve.add_argument("--port", type=int, default=8810)
    serve.add_argument("--hid-serial", default=os.environ.get("CAPTURE_HID_SERIAL"))
    serve.add_argument("--hid-host", default=os.environ.get("CAPTURE_HID_HOST"))
    serve.add_argument("--desktop-cursor-template", type=Path, default=os.environ.get("CAPTURE_CURSOR_TEMPLATE"))
    serve.add_argument("--desktop-cursor-mask", type=Path, default=os.environ.get("CAPTURE_CURSOR_MASK"))
    for command in (probe, serve):
        command.add_argument("--device", required=True)
        command.add_argument("--width", type=int, default=1920)
        command.add_argument("--height", type=int, default=1080)
        command.add_argument("--fps", type=int, default=60)
    args = parser.parse_args(argv)
    if not args.ffmpeg.is_absolute() or not args.ffmpeg.is_file():
        parser.error("--ffmpeg must be an absolute path to an existing executable")
    if args.command == "probe" and (not math.isfinite(args.seconds) or not 1 <= args.seconds <= 3600):
        parser.error("--seconds must be between 1 and 3600")
    try:
        if args.command == "list-devices":
            print(json.dumps([{"name": name, "id": device} for name, device in list_devices(args.ffmpeg)]))
        else:
            with Capture(args.ffmpeg, args.device, args.width, args.height, args.fps) as capture:
                if args.command == "probe":
                    _probe(capture, args.seconds)
                else:
                    _serve(args, capture)
    except KeyboardInterrupt:
        return 0
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as error:
        parser.exit(1, f"{error}\n")
    return 0


if __name__ == "__main__":
    if hasattr(signal, "SIGBREAK"):
        signal.signal(signal.SIGBREAK, signal.default_int_handler)
    raise SystemExit(main())
