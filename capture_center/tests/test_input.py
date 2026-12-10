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


def test_edge_touching_hitbox_and_precise_move_correction_and_key_aliases(monkeypatch):
    from capture_center.ble_hid_input import BleHidInputController, normalize_ble_hid_key

    monkeypatch.setattr("capture_center.ble_hid_input.time.sleep", lambda _: None)
    dongle = Dongle()
    sent_keys = []
    dongle.key = lambda combo: sent_keys.append(combo)

    # 1) Key alias normalization (X11/RDP -> AirHand BLE HID table)
    assert normalize_ble_hid_key("Page_Up") == "pageup"
    assert normalize_ble_hid_key("prior") == "pageup"
    assert normalize_ble_hid_key("Back_Space") == "backspace"
    assert normalize_ble_hid_key("LAlt+G") == "alt+g"

    # 2) Right/bottom edge-touching HitBox (end_x == 1024, end_y == 768) + precise=True move near-miss recovery
    # ROI is (100, 100, 1024, 768), so slot (1010, 160) -> HDMI frame (1110, 260).
    # Move(precise=True) lands at HDMI (1110, 260); then click_current_if_inside checks slot [980, 150, 1024, 175]
    # = HDMI [1080, 250, 1124, 275]: first wait_for_cursor observes near-miss HDMI (1110, 280) outside y<275,
    # micro-corrects using preserved final_cmd_xy, second wait_for_cursor lands inside at HDMI (1102, 262)!
    observed = iter([(1110, 260), (1110, 280), (1102, 262)])
    controller = BleHidInputController(
        lambda: nullcontext(dongle),
        "target",
        (1920, 1080),
        (100, 100, 1024, 768),
        lambda: (200, 200),
        lambda _: next(observed),
    )
    batch = ActionBatchReq(
        slot_id="pc04-main",
        actions=[
            {"type": "move", "x": 1010, "y": 160, "precise": True, "tolerance_px": 4},
            {"type": "click_current_if_inside", "x": 980, "y": 150, "end_x": 1024, "end_y": 175, "hold_ms": 120},
            {"type": "hotkey", "keys": ["LAlt", "G"]},
            {"type": "key_press", "key": "Back_Space"},
        ],
    )
    res = controller.execute(batch)
    assert res["ok"] is True
    assert res["executed"] == 4
    assert len(dongle.clicks) == 1
    assert sent_keys == ["alt+g", "backspace"]


def test_return_reason_alignment_and_release_all(monkeypatch):
    from capture_center.ble_hid_input import BleHidInputController

    monkeypatch.setattr("capture_center.ble_hid_input.time.sleep", lambda _: None)
    dongle = Dongle()
    released = []
    dongle.release_all = lambda: released.append(True)

    # 1) click_in_bounds exceeding tolerance returns cursor_outside_click_area (aligned with ClusterManager)
    controller = BleHidInputController(
        lambda: nullcontext(dongle),
        "target",
        (1920, 1080),
        (100, 100, 1024, 768),
        lambda: (200, 200),
        lambda _: (500, 500),
    )
    out_bounds = controller.execute(
        ActionBatchReq(
            slot_id="pc04-main",
            actions=[{"type": "click_in_bounds", "x": 100, "y": 100, "tolerance_px": 3}],
        )
    )
    assert out_bounds["ok"] is False
    assert out_bounds["reason"] == "cursor_outside_click_area"
    assert out_bounds["servo"][0]["converged"] is False

    # 2) click_current_if_inside outside rectangle returns cursor_not_inside
    out_rect = controller.execute(
        ActionBatchReq(
            slot_id="pc04-main",
            actions=[{"type": "click_current_if_inside", "x": 10, "y": 10, "end_x": 40, "end_y": 40}],
        )
    )
    assert out_rect == {"ok": False, "reason": "cursor_not_inside", "executed": 0}

    # 3) Hot-reconfigure ROI + release_all
    controller.configure_slot(roi=(200, 150, 1024, 768))
    assert controller.roi == (200, 150, 1024, 768)
    assert controller.release_all() == {"ok": True}
    assert released == [True]


