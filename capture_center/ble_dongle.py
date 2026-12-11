"""AirHand USB-serial to BLE HID dongle session management."""

from __future__ import annotations

from contextlib import contextmanager
from itertools import cycle
import os
import sys
import time
from typing import Any, Final, Iterator

from capture_center.ble_hid_input import BleHidUnavailable

_STATUS_RETRY_DELAY_SEC: Final[float] = 0.15


def _build_airhand_dongle_class() -> type[Any]:
    from airhand import Dongle, DongleLost

    class AirhandBleDongle(Dongle):
        """AirHand USB serial wrapper handling firmware 0.1.6 request-ID rollover and read-only status retry."""

        def __init__(self, **options: Any) -> None:
            self.trace_requests: dict[int, tuple[str, float]] | None = (
                {} if os.environ.get("CAPTURE_HID_TRACE") == "1" else None
            )
            super().__init__(**options)
            if self.identity.split()[:2] == ["airhand", "0.1.6"]:
                # Firmware 0.1.6 has a fixed-width status reply buffer: once uptime_s
                # reaches 6 digits (>= 100,000s / ~27.7h), even 2-digit request IDs (>=10)
                # overflow and get dropped. Cycle through all 9 single-digit IDs (9 > 8
                # reply history) starting at 3 after init's version(1)/mode(2).
                self._ids = cycle((3, 4, 5, 6, 7, 8, 9, 1, 2))

        def _send(self, words: list[str]) -> int:
            started = time.monotonic()
            request_id = int(super()._send(words))
            if self.trace_requests is not None:
                self.trace_requests[request_id] = (words[0], started)
            return request_id

        def _read_reply(self, request_id: int, wait_s: float) -> Any:
            if self.trace_requests is None:
                return super()._read_reply(request_id, wait_s)
            command, started = self.trace_requests.pop(request_id)
            outcome = "io_error"
            try:
                reply = super()._read_reply(request_id, wait_s)
                outcome = reply[0] if reply is not None else "timeout"
                return reply
            finally:
                elapsed_ms = round((time.monotonic() - started) * 1000.0, 1)
                print(
                    f"airhand id={request_id} cmd={command} result={outcome} ms={elapsed_ms}",
                    file=sys.stderr,
                    flush=True,
                )

        def status(self) -> dict[str, Any]:
            try:
                return dict(super().status())
            except DongleLost:
                # Only retry the read-only status query, never a keyboard or mouse report.
                time.sleep(_STATUS_RETRY_DELAY_SEC)
                return dict(super().status())

    return AirhandBleDongle


class BleDongleSession:
    """Persistent USB serial session avoiding pointer reset during health polling."""

    def __init__(self, serial_number: str, *, dongle_factory: Any = None) -> None:
        if not serial_number or not serial_number.strip():
            raise ValueError("AirHand BLE HID requires a non-empty USB serial number")
        self.serial_number = serial_number.strip()
        self._dongle_factory = dongle_factory
        self._dongle: Any = None

    @contextmanager
    def open(self) -> Iterator[Any]:
        from airhand import AirhandError, DongleLost

        try:
            if self._dongle is None:
                factory = self._dongle_factory or _build_airhand_dongle_class()
                self._dongle = factory(serial=self.serial_number)
            yield self._dongle
        except DongleLost as error:
            self.close()
            raise BleHidUnavailable(str(error)) from error
        except AirhandError as error:
            raise BleHidUnavailable(str(error)) from error

    def close(self) -> None:
        if self._dongle is not None:
            try:
                self._dongle.close()
            finally:
                self._dongle = None
