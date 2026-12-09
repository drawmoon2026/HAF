"""Validate the capture binding before starting business telemetry."""

import os
from pathlib import Path

import httpx
import yaml

from rdp_center.sdk import RdpCenterClient


def main() -> int:
    account_id = os.environ["HAF_CAPTURE_BIZ_ACCOUNT"]
    url = os.environ["HAF_CAPTURE_BIZ_URL"]
    config = yaml.safe_load(Path("biz_center/config/accounts.yaml").read_text(encoding="utf-8"))
    account = next((item for item in config["accounts"] if item["account_id"] == account_id), None)
    if account is None:
        raise SystemExit(f"Unknown account: {account_id}")
    try:
        with RdpCenterClient(url, timeout=3) as client:
            frame = client.get_frame_bgr(account["machine_id"], slot_id=account["slot_id"])
    except (httpx.HTTPError, RuntimeError) as error:
        raise SystemExit(f"Could not read a frame from {url}: {error}") from error
    height, width = frame.shape[:2]
    if (width, height) != (1024, 768):
        raise SystemExit(f"Expected a 1024x768 game frame, received {width}x{height}. Set the capture server ROI.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
