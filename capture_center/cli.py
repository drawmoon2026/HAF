"""Command-line entry for HDMI DirectShow video diagnostics and HDMI + BLE HID loopback service."""

from __future__ import annotations

import argparse
import json
import math
import os
from pathlib import Path
import signal
import statistics
import subprocess
import time
from typing import Any

import yaml

from capture_center.ble_dongle import BleDongleSession
from capture_center.ble_hid_input import BleHidInputController
from capture_center.frame_vision import HdmiFrameVision
from capture_center.hdmi_video import HdmiVideoCapture, list_dshow_video_devices
from capture_center.http_server import create_hdmi_hid_server


def _run_probe(capture: HdmiVideoCapture, seconds: float) -> None:
    started_ns = time.monotonic_ns()
    deadline = time.monotonic() + seconds
    first = capture.get_frame(timeout=min(8.0, seconds))
    if first is None:
        raise RuntimeError("No frame received. " + " ".join(list(capture.errors.copy())[-4:]))
    frame = first
    intervals_ms: list[float] = []
    while time.monotonic() < deadline:
        current = capture.get_frame(after=frame.sequence, timeout=max(0.0, deadline - time.monotonic()))
        if current is None:
            break
        intervals_ms.append((current.received_ns - frame.received_ns) / 1e6)
        frame = current
    if not intervals_ms or capture.get_frame() is None:
        raise RuntimeError("Capture did not deliver a continuous sample window")
    p95_ms = (
        round(statistics.quantiles(intervals_ms, n=100, method="inclusive")[94], 2)
        if len(intervals_ms) > 1
        else round(intervals_ms[0], 2)
    )
    print(
        json.dumps(
            {
                "width": capture.width,
                "height": capture.height,
                "input_format": "mjpeg",
                "output_format": "nv12",
                "received_frames": len(intervals_ms) + 1,
                "capture_fps": round(
                    (frame.sequence - first.sequence) * 1e9 / (frame.received_ns - first.received_ns),
                    2,
                ),
                "overwritten_frames": frame.sequence - first.sequence - len(intervals_ms),
                "first_frame_ms": round((first.received_ns - started_ns) / 1e6, 2),
                "interval_p95_ms": p95_ms,
            }
        )
    )


def _run_serve(args: argparse.Namespace, capture: HdmiVideoCapture) -> None:
    has_ble = bool(args.hid_serial or args.hid_host)
    if has_ble and (not args.hid_serial or not args.hid_host):
        raise ValueError("AirHand BLE HID requires both --hid-serial and --hid-host")

    vision = HdmiFrameVision(
        capture,
        roi=args.roi,
        desktop_cursor_template=args.desktop_cursor_template,
        desktop_cursor_mask=args.desktop_cursor_mask,
        enable_cursor_and_anchor=has_ble,
    )
    dongle_session: BleDongleSession | None = None
    input_controller: BleHidInputController | None = None
    if has_ble:
        dongle_session = BleDongleSession(args.hid_serial)
        input_controller = BleHidInputController(
            dongle_session.open,
            args.hid_host,
            (capture.width, capture.height),
            args.roi,
            vision.find_cursor,
            vision.wait_for_cursor,
        )

    try:
        with create_hdmi_hid_server(
            host="127.0.0.1",
            port=args.port,
            capture=capture,
            vision=vision,
            machine_id=args.machine_id,
            slot_id=args.slot_id,
            roi=args.roi,
            input_controller=input_controller,
        ) as server:
            print(f"capture_center (hdmi_hid) listening at http://127.0.0.1:{server.server_port}", flush=True)
            server.serve_forever()
    finally:
        if dongle_session is not None and input_controller is not None:
            with input_controller.lock:
                dongle_session.close()


