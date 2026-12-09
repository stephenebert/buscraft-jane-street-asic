"""Ordinary sequential interpretation of the same priority-rule program.

One 64-bit row is fetched and matched per clock. The only additional live
state over the parallel selector is a two-bit row PC. The selected context,
accept flag and bundle are shared interface state. Fetch mux and comparator
cost require synthesis: identical program bits are not an area measurement.
"""

from experiments.device_dispatch import RuleDispatcher


class ScanDispatcher(RuleDispatcher):
    def __init__(self, words):
        super().__init__(words)
        self.pc = 0

    def submit(self, context):
        super().submit(context)
        self.pc = 0

    @property
    def accounting(self):
        return {**super().accounting, "parallel_comparators": 1, "pc_bits": 2,
                "fetch_mux_inputs": 4}

    def step(self):
        if not self.busy:
            return
        self.cycles += 1
        if not self.rules:
            self._complete(0, False)
            return
        rule = self.rules[self.pc]
        if rule.valid and self.context & rule.mask == rule.match:
            self._complete(rule.bundle, rule.accept)
        elif self.pc == len(self.rules) - 1:
            self._complete(0, False)
        else:
            self.pc += 1
