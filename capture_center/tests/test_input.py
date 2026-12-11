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


def test_linear_precompensation_fits_synthetic_affine_offset(monkeypatch):
    from capture_center.ble_hid_input import BleHidInputController

    monkeypatch.setattr("capture_center.ble_hid_input.time.sleep", lambda _: None)
    dongle = Dongle()
    controller = BleHidInputController(
        lambda: nullcontext(dongle),
        "60:ff:9e:99:b9:ea",
        (1920, 1080),
        (100, 100, 1024, 768),
        lambda: (300, 300),
        lambda _: (300, 300),
    )

    # Synthetic affine distortion: obs_x = 1.05 * cmd_x + 10, obs_y = cmd_y - 24
    for cmd_xy in ((300, 300), (612, 484), (920, 220)):
        obs_xy = (round(1.05 * cmd_xy[0] + 10), cmd_xy[1] - 24)
        controller._record_hid_sample(cmd_xy, obs_xy)

    assert len(controller._hid_cal_samples) == 3

    for target_obs in ((400, 350), (750, 500), (1050, 700)):
        pred_cmd = controller._predict_command_xy(target_obs)
        expected_cmd_x = (target_obs[0] - 10) / 1.05
        expected_cmd_y = target_obs[1] + 24
        assert abs(pred_cmd[0] - expected_cmd_x) <= 2.0
        assert abs(pred_cmd[1] - expected_cmd_y) <= 2.0


def test_hid_calibration_samples_persist_and_reload(tmp_path, monkeypatch):
    import json
    from capture_center.ble_hid_input import BleHidInputController

    monkeypatch.setattr("capture_center.ble_hid_input.time.sleep", lambda _: None)
    cache_file = tmp_path / "nested" / "hid_cal.json"
    dongle = Dongle()

    c1 = BleHidInputController(
        lambda: nullcontext(dongle),
        "60:FF:9E:99:B9:EA",
        (1920, 1080),
        (100, 100, 1024, 768),
        lambda: (300, 300),
        lambda _: (300, 300),
        calibration_cache_path=cache_file,
    )
    samples = [
        ((300, 300), (325, 276)),
        ((612, 484), (653, 460)),
        ((920, 220), (976, 196)),
    ]
    for cmd_xy, obs_xy in samples:
        c1._record_hid_sample(cmd_xy, obs_xy)

    assert cache_file.is_file()
    raw = json.loads(cache_file.read_text(encoding="utf-8"))
    assert "60:ff:9e:99:b9:ea" in raw["hosts"]
    assert raw["hosts"]["60:ff:9e:99:b9:ea"]["desktop_wh"] == [1920, 1080]
    assert len(raw["hosts"]["60:ff:9e:99:b9:ea"]["samples"]) == 3

    # Reload on a fresh instance with matching host + desktop_wh
    c2 = BleHidInputController(
        lambda: nullcontext(dongle),
        "60:ff:9e:99:b9:ea",
        (1920, 1080),
        (100, 100, 1024, 768),
        lambda: (300, 300),
        lambda _: (300, 300),
        calibration_cache_path=cache_file,
    )
    assert c2._hid_cal_samples == samples
    assert c2._predict_command_xy((800, 500)) == c1._predict_command_xy((800, 500))

    # Mismatched desktop_wh or different host must NOT load stale samples
    c_diff_res = BleHidInputController(
        lambda: nullcontext(dongle),
        "60:ff:9e:99:b9:ea",
        (1280, 720),
        None,
        lambda: (300, 300),
        lambda _: (300, 300),
        calibration_cache_path=cache_file,
    )
    assert c_diff_res._hid_cal_samples == []

    c_other_host = BleHidInputController(
        lambda: nullcontext(dongle),
        "aa:bb:cc:dd:ee:ff",
        (1920, 1080),
        None,
        lambda: (300, 300),
        lambda _: (300, 300),
        calibration_cache_path=cache_file,
    )
    assert c_other_host._hid_cal_samples == []