def _run_diagnose_pointer(args: argparse.Namespace, capture: HdmiVideoCapture) -> None:
    if not args.hid_serial or not args.hid_host:
        raise ValueError("diagnose-pointer requires both --hid-serial and --hid-host")
    vision = HdmiFrameVision(
        capture,
        roi=args.roi,
        desktop_cursor_template=args.desktop_cursor_template,
        desktop_cursor_mask=args.desktop_cursor_mask,
        enable_cursor_and_anchor=True,
    )
    dongle_session = BleDongleSession(args.hid_serial)
    controller = BleHidInputController(
        dongle_session.open,
        args.hid_host,
        (capture.width, capture.height),
        args.roi,
        vision.find_cursor,
        vision.wait_for_cursor,
    )
    try:
        report = controller.diagnose_grid(
            slot_id=args.slot_id,
            margin_px=args.margin_px,
            tolerance_px=args.tolerance_px,
        )
        print(json.dumps(report, ensure_ascii=False, indent=2))
    finally:
        with controller.lock:
            dongle_session.close()


def _apply_yaml_defaults(args: argparse.Namespace) -> None:
    cfg_path: Path | None = getattr(args, "config", None)
    if cfg_path is None:
        return
    data: dict[str, Any] = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}
    for key, value in data.items():
        if hasattr(args, key) and getattr(args, key) is None and value is not None:
            setattr(args, key, Path(value) if key.endswith(("ffmpeg", "template", "mask")) else value)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, help="Optional YAML config file for HDMI + BLE HID settings")
    parser.add_argument("--ffmpeg", type=Path, default=os.environ.get("CAPTURE_FFMPEG") and Path(os.environ["CAPTURE_FFMPEG"]))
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
    serve.add_argument("--desktop-cursor-template", type=Path, default=os.environ.get("CAPTURE_CURSOR_TEMPLATE") and Path(os.environ["CAPTURE_CURSOR_TEMPLATE"]))
    serve.add_argument("--desktop-cursor-mask", type=Path, default=os.environ.get("CAPTURE_CURSOR_MASK") and Path(os.environ["CAPTURE_CURSOR_MASK"]))
    diag = commands.add_parser("diagnose-pointer")
    diag.add_argument("--slot-id")
    diag.add_argument("--roi", nargs=4, type=int, metavar=("X", "Y", "WIDTH", "HEIGHT"))
    diag.add_argument("--margin-px", type=int, default=120)
    diag.add_argument("--tolerance-px", type=float, default=3.0)
    diag.add_argument("--hid-serial", default=os.environ.get("CAPTURE_HID_SERIAL"))
    diag.add_argument("--hid-host", default=os.environ.get("CAPTURE_HID_HOST"))
    diag.add_argument("--desktop-cursor-template", type=Path, default=os.environ.get("CAPTURE_CURSOR_TEMPLATE") and Path(os.environ["CAPTURE_CURSOR_TEMPLATE"]))
    diag.add_argument("--desktop-cursor-mask", type=Path, default=os.environ.get("CAPTURE_CURSOR_MASK") and Path(os.environ["CAPTURE_CURSOR_MASK"]))
    for sub in (probe, serve, diag):
        sub.add_argument("--device", required=True)
        sub.add_argument("--width", type=int, default=1920)
        sub.add_argument("--height", type=int, default=1080)
        sub.add_argument("--fps", type=int, default=60)

    args = parser.parse_args(argv)
    _apply_yaml_defaults(args)
    if args.ffmpeg is None or not args.ffmpeg.is_absolute() or not args.ffmpeg.is_file():
        parser.error("--ffmpeg must be an absolute path to an existing executable")
    if args.command == "probe" and (not math.isfinite(args.seconds) or not 1 <= args.seconds <= 3600):
        parser.error("--seconds must be between 1 and 3600")
    try:
        if args.command == "list-devices":
            print(json.dumps([{"name": name, "id": device} for name, device in list_dshow_video_devices(args.ffmpeg)]))
        else:
            with HdmiVideoCapture(args.ffmpeg, args.device, args.width, args.height, args.fps) as capture:
                if args.command == "probe":
                    _run_probe(capture, args.seconds)
                elif args.command == "diagnose-pointer":
                    _run_diagnose_pointer(args, capture)
                else:
                    _run_serve(args, capture)
    except KeyboardInterrupt:
        return 0
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as error:
        parser.exit(1, f"{error}\n")
    return 0


if __name__ == "__main__":
    if hasattr(signal, "SIGBREAK"):
        signal.signal(signal.SIGBREAK, signal.default_int_handler)
    raise SystemExit(main())
