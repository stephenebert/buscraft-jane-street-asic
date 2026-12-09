#!/usr/bin/env python3
"""Offline API-call witnesses, not a simulator or physical measurement."""
if not __debug__:
    raise SystemExit("startup validation requires assertions; do not use Python -O/-OO")

import argparse
import hashlib
import importlib.util
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "asic-bringup"))
spec = importlib.util.spec_from_file_location("asic_startup", HERE / "startup.py")
startup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(startup)


class Port:
    def __init__(self, board, name, value=0):
        self.board, self.name, self.stored = board, name, value

    @property
    def value(self):
        if self.name == "uo_out":
            return 16 if self.board.stale_state or self.board.bad_status else 0
        if self.name == "ui_in":
            return sum(getattr(self.board.pins, "ui_in%d" % i)() << i for i in range(8))
        return self.stored

    @value.setter
    def value(self, value):
        self.board.log(self.name, value)
        self.stored = (0 if self.name == "uio_oe_pico" and self.board.selected
                       and self.board.block_bidir_restore else value)


class Monitor:
    def __init__(self, board):
        self.board = board
        self.enabled = True

    @property
    def monitoring(self):
        return self.enabled

    @monitoring.setter
    def monitoring(self, value):
        self.board.log("manual_monitor", value)
        self.enabled = value


class DataPin:
    def __init__(self, board, index):
        self.board, self.index, self.current_mode = board, index, 1

    def __call__(self):
        if self.board.ui_stuck_high and self.index == 0:
            return 1
        return (self.board.ui_in.stored >> self.index) & 1

    @property
    def mode(self):
        return self.current_mode

    @mode.setter
    def mode(self, value):
        self.board.log("ui_in%d_mode" % self.index, value)
        if not (self.index == 0 and self.board.block_ui_direction):
            self.current_mode = value


class Pins:
    OUT = 1
    IN = 0

    def __init__(self, board):
        self.board = board
        for index in range(8):
            setattr(self, "ui_in%d" % index, DataPin(board, index))
            # SDK names: uio0..uio7, distinct from the UI data pins.
            setattr(self, "uio%d" % index, BidirPin(board, index))

    def project_clk_driven_by_RP2(self, value):
        self.board.log("clock_owned", value)
        self.board.owned = value


class BidirPin:
    def __init__(self, board, index):
        self.board, self.index = board, index
        self._mode, self._pull = 0, None

    @property
    def mode(self):
        return self._mode

    @mode.setter
    def mode(self, value):
        self.board.log("uio%d_mode" % self.index, value)
        self._mode = value

    @property
    def pull(self):
        return self._pull

    @pull.setter
    def pull(self, value):
        self.board.log("uio%d_pull" % self.index, value)
        self._pull = value


class Shuttle:
    def __init__(self, board):
        self.board = board

    def enable(self, design):
        b = self.board
        b.log("select", design.name)
        if not b.selection_ok:
            return False
        assert b.level == 0 and b.reset == 0 and b.owned
        assert b.uio_oe_pico.value == b.expected_pico_mask and b.uio_in.value == 0
        assert b.apply_configs is False
        # Real ProjectMux.enable()->disable()->Pins.safe_bidir() side effect.
        b.log("selection_safe_bidir", 0)
        b.uio_oe_pico.value = 0
        b.selected = True
        return True