def test_warmup_linear_compensation_zero_click_populates_samples(tmp_path, monkeypatch):
    from capture_center.ble_hid_input import BleHidInputController

    monkeypatch.setattr("capture_center.ble_hid_input.time.sleep", lambda _: None)
    cache_file = tmp_path / "hid_cal.json"
    dongle = Dongle()
    dongle.address = "60:ff:9e:99:b9:ea"
    state = {"cursor": (250, 250)}

    def _affine_move(fx, fy):
        cmd_x = round(fx * 1919)
        cmd_y = round(fy * 1079)
        obs_x = max(0, min(1919, round(1.05 * cmd_x + 10)))
        obs_y = max(0, min(1079, cmd_y - 24))
        state["cursor"] = (obs_x, obs_y)
        dongle.moves.append((fx, fy))

    dongle.move = _affine_move

    controller = BleHidInputController(
        lambda: nullcontext(dongle),
        "60:ff:9e:99:b9:ea",
        (1920, 1080),
        (100, 100, 1024, 768),
        lambda: state["cursor"],
        lambda _: state["cursor"],
        calibration_cache_path=cache_file,
    )
    result = controller.warmup_linear_compensation("pc04-main")
    assert result["ok"] is True
    assert result["samples"] == 3
    assert len(result["points"]) == 3
    assert all(pt["recorded"] for pt in result["points"])
    assert len(controller._hid_cal_samples) == 3
    assert len(dongle.moves) > 0
    assert len(dongle.clicks) == 0  # Strictly zero clicks!
    assert cache_file.is_file()

    # Best-effort when BLE host is disconnected: never raises
    dongle.address = "wrong-host"
    disconnected_res = controller.warmup_linear_compensation("pc04-main")
    assert disconnected_res["ok"] is False
    assert disconnected_res["samples"] == 3


def test_click_hitbox_prefer_inplace_atomic(monkeypatch):
    from capture_center.ble_hid_input import BleHidInputController

    monkeypatch.setattr("capture_center.ble_hid_input.time.sleep", lambda _: None)

    # 1) Cursor already inside HitBox [400, 300, 120, 36] (desktop [500, 400, 620, 436)) -> zero move + hold
    dongle_in = Dongle()
    wait_calls = []
    c_inside = BleHidInputController(
        lambda: nullcontext(dongle_in),
        "target",
        (1920, 1080),
        (100, 100, 1024, 768),
        lambda: (540, 415),  # slot (440, 315) inside [400, 300, 120, 36]
        lambda target: wait_calls.append(target) or (540, 415),
    )
    res_in = c_inside.execute(
        ActionBatchReq(
            slot_id="pc04-main",
            actions=[
                {
                    "type": "click_hitbox",
                    "x": 460,
                    "y": 318,
                    "hitbox": [400, 300, 120, 36],
                    "prefer_inplace": True,
                    "hold_ms": 110,
                }
            ],
        )
    )
    assert res_in["ok"] is True
    assert res_in["executed"] == 1
    assert res_in["servo"][0]["converged"] is True
    assert res_in["servo"][0]["inplace"] is True
    assert res_in["servo"][0]["final_cursor_xy"] == [440, 315]
    assert dongle_in.moves == []
    assert wait_calls == []
    assert dongle_in.clicks == [(540 / 1919, 415 / 1079, 110, "left")]

    # 2) Cursor outside HitBox -> seamlessly falls through to move + verify + hold, never returns cursor_not_inside
    dongle_out = Dongle()
    c_outside = BleHidInputController(
        lambda: nullcontext(dongle_out),
        "target",
        (1920, 1080),
        (100, 100, 1024, 768),
        lambda: (200, 200),  # slot (100, 100) outside HitBox
        lambda _: (560, 420),  # lands inside desktop [500, 400, 620, 436)
    )
    res_out = c_outside.execute(
        ActionBatchReq(
            slot_id="pc04-main",
            actions=[
                {
                    "type": "click_hitbox",
                    "x": 460,
                    "y": 318,
                    "hitbox": [400, 300, 120, 36],
                    "prefer_inplace": True,
                    "hold_ms": 110,
                }
            ],
        )
    )
    assert res_out["ok"] is True
    assert res_out.get("reason") != "cursor_not_inside"
    assert res_out["servo"][0]["converged"] is True
    assert len(dongle_out.moves) > 0
    assert len(dongle_out.clicks) == 1


