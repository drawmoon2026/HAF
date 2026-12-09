from contextlib import nullcontext
from types import SimpleNamespace

import pytest

from capture_center.input import HidInput, InputUnavailable
from rdp_center.core.models import ActionBatchReq


class Dongle:
    def __init__(self):
        self.address = "target"
        self.moves = []
        self.clicks = []

    def hosts(self):
        return [SimpleNamespace(address=self.address, connected=True)]

    def status(self):
        return {"sec": "2"}

    def move(self, x, y):
        self.moves.append((x, y))

    def hold(self, x, y, duration, *, button):
        self.clicks.append((x, y, duration, button))


def test_slot_click_follows_multiple_points_and_checks_landing(monkeypatch):
    monkeypatch.setattr("capture_center.input.time.sleep", lambda _: None)
    dongle = Dongle()
    input_service = HidInput(lambda: nullcontext(dongle), "target", (101, 101),
                             (10, 20, 81, 71), lambda: (10, 20), lambda _: (90, 90))
    batch = ActionBatchReq(slot_id="slot", actions=[{"type": "click", "x": 80, "y": 70}])
    input_service.execute(batch)
    assert len(set(dongle.moves)) > 2
    assert dongle.moves[-1] == (0.9, 0.9)
    assert dongle.clicks == [(0.9, 0.9, 65, "left")]


def test_wrong_host_and_missing_cursor_never_move(monkeypatch):
    monkeypatch.setattr("capture_center.input.time.sleep", lambda _: None)
    dongle = Dongle()
    input_service = HidInput(lambda: nullcontext(dongle), "other", (101, 101),
                             (0, 0, 101, 101), lambda: None, lambda: None)
    batch = ActionBatchReq(slot_id="slot", actions=[{"type": "click", "x": 70, "y": 70}])
    with pytest.raises(InputUnavailable, match="host"):
        input_service.execute(batch)
    dongle.address = "other"
    with pytest.raises(InputUnavailable, match="cursor"):
        input_service.execute(batch)
    assert dongle.moves == dongle.clicks == []


def test_paired_mouse_actions_execute_one_press_at_the_observed_position(monkeypatch):
    monkeypatch.setattr("capture_center.input.time.sleep", lambda _: None)
    dongle = Dongle()
    input_service = HidInput(lambda: nullcontext(dongle), "target", (101, 101),
                             (0, 0, 101, 101), lambda: (30, 45), lambda: None)
    batch = ActionBatchReq(slot_id="slot", actions=[
        {"type": "mouse_down", "button": "right", "wait_ms": 140},
        {"type": "mouse_up", "button": "right"},
    ])
    assert input_service.execute(batch) == {"ok": True, "executed": 2}
    assert not dongle.moves
    assert dongle.clicks == [(0.3, 0.45, 140, "right")]
    with pytest.raises(ValueError, match="matching release"):
        input_service.execute(batch.model_copy(update={"actions": batch.actions[:1]}))
    assert len(dongle.clicks) == 1


def test_precise_move_corrects_observed_offset_before_click(monkeypatch):
    monkeypatch.setattr("capture_center.input.time.sleep", lambda _: None)
    dongle = Dongle()
    positions = iter([(64, 64), (60, 60)])
    input_service = HidInput(lambda: nullcontext(dongle), "target", (101, 101),
                             (0, 0, 101, 101), lambda: (20, 20), lambda _: next(positions))
    batch = ActionBatchReq(slot_id="slot", actions=[{"type": "click", "x": 60, "y": 60}])
    result = input_service.execute(batch)
    assert result["servo"][0]["final_cmd_xy"] == [56, 56]
    assert result["servo"][0]["final_cursor_xy"] == [60, 60]
    assert dongle.clicks == [(0.56, 0.56, 65, "left")]


def test_precise_click_retries_an_improving_offset_without_widening_tolerance(monkeypatch):
    monkeypatch.setattr("capture_center.input.time.sleep", lambda _: None)
    dongle = Dongle()
    observations = iter([(80, 69), (60, 53), (60, 59)])
    input_service = HidInput(lambda: nullcontext(dongle), "target", (101, 101),
                             (0, 0, 101, 101), lambda: (20, 20), lambda _: next(observations))
    batch = ActionBatchReq(slot_id="slot", actions=[{"type": "click_in_bounds", "x": 60, "y": 60}])
    result = input_service.execute(batch)
    assert result["servo"][0]["final_cmd_xy"] == [40, 58]
    assert result["servo"][0]["final_cursor_xy"] == [60, 59]
    assert dongle.clicks == [(0.4, 0.58, 65, "left")]


@pytest.mark.parametrize("cursor_xy, should_click", [((50, 43), True), ((50, 41), False)])
def test_click_obeys_row_rectangle_instead_of_center_radius(monkeypatch, cursor_xy, should_click):
    monkeypatch.setattr("capture_center.input.time.sleep", lambda _: None)
    dongle = Dongle()
    service = HidInput(lambda: nullcontext(dongle), "target", (101, 101),
                       (0, 0, 101, 101), lambda: (20, 20), lambda _: cursor_xy)
    batch = ActionBatchReq(slot_id="slot", actions=[
        {"type": "move", "x": 50, "y": 50},
        {"type": "click_current_if_inside", "x": 40, "y": 42, "end_x": 70, "end_y": 59, "hold_ms": 150},
    ])
    assert service.execute(batch)["ok"] is should_click
    assert dongle.clicks == ([(0.5, 0.5, 150, "left")] if should_click else [])


def test_rectangle_click_rechecks_after_correcting_a_near_miss(monkeypatch):
    monkeypatch.setattr("capture_center.input.time.sleep", lambda _: None)
    dongle = Dongle()
    observed = iter([(50, 96), (53, 49)])
    service = HidInput(lambda: nullcontext(dongle), "target", (101, 101),
                       (0, 0, 101, 101), lambda: (20, 20), lambda _: next(observed))
    batch = ActionBatchReq(slot_id="slot", actions=[
        {"type": "move", "x": 50, "y": 50},
        {"type": "click_current_if_inside", "x": 40, "y": 42, "end_x": 70, "end_y": 59, "hold_ms": 150},
    ])
    assert service.execute(batch)["ok"]
    assert dongle.clicks == [(0.55, 0.04, 150, "left")]