class Board:
    """Historical synchronous-baseline call witness, not qualified-reset RTL."""
    def __init__(self, monitor=True, expected_pico_mask=7):
        self.trace = []
        self.expected_pico_mask = expected_pico_mask
        self.mode = 1
        self.apply_configs = True
        self.manual_project_clock = Monitor(self) if monitor else None
        self.pins, self.shuttle = Pins(self), Shuttle(self)
        self.owned = False
        self.is_auto_clocking = True
        self.level, self.reset = 0, 1
        self.selected = False
        self.selection_ok = True
        self.stale_state = True
        self.bad_status = False
        self.stuck_reset = False
        self.ui_stuck_high = self.block_ui_direction = self.block_bidir_restore = False
        self.reset_edges = self.idle_edges = 0
        self.release_conditions = []
        for name in ("ui_in", "uio_in", "uio_out", "uo_out", "uio_oe_pico"):
            setattr(self, name, Port(self, name))

    def log(self, name, value):
        self.trace.append({"operation": name, "value": value})

    def delay(self, duration):
        assert duration >= 1
        self.log("delay_ms", duration)

    def reset_project(self, asserted):
        self.log("reset_asserted", asserted)
        if not asserted:
            self.release_conditions.append({"clock": self.level, "owned": self.owned,
                                            "reset_edges": self.reset_edges})
        self.reset = 0 if asserted or self.stuck_reset else 1

    def rst_n(self):
        return self.reset

    def clock_project_stop(self):
        self.log("clock_stop", True)
        if self.is_auto_clocking:
            self.level = 0
        self.is_auto_clocking = False
        self.owned = False  # Exact SDK distinction the helper must account for.

    def clk(self, value=None):
        if value is None:
            return self.level
        assert self.owned and not self.is_auto_clocking
        self.log("clock", value)
        if value == 1 and self.level == 0:
            assert self.selected
            if self.reset == 0:
                self.reset_edges += 1
                self.stale_state = False
            else:
                self.idle_edges += 1
        self.level = value


def call(board, **overrides):
    options = {"sdk_revision": startup.SDK_REVISION,
               "hardware_profile": "legacy-v1", "design_profile": "legacy-v1",
               "exclusive_controls": True, "compatible_board": True}
    options.update(overrides)
    class Design:
        name = "declared_project"
    return startup.prepare(board, Design(), board.delay, **options)


def expect_refusal(board, **options):
    try:
        call(board, **options)
    except startup.StartupError as error:
        return str(error)
    raise AssertionError("unsafe or failed operation was accepted")