def test_ble_hid_unavailable_fine_grained_reasons(monkeypatch):
    import pytest
    from capture_center.ble_hid_input import BleHidInputController, BleHidUnavailable

    monkeypatch.setattr("capture_center.ble_hid_input.time.sleep", lambda _: None)
    dongle = Dongle()

    # 1) cursor_not_found when find_cursor returns None
    c_no_cursor = BleHidInputController(
        lambda: nullcontext(dongle),
        "target",
        (1920, 1080),
        (100, 100, 1024, 768),
        lambda: None,
        lambda _: None,
    )
    with pytest.raises(BleHidUnavailable) as e1:
        c_no_cursor.execute(ActionBatchReq(slot_id="pc04-main", actions=[{"type": "click", "x": 100, "y": 100}]))
    assert e1.value.reason == "cursor_not_found"

    # 2) cursor_outside_target when cursor stays offset from target
    c_offset = BleHidInputController(
        lambda: nullcontext(dongle),
        "target",
        (1920, 1080),
        (100, 100, 1024, 768),
        lambda: (200, 200),
        lambda _: (200, 210),
    )
    with pytest.raises(BleHidUnavailable) as e2:
        c_offset.execute(ActionBatchReq(slot_id="pc04-main", actions=[{"type": "click", "x": 100, "y": 100, "tolerance_px": 3}]))
    assert e2.value.reason == "cursor_outside_target"
    assert e2.value.diagnostics["dy"] == 10

    # 3) ble_disconnected when host is wrong
    c_wrong_host = BleHidInputController(
        lambda: nullcontext(dongle),
        "other-host",
        (1920, 1080),
        (100, 100, 1024, 768),
        lambda: (200, 200),
        lambda _: (200, 200),
    )
    with pytest.raises(BleHidUnavailable) as e3:
        c_wrong_host.execute(ActionBatchReq(slot_id="pc04-main", actions=[{"type": "key_press", "key": "F9"}]))
    assert e3.value.reason == "ble_disconnected"


def test_diagnose_grid_reports_bias_and_errors(monkeypatch):
    from capture_center.ble_hid_input import BleHidInputController

    monkeypatch.setattr("capture_center.ble_hid_input.time.sleep", lambda _: None)
    dongle = Dongle()
    state = {"cursor": (300, 300)}

    def _move(fx, fy):
        # Simulate fixed (+2, -1) hardware bias on absolute landing
        x = round(fx * 1919) + 2
        y = round(fy * 1079) - 1
        state["cursor"] = (x, y)

    dongle.move = _move
    controller = BleHidInputController(
        lambda: nullcontext(dongle),
        "target",
        (1920, 1080),
        (100, 100, 1024, 768),
        lambda: state["cursor"],
        lambda _: state["cursor"],
    )
    report = controller.diagnose_grid(slot_id="pc04-main", margin_px=120, tolerance_px=3.0)
    assert report["ok"] is True
    assert report["total_points"] == 9
    assert report["converged_points"] == 9
    assert report["max_error_px"] <= 3.0
    assert len(dongle.clicks) == 0  # Strictly zero clicks!


def test_click_hitbox_accepts_inside_and_rejects_outside(monkeypatch):
    from capture_center.ble_hid_input import BleHidInputController

    monkeypatch.setattr("capture_center.ble_hid_input.time.sleep", lambda _: None)
    dongle = Dongle()

    # 1) HitBox [400, 300, 120, 36] in slot -> desktop [500, 400, 620, 436)
    #    Aim at (460, 318), observed cursor lands at slot (460, 326) (dy=+8px from aim, STILL INSIDE HitBox!) -> ACCEPTED!
    c_inside = BleHidInputController(
        lambda: nullcontext(dongle),
        "target",
        (1920, 1080),
        (100, 100, 1024, 768),
        lambda: (200, 200),
        lambda _: (560, 426),  # slot (460, 326), inside [400, 300, 120, 36]
    )
    res_ok = c_inside.execute(
        ActionBatchReq(
            slot_id="pc04-main",
            actions=[{"type": "click_hitbox", "x": 460, "y": 318, "hitbox": [400, 300, 120, 36], "hold_ms": 100}],
        )
    )
    assert res_ok["ok"] is True
    assert len(dongle.clicks) == 1

    # 2) Cursor lands outside HitBox (slot (390, 318) < 400) -> rejected with cursor_outside_click_area (NO click sent!)
    c_outside = BleHidInputController(
        lambda: nullcontext(dongle),
        "target",
        (1920, 1080),
        (100, 100, 1024, 768),
        lambda: (200, 200),
        lambda _: (490, 418),  # slot (390, 318), outside left=400
    )
    res_miss = c_outside.execute(
        ActionBatchReq(
            slot_id="pc04-main",
            actions=[{"type": "click_hitbox", "x": 460, "y": 318, "hitbox": [400, 300, 120, 36], "hold_ms": 100}],
        )
    )
    assert res_miss["ok"] is False
    assert res_miss["reason"] == "cursor_outside_click_area"
    assert len(dongle.clicks) == 1  # No extra click sent!
