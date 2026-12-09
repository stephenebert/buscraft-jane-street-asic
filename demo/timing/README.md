# Three SPI decisions from exact program words

Run this command from the repository root with Docker running:

```sh
./demo/timing/run.sh
```

The command builds a local runtime and runs three scenes, a detached replay and
a negative control. It prints
the path to a generated `index.html` and `report.json` inside a new
`build/submission-demo-*/result` directory. Open the HTML file in a browser.
Each run retains its per-scene evidence and the runtime image metadata.

The first image build needs network access to fetch its dependencies. The
simulations run with networking disabled. The Docker build context is only
`demo/timing`; the runtime image contains no repository source. Execution mounts
the checkout read-only, hides prior `build/` artifacts and host-platform tools,
and writes evidence to the fresh output directory mounted separately.

## What the demonstration checks

All three scenes send byte `0x01` with SPI clock high and low widths of five
20 MHz core periods. They use the exact original or reordered 22-word programs
and explicitly declared synthetic peer timing requirements. In particular,
250 ns is a constructed hold limit, not a requirement attributed to a real
device. The [STM32 receiver check](../../docs/archive/notes/spi-datasheet-review.md) found
that both programs meet its actual 4 ns setup and 7.5 ns hold limits under the
selected ideal nominal 2 MHz waveform.

| Program | Required hold | Expected decision |
| --- | ---: | --- |
| Original | 250 ns | Satisfies this demo contract. |
| Reordered | 50 ns | Satisfies this demo contract. |
| Reordered | 250 ns | Returns the correct byte but violates hold. |

The final scene is expected to fail its peer contract. A successful demonstration
reproduces that failure and the two passing controls. Reported bytes, edges and
hold measurements come from the new pin observations. The output includes the
contract and firmware identities, observations and replay evidence.

The detached replay checks an exported bundle separately from its analysis.
The negative control alters an expected observation and updates the bundle's
hashes; replay must still reject the altered evidence. A checksum match alone
is therefore insufficient for the demonstration to pass.

These deliberately small contracts cover one byte and one clock-width pair.
The [full timing-toolchain record](../../docs/archive/notes/program-timing-toolchain.md)
separately describes the larger declared grids and their recorded tests.

This is ideal digital RTL simulation with a 50 ns core clock and the stated
input-event ordering. It does not measure a physical device or include analog
pad delay, metastability, jitter, loading or SDF delay annotation. This demo
does not rerun physical implementation or gate simulation. For the submitted
chip, see the separate [layout checks](../../docs/current-release.md#physical-implementation).

## Runtime and native alternative

The Dockerfile pins Python 3.11.14 by image digest, Debian Bookworm Icarus Verilog
`11.0-1.1+b1`, GNU Make `4.3-4.1`, cocotb `2.0.1` and its `find_libpython`
dependency `0.5.1`. Debian's `g++` package `4:12.2.0-3` builds cocotb where a
wheel is unavailable, then is removed from the runtime. Package installation
fails if the pinned packages are unavailable; it does not choose newer versions.

For a native run, install Python 3.11, GNU Make and Icarus Verilog (`iverilog`
and `vvp` must both be on `PATH`). A C++ compiler is also needed if pip must
build cocotb from source. Create a virtual environment and install the pinned
Python dependencies:

```sh
python3.11 -m venv build/timing-demo-venv
build/timing-demo-venv/bin/python -m pip install cocotb==2.0.1 find_libpython==0.5.1
build/timing-demo-venv/bin/python demo/timing/run.py --output-dir build/demo-new
```

Choose an output path that does not already exist. The runner refuses existing
output so a previous successful result cannot substitute for a new run. The
native environment may differ from the container; retain its reported tool
versions with the evidence.

The clean-checkout portability test is concrete: from a fresh checkout with
Docker available, this one command must reproduce all three decisions using
only tracked source and the declared dependencies. A missing private file,
manual source repair or changed decision disproves that portability claim.
