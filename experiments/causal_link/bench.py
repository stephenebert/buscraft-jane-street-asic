# SPDX-License-Identifier: GPL-2.0-only
"""Execute the frozen GPIO-link interventions beside the unchanged ASIC.

Cut and replay disconnect the source from the peripheral-facing connection;
they never short a driven output. ASIC input feedback continues to observe
its actual source GPIO. This runner records evidence without deciding causal
adequacy. Native excerpts, peripheral semantics, controller and firmware are
the existing autonomous MCP23017 experiment's unchanged components.
"""
import bisect
import hashlib
import json
import os
from pathlib import Path

import cocotb

from experiments.mcp23017_autonomous.bench import NativeLines, Simulation as BaseSimulation, now
from experiments.mcp23017_autonomous.program import firmware
from test_programmable_output import Pins


def save(path, value):
    raw = (json.dumps(value, indent=2) + "\n").encode()
    path.write_bytes(raw)
    return hashlib.sha256(raw).hexdigest()


class Simulation(BaseSimulation):
    def __init__(self, pins, spec, replay=None):
        super().__init__(pins, spec)
        self.recipient_gpio = 0
        self.replay = replay
        self.replay_offsets = [edge["offset_ps"] for edge in replay["edges"]] if replay else []

    def recipient(self):
        if self.spec["mode"] == "live":
            return self.gpa0
        if self.spec["mode"] == "cut":
            return 0
        if self.armed_ps is None:
            return 0
        index = bisect.bisect_right(self.replay_offsets, now() - self.armed_ps) - 1
        assert index >= 0, "replay omitted its initial level"
        return self.replay["edges"][index]["value"]

    def settle(self):
        output = int(self.dut.uio_out.value) >> 4
        enable = int(self.dut.uio_oe.value) >> 4
        assert not enable & 11, "stimulus ASIC drove SDA, SCL, or IRQ"
        drive = self.controller.drive if self.controller is not None else 3
        self.scl = (drive >> 1) & 1
        self.sda = (drive & 1) & int(not self.target.sda_low)
        if enable & 4:
            self.gpa0 = (output >> 2) & 1
            if not self.recording:
                assert self.gpa0 == 0, "arming did not establish low source GPIO"
                self.recording = True
                self.armed_ps = now()
            self.recipient_gpio = self.recipient()
            # This is the sole seeded mutation. Both arguments are equal under
            # a live connection; cut/replay address the intended recipient link.
            peer_input = (self.gpa0 if self.spec["coupling"] == "recipient_bypass_mutant"
                          else self.recipient_gpio)
            self.target.input(peer_input, now())
        self.target.bus(self.sda, self.scl, now())
        self.sda = (drive & 1) & int(not self.target.sda_low)
        self.target.settled(self.sda, self.scl)
        self.irq_n = int(not self.target.irq_low)
        # Source-side feedback is unchanged by the disconnected recipient.
        upper = self.sda | (self.scl << 1) | (self.gpa0 << 2) | (self.irq_n << 3)
        self.dut.uio_in.value = (upper << 4) | self.host_bits
        assert int(self.dut.ui_in.value) == self.host_data
        assert int(self.dut.rst_n.value) == int(self.dut.ena.value) == 1
        if self.recording:
            self.record()

    def record(self, force=False):
        drive = self.controller.drive if self.controller is not None else 3
        row = dict(sda=self.sda, scl=self.scl, gpa0=self.gpa0, irq_n=self.irq_n,
            source_gpio=self.gpa0, recipient_gpio=self.recipient_gpio,
            peer_gpio=self.target.gpio, peer_capture=self.target.capture,
            peer_pending=self.target.pending,
            ui_in=int(self.dut.ui_in.value),
            uio_in=((self.sda | (self.scl << 1) | (self.gpa0 << 2) |
                     (self.irq_n << 3)) << 4) | self.host_bits,
            uio_out=int(self.dut.uio_out.value), uio_oe=int(self.dut.uio_oe.value),
            rst_n=int(self.dut.rst_n.value), ena=int(self.dut.ena.value),
            controller_drive=drive, peer_sda_low=int(self.target.sda_low),
            peer_irq_low=int(self.target.irq_low))
        if force or row != self.last_record:
            observed = dict(t_ps=now(), **row)
            if self.pin_rows and self.pin_rows[-1]["t_ps"] == now():
                self.pin_rows[-1] = observed
            else:
                self.pin_rows.append(observed)
            self.last_record = row