def test_mouse_down_uses_last_command_xy(monkeypatch):
    from capture_center.ble_hid_input import BleHidInputController
    from rdp_center.core.models import BatchActionItem

    monkeypatch.setattr("capture_center.ble_hid_input.time.sleep", lambda _: None)
    dongle = Dongle()
    cursor_visible = {"pos": (200, 200)}
    controller = BleHidInputController(
        lambda: nullcontext(dongle),
        "target",
        (1920, 1080),
        (100, 100, 1024, 768),
        lambda: cursor_visible["pos"],
        lambda _: (560, 418),
    )

    # First move sets _last_command_xy = (560, 418)
    res_move = controller.execute(
        ActionBatchReq(slot_id="pc04-main", actions=[{"type": "move", "x": 460, "y": 318}])
    )
    assert res_move["ok"] is True
    assert controller._last_command_xy == (560, 418)

    # Now cursor disappears (e.g. cyan I-beam or blue row); paired mouse_down + mouse_up still uses _last_command_xy
    cursor_visible["pos"] = None
    dongle.moves.clear()
    res_pair = controller.execute(
        ActionBatchReq(
            slot_id="pc04-main",
            actions=[
                {"type": "mouse_down", "button": "left", "wait_ms": 120},
                {"type": "mouse_up", "button": "left"},
            ],
        )
    )
    assert res_pair == {"ok": True, "executed": 2}
    assert dongle.moves == []
    assert dongle.clicks == [(560 / 1919, 418 / 1079, 120, "left")]

    # Direct execute_action("mouse_down") also uses _last_command_xy
    dongle.clicks.clear()
    controller.execute_action(
        dongle,
        BatchActionItem(type="mouse_down", button="right", wait_ms=95),
        "pc04-main",
    )
    assert dongle.clicks == [(560 / 1919, 418 / 1079, 95, "right")]


def test_click_hitbox_verify_cursor_false_for_input_box(monkeypatch):
    from capture_center.ble_hid_input import BleHidInputController

    monkeypatch.setattr("capture_center.ble_hid_input.time.sleep", lambda _: None)
    dongle = Dongle()
    wait_calls = []
    controller = BleHidInputController(
        lambda: nullcontext(dongle),
        "target",
        (1920, 1080),
        (100, 100, 1024, 768),
        lambda: None,  # cyan I-beam: arrow matcher returns None
        lambda target: wait_calls.append(target) or None,
    )
    res = controller.execute(
        ActionBatchReq(
            slot_id="pc04-main",
            actions=[
                {
                    "type": "click_hitbox",
                    "x": 460,
                    "y": 318,
                    "hitbox": [400, 300, 120, 36],
                    "verify_cursor": False,
                    "hold_ms": 90,
                }
            ],
        )
    )
    assert res["ok"] is True
    assert res["executed"] == 1
    assert res["servo"][0]["converged"] is True
    assert res["servo"][0]["verify_cursor"] is False
    assert res["servo"][0]["final_cmd_xy"] == [460, 318]
    assert controller._last_command_xy == (560, 418)
    assert wait_calls == []
    assert dongle.moves == [(560 / 1919, 418 / 1079)]
    assert dongle.clicks == [(560 / 1919, 418 / 1079, 90, "left")]


def test_send_path_short_direct_micro_and_long_curved(monkeypatch):
    from capture_center.ble_hid_input import BLE_LONG_PATH_MAX_STEPS, BleHidInputController

    monkeypatch.setattr("capture_center.ble_hid_input.time.sleep", lambda _: None)
    dongle = Dongle()
    controller = BleHidInputController(
        lambda: nullcontext(dongle),
        "target",
        (1920, 1080),
        (100, 100, 1024, 768),
        lambda: (300, 300),
        lambda _: (300, 300),
    )

    # 1) Very short move (<= 12px): single direct move, exact landing
    controller.send_path(dongle, (300, 300), (308, 306))  # dist = 10.0px
    assert len(dongle.moves) == 1
    assert dongle.moves[-1] == controller.to_fraction((308, 306))

    # Exact 12px boundary also uses single direct move
    dongle.moves.clear()
    controller.send_path(dongle, (300, 300), (312, 300))  # dist = 12.0px
    assert len(dongle.moves) == 1
    assert dongle.moves[-1] == controller.to_fraction((312, 300))

    # 2) Short move (12px < dist < 60px): compact 3-point micro-path, exact landing
    dongle.moves.clear()
    controller.send_path(dongle, (300, 300), (330, 320))  # dist ≈ 36.1px
    assert len(dongle.moves) == 3
    assert dongle.moves[-1] == controller.to_fraction((330, 320))

    # 3) Long move (>= 60px): curved multi-point Bezier path (> 3 moves, capped), exact landing
    dongle.moves.clear()
    controller.send_path(dongle, (300, 300), (500, 450))  # dist = 250.0px
    assert 3 < len(dongle.moves) <= BLE_LONG_PATH_MAX_STEPS
    assert len(set(dongle.moves)) > 3
    assert dongle.moves[-1] == controller.to_fraction((500, 450))

    # Very long move stays capped at BLE_LONG_PATH_MAX_STEPS
    dongle.moves.clear()
    controller.send_path(dongle, (100, 100), (1500, 900))
    assert len(dongle.moves) == BLE_LONG_PATH_MAX_STEPS
    assert dongle.moves[-1] == controller.to_fraction((1500, 900))