def run_case(name):
    board = Board(monitor=name != "without_software_clock_monitor")
    result = None
    if name == "current_flex_v3_zero_pico_drive":
        board = Board(expected_pico_mask=0)
        result = call(board, hardware_profile="flex-v3", design_profile="flex-v3",
                      pin_mapping=(0, 1, 2, 3), writable_mask=1)
        assert result["hardware_profile"] == "flex-v3"
        assert result["pin_mapping"] == [0, 1, 2, 3] and result["writable_mask"] == 1
        assert board.reset_edges == 10 and board.idle_edges == 3
        assert board.uio_oe_pico.value == 0
        assert all(event["value"] == 0 for event in board.trace if event["operation"] == "uio_oe_pico")
        assert all(getattr(board.pins, "uio%d" % i).mode == board.pins.IN
                   and getattr(board.pins, "uio%d" % i).pull is None for i in range(8))
        assert board.owned and board.level == 0 and board.reset == 1
        assert not board.apply_configs and not board.is_auto_clocking
    elif name in ("explicit_sampled_reset", "without_software_clock_monitor", "loader_inputs_left_as_inputs"):
        if name == "loader_inputs_left_as_inputs":
            for i in range(8):
                getattr(board.pins, "ui_in%d" % i).current_mode = 0
        result = call(board)
        assert result["status"] == "prepared_clock_low"
        assert board.reset_edges == 10 and board.idle_edges == 3
        assert board.release_conditions == [{"clock": 0, "owned": True, "reset_edges": 10}]
        assert board.owned and board.level == 0 and board.reset == 1
        assert board.uio_oe_pico.value == 7 and board.uio_in.value == 0
        assert all(getattr(board.pins, "ui_in%d" % i).mode == 1 for i in range(8))
        selected = next(i for i, e in enumerate(board.trace) if e["operation"] == "selection_safe_bidir")
        restored = next(i for i, e in enumerate(board.trace) if i > selected and e == {"operation": "uio_oe_pico", "value": 7})
        first_edge = next(i for i, e in enumerate(board.trace) if e == {"operation": "clock", "value": 1})
        assert selected < restored < first_edge
        assert not board.apply_configs and not board.is_auto_clocking
        if board.manual_project_clock:
            assert not board.manual_project_clock.monitoring
        # Every rising edge follows a driven LOW clock; no automatic clock used.
        assert sum(e == {"operation": "clock", "value": 1} for e in board.trace) == 13
    elif name == "historical_baseline_default_clock_stopped_pulse_misses_reset":
        board.selected = True
        board.clock_project_stop()
        board.reset_project(True)
        board.delay(2)
        board.reset_project(False)
        assert board.reset_edges == 0 and board.stale_state
        result = {"expected_negative_control": "historical synchronous baseline: no reset-low clock edge",
                  "sampled_reset_edges": 0, "stale_state_preserved": True}
    elif name in ("unconfirmed_board", "nonexclusive_controls", "wrong_sdk", "wrong_mode"):
        args = {"unconfirmed_board": {"compatible_board": False},
                "nonexclusive_controls": {"exclusive_controls": False},
                "wrong_sdk": {"sdk_revision": "unreviewed"}, "wrong_mode": {}}[name]
        if name == "wrong_mode":
            board.mode = 3
        result = {"expected_rejection": expect_refusal(board, **args)}
        assert board.trace == []
    elif name in ("selection_failure_cleanup", "stuck_reset_cleanup", "nonidle_status_cleanup",
                  "loader_input_stuck_high_cleanup", "loader_direction_failure_cleanup",
                  "postselection_loader_drive_failure_cleanup"):
        if name == "selection_failure_cleanup":
            board.selection_ok = False
        elif name == "stuck_reset_cleanup":
            board.stuck_reset = True
        elif name == "nonidle_status_cleanup":
            board.bad_status = True
        elif name == "loader_input_stuck_high_cleanup":
            board.ui_stuck_high = True
        elif name == "loader_direction_failure_cleanup":
            board.pins.ui_in0.current_mode = 0
            board.block_ui_direction = True
        else:
            board.block_bidir_restore = True
        result = {"expected_rejection": expect_refusal(board)}
        assert board.reset == 0 and board.owned and board.level == 0
        assert board.uio_oe_pico.value == 0
        if name.startswith("loader_") or name.startswith("postselection_"):
            assert board.reset_edges == board.idle_edges == 0
    else:
        raise AssertionError(name)
    return {"name": name, "status": "passed", "evidence": result,
            "trace": board.trace, "physical_measurement": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    names = ["current_flex_v3_zero_pico_drive", "explicit_sampled_reset", "without_software_clock_monitor",
             "loader_inputs_left_as_inputs",
             "historical_baseline_default_clock_stopped_pulse_misses_reset", "unconfirmed_board",
             "nonexclusive_controls", "wrong_sdk", "wrong_mode",
             "selection_failure_cleanup", "stuck_reset_cleanup", "nonidle_status_cleanup",
             "loader_input_stuck_high_cleanup", "loader_direction_failure_cleanup",
             "postselection_loader_drive_failure_cleanup"]
    cases = []
    for name in names:
        try:
            result = run_case(name)
        except Exception as error:
            result = {"name": name, "status": "failed", "error": repr(error)}
        cases.append(result)
        (args.output / (name + ".json")).write_text(json.dumps(result, indent=2) + "\n")
    report = {"status": "passed" if all(c["status"] == "passed" for c in cases) else "failed",
              "scope": "Synthetic API-call traces with a historical synchronous-baseline fake; no qualified-reset RTL, MCU, analog or hardware execution.",
              "cases": [{"name": c["name"], "status": c["status"]} for c in cases],
              "source_sha256": {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                                for p in (HERE / "startup.py", HERE / "test_startup.py",
                                          HERE / "sources.json", HERE / "README.md")},
              "artifact_sha256": {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                                  for p in sorted(args.output.glob("*.json"))}}
    (args.output / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    print("%s: %d/%d offline cases" % (report["status"],
          sum(c["status"] == "passed" for c in cases), len(cases)))
    return 0 if report["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
