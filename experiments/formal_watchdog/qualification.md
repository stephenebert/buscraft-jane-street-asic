# Harness qualification

Preliminary probes are retained in `build/formal-watchdog-probe-01` separately
from the frozen experiment. They are not result evidence.

1. This Yosys version uses `$check` for SystemVerilog assertions. Initial scripts
   required `chformal -lower`; clocked checks also needed `async2sync`.
2. A two-frame clocked-assertion probe passed even when STOP was broken. The
   assertion's own clocked monitor was not active soon enough. Three frames
   exposed that mutation. The final experiment instead uses combinational
   assertions over explicitly stored history and checks monitor activation in
   each two-frame mutation counterexample.
3. A preliminary unrestricted text replacement also changed `formal_pins <=
   pins` in a monitor. That invalid control passed. The final runner mutates a
   unique exact site in pristine design text first and adds the same unchanged
   monitor afterwards; both changes are separately diffed and hashed.
4. `-set-init-def` explicitly selects arbitrary defined binary design state.
   It does not set core registers or memory to zero. The only initializer in
   the added formal code is the monitor-valid bit, which prevents checking an
   absent prior transition.

The successful run must detect all four declared mutations. Passing the original
properties alone is insufficient.

The first complete run, `build/formal-watchdog-01`, retained a runner error: its
STOP/expiry scripts requested a trace of an unused monitor register that Yosys
had correctly optimized away. Those jobs were recorded as failed, not passes.
The runner now requests those registers only for the countdown properties that
use them. Assertions and acceptance criteria were unchanged.
