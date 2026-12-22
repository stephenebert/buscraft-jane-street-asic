# Three wires went missing

Two 80 ps buffers take 160 ps. I put 223, 176 and 200 ps of wire around
them. The output still changed after 160 ps.

That was the first useful check on the delay simulation. Counting all
62,854 INTERCONNECT entries in the routed file had told me nothing about
whether the simulator used them. Here is the [two-buffer circuit](probe.sv)
and its [delay file](probe.sdf). Follow the rising edge from left to right.

| Delay from launch | First input | First output | Second input | Second output | Port |
|---|---:|---:|---:|---:|---:|
| Expected, ps | 223 | 303 | 479 | 559 | 759 |
| Original run, ps | 0 | 80 | 80 | 160 | 160 |
| After correcting the wire units, ps | 223 | 303 | 479 | 559 | 759 |

I used Icarus 14.0 (s20260301-474-g5591c2dde-dirty), maximum delay tuples,
a 1 ps bench and a file declaring ns. A wire entry of 0.223 behaved as
0.223 ps and rounded to zero. The cell arcs still had the right units.
Even the largest wire delay in the three Build 7 views was below 0.5 ns.

I also tried putting the annotation call in a 1 ns wrapper. In a reduced
test, adding a named fork inside an unused task changed 759 ps back to
160 ps. That is why the second check runs **inside the actual executable**.

## Try it

Run from the repository root with Python 3.9 or newer. The first two commands
use small examples. Use matching Icarus and VVP builds with interconnect
support. The third command is optional. It rebuilds the registered views and
clocks the slow routed design in reset, which can take several minutes.

~~~sh
python3 -B experiments/wire-delay/check.py
python3 -B experiments/wire-delay/test_wire_delay.py
python3 -B experiments/wire-delay/check.py --physical "$B7_PHYSICAL"
~~~

B7_PHYSICAL is the [physical ZIP](../../docs/current-release.md#get-the-review-package).
Without Icarus, run only the file and argument checks with
`python3 -B experiments/wire-delay/test_wire_delay.py Files`.

The [guard](wire_guard.vh) compares both edges on the clock port with the
actual input of `clkbuf_regs_0_clk`. It takes the expected maximum values
from the original, [hash-checked file](../../results/build7/census/delay-inputs.json).
I measured 223 ps rising and 194 ps falling in the slow chip probe. The
other two rows below give the expected values from their SDFs.

| View | Rising, ps | Falling, ps |
|---|---:|---:|
| Fast | 116 | 104 |
| Typical | 156 | 134 |
| Slow | 223 | 194 |

## Run a copy of a 1 ps bench

Set WIRE to the directory containing guarded.py. Run these commands from a
fresh work directory.
The example uses the instance `bench.dut`. Omit `--dut` for the usual `dut`.
The bench needs a single direct `$sdf_annotate` call and a `+SDF=` argument.

~~~sh
python3 -B "$WIRE/guarded.py" instrument in.sv out.sv --dut bench.dut
~~~

Compile in place of the original bench, using `out.sv` with the same top,
models, defines, includes and `-g2012 -gspecify -ginterconnect -Tmax`.
If the source also serves RTL, `--macro TIMED` puts the guard inside the
corresponding conditional. Set the same macro at compile time. Keep the
original host inputs and run arguments. For example, with the compiled
image and one registered 1 ns SDF in the current directory, run

~~~sh
python3 -B "$WIRE/guarded.py" run vvp top.vvp +SDF=nom_slow_1p08V_125C.sdf
~~~

Supply any other bench arguments after the VVP filename. Both commands
resolve data paths from the caller's working directory. The first refuses
to overwrite its output. A plain VVP image without the new guard cannot
pass the second command.

The Python interface in [wire_delay.py](wire_delay.py) does the same job.

~~~python
timed_source = instrument(bench.read_text(), dut="dut")
# Compile timed_source with the routed models and the flags above.
run_verified(["vvp", image, "+SDF=" + str(view)], cwd=work, check=True)
~~~

## Which delays count?

The launcher measures all five nodes on both polarities, with and without a
named fork. If the native file works it stays in ns. Only the exact missing-wire
signature permits the fallback. The same probe must then pass with the wire
numbers expressed in ps. The launcher accepts only the three registered
adapted SDFs and checks the temporary copy against the recorded digest for
that corner. IOPATH, headers and timing checks stay byte-for-byte identical.
This mixed-unit input is specific to the tested runtime. It is deleted after
the run. Never pass it to another simulator, annotate twice or mix this
method with a 1 ns caller. Each invocation needs a fresh clock measurement.
A missing measurement fails even if VVP exits successfully.

The affected historical 1 ps recordings are useful as controls for **cell
delays only**. Keep their original hashes. A guarded rerun makes a new
measurement and can change which bit met the deadline. The clock check
establishes one nonzero route in that executable. It cannot establish every
wire, timing arc or pin deadline. The underlying propagation models still
omit five SRAM timing-check sections. This Icarus build skips another 3,044.
The experiment says nothing about analog capture, package delay or silicon.
