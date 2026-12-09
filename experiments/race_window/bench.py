# SPDX-License-Identifier: Apache-2.0
"""New program/timing metadata over the frozen Linux/RTL digital fixture.

No expected driver outcome or driver identity enters the simulator. The old
fixture still drives the device solely from actual public RTL output pins.
Waiting for kernel/socket work continues to consume no simulated core time.
"""
import json
import os

from experiments.linux_integration import bench as base
from experiments.race_window.program import firmware

original_program = base.stimulus_program
OriginalSimulation = base.Simulation


def stimulus_program(condition):
    if condition == "late":
        return firmware(int(os.environ["RACE_WINDOW_DELAY_CLOCKS"]))
    return original_program(condition)


class WindowSimulation(OriginalSimulation):
    def save(self):
        # Clock-query replies do not need a complete on-disk trace rewrite.
        # Keep every observation/RPC in memory, checkpoint every 25 queries,
        # and always save transfers, arming, normal completion, and failures.
        # An externally killed run may lack up to 24 query checkpoints and is
        # incomplete; the auditor still requires the full 300-query record.
        last_request = self.rpc[-2]["payload"] if len(self.rpc) >= 2 else {}
        if (last_request.get("op") == "irq" and not self.finished and not self.failure):
            query_count = sum(r["direction"] == "request" and r["payload"].get("op") == "irq"
                              for r in self.rpc)
            if query_count % 25:
                return
        super().save()
        path = self.output / "observations.json"
        observations = json.loads(path.read_text())
        observations["race_window"] = dict(
            case_id=os.environ["RACE_WINDOW_CASE"],
            delay_clocks=int(os.environ.get("RACE_WINDOW_DELAY_CLOCKS", "0")),
            nominal_delay_ps=int(os.environ.get("RACE_WINDOW_DELAY_CLOCKS", "0")) * 50000,
            anchor="first INTF read-address ACK falling edge",
            placement="actual P2 transition, independently decoded after execution",
            query_quantum_clocks=100,
            query_budget=300,
            query_policy="after first completed shared-parent IRQ; no query clocks within that first handler",
            checkpoint_policy="all arm/xfer/finish/failure; every 25 clock queries; complete arrays retained in memory",
            timing_scope="functional bus/core time; guest CPU and IPC waits advance no core clocks",
        )
        path.write_text(json.dumps(observations, indent=2) + "\n")


base.stimulus_program = stimulus_program
base.Simulation = WindowSimulation
linux_kernel_bridge = base.linux_kernel_bridge