def cases(plan):
    scope = plan["scope"]
    result = []
    for mode in scope["intervention_modes"]:
        conditions = (scope["ordinary_live_conditions"] if mode == "live"
                      else [scope["intervention_condition"]])
        for coupling in scope["coupling_variants"]:
            for condition in conditions:
                for variant in scope["handler_variants"]:
                    result.append(dict(id="-".join((mode, coupling, condition, variant)),
                        mode=mode, coupling=coupling, condition=condition, variant=variant,
                        half_period_clocks=scope["controller_half_period_clocks"],
                        phase_ns=scope["controller_phase_ns"]))
    assert len(result) == scope["total_cases"], "matrix expansion differs from frozen plan"
    return result


def reference_from_case(case, case_path, case_sha256):
    edges = []
    for row in case["pin_rows"]:
        if not edges or row["source_gpio"] != edges[-1]["value"]:
            edges.append(dict(offset_ps=row["t_ps"] - case["armed_ps"],
                              value=row["source_gpio"]))
    return dict(schema="gpio-causal-link-replay-v1", source_case_id=case["spec"]["id"],
        source_case_path=case_path, source_case_sha256=case_sha256,
        source_armed_ps=case["armed_ps"], source_end_ps=case["end_ps"],
        alignment="arm-relative", time_unit="ps", edges=edges)


@cocotb.test()
async def gpio_causal_link(dut):
    output = Path(os.environ["CAUSAL_LINK_OUTPUT"])
    plan = json.loads(Path(os.environ["CAUSAL_LINK_PLAN"]).read_text())
    native_dir = Path(os.environ["CAUSAL_LINK_NATIVE"])
    (output / "cases").mkdir()
    (output / "replay-references").mkdir()
    observations = []
    for spec in cases(plan):
        replay, replay_binding = None, None
        if spec["mode"] == "replay":
            path = "replay-references/" + spec["variant"] + ".json"
            raw = (output / path).read_bytes()
            replay = json.loads(raw)
            replay_binding = dict(path=path, sha256=hashlib.sha256(raw).hexdigest(),
                                  source_case_id=replay["source_case_id"])
        pins = Pins(dut)
        await pins.reset()
        program = firmware(spec["condition"], half_period_clocks=spec["half_period_clocks"])
        await pins.load(program.words)
        await pins.start(program.words, model=False)
        sim = Simulation(pins, spec, replay)
        native, ipc, final, failure, stderr = None, [], None, None, ""
        try:
            await sim.cycle(100)
            assert sim.recording, "source GPIO was never armed"
            native = NativeLines([str(native_dir / spec["variant"] / "handler")])
            for _ in range(80):
                row = native.read()
                ipc.append(dict(t_ps=now(), direction="request", payload=row))
                if row["kind"] == "read":
                    value = await sim.transfer(row)
                    native.reply(value)
                    ipc.append(dict(t_ps=now(), direction="reply", payload=value))
                elif row["kind"] == "irq_query":
                    await sim.cycle(100)
                    pending = int(sim.target.irq_low)
                    native.reply(pending)
                    ipc.append(dict(t_ps=now(), direction="reply", payload=pending))
                elif row["kind"] == "summary":
                    final = row
                    native.process.wait(timeout=5)
                    assert native.process.returncode == 0
                    break
                elif row["kind"] not in ("notification", "return", "read_result"):
                    raise AssertionError("unknown native record: " + repr(row))
            else:
                raise AssertionError("native record budget exceeded")
            assert final is not None
        except Exception as error:
            failure = repr(error)
        finally:
            if native is not None:
                stderr = native.close()
            sim.record(force=True)
            observed = dict(spec=spec, program_words=program.words,
                begin_ps=sim.armed_ps, armed_ps=sim.armed_ps, end_ps=now(),
                pin_rows=sim.pin_rows, native_ipc=ipc, native_final=final,
                transfers=sim.transfers, peer_events=sim.target.events,
                native_returncode=native.process.returncode if native else None,
                native_stderr=stderr, failure=failure, end_status=pins.status(),
                model_initial=dict(gpio=0, capture=0xA5, pending=0,
                    note="Explicit configured fixture seed; not a power-on default"),
                replay_reference=replay_binding,
                replay_alignment=(dict(current_armed_ps=sim.armed_ps,
                    source_armed_ps=replay["source_armed_ps"], offset_ps=0,
                    rule="recipient(t) = recorded_source(source_armed_ps + t - current_armed_ps)")
                    if replay else None))
            case_path = "cases/" + spec["id"] + ".json"
            case_sha = save(output / case_path, observed)
            observations.append(observed)
            save(output / "observations.json", observations)
        assert failure is None, (spec["id"], failure)
        if (spec["mode"] == "live" and spec["coupling"] == "correct"
                and spec["condition"] == plan["scope"]["intervention_condition"]):
            reference = reference_from_case(observed, case_path, case_sha)
            save(output / "replay-references" / (spec["variant"] + ".json"), reference)
        print("CAUSAL_LINK_OBSERVED " + spec["id"], flush=True)
