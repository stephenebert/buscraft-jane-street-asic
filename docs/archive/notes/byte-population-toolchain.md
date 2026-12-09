# Byte-population timing and activity tools

`experiments/analyze_byte_population.py` reads the six mapped designs produced
by `experiments/measure_byte_population.py`. It runs a closed-loop mapped
simulation against the independent protocol reference, then OpenSTA timing and
VCD-based power estimation. It writes `results/byte_population_timing.json`.

The timing estimates use the typical 1.20 V, 25 C CMOS5L Liberty file, a 50 ns
clock, ideal clock distribution, 0.1 ns clock and data transitions, 0.01 pF output load,
and zero input/output delay. Active execution fixes reset inactive, enable high,
and the program write enable low. No wire parasitics are supplied. These are
unrouted estimates, not timing closure or measured power.
Timing reports cover maximum/setup paths. They do not establish hold closure.

The gate test resolves actual host and target pull-low intents on the same pad.
The host changes after each rising edge. The wrapper has one input register;
because the kernel consumes its previous value, post-edge pad feedback takes
two logical ticks to reach the kernel. Reference fixtures use `d=2, l=2`.
Configuration loading is excluded from VCD capture. Zero-delay cell simulation
does not estimate physical glitch power. Every mapped flip-flop's Q output is
counted once, including program, scheduling and bookkeeping registers. Q changes
are a switching proxy, not a count of register writes. OpenSTA's annotation
report must show zero unannotated pins before a result is accepted.

Cell simulation models are generated from the same Liberty file with Yosys
`read_liberty` without `-lib`. OpenSTA does not parse `wire signed` declarations
left on some unused loop variables. The analysis makes a copy of each fully
mapped netlist with only those wire qualifiers removed. Cell instances and bit
connections stay unchanged; the original and compatibility-copy hashes are
recorded separately. Gate simulation uses the original mapped netlist.

The gate bench assigns definite Boolean FF values only before the first reset
clock. It tests all-zero and all-one power-up patterns and uses a deterministic
random pattern for measurement. All three must converge to the same complete
known register state after reset and program loading, with identical register
activity and correct closed-loop outputs on the cancellation/recovery fixture.
No FF is forced during execution, and any unknown Q after configuration fails.
This is necessary because ABC can implement a Boolean reset mux as a
reconvergent gate cone whose reset expression reduces to `~(Q | ~Q)`. It is
zero for both physical Boolean values but remains X in four-state simulation.
The indexed N64 age-counter high bit exposed this case. The controls are not an
exhaustive proof of every power-up combination; the affected reset expression
was also reduced independently to the Boolean constant zero.

## Versions used

| Dependency | Version or source |
| --- | --- |
| OpenSTA | 3.1.0, upstream commit `2f6ccdaeee33bca0073918bafe352000ce243f5a` |
| CUDD | 3.0.0, upstream commit `f54f533303640afd5dbe47a05ebeabb3066f2a25` |
| Apple Clang | 17.0.0, `clang-1700.0.13.5`, ARM64 macOS |
| CMake | 4.0.3 |
| Tcl | 8.6.14 |
| Eigen | 3.4.0 |
| Bison | 3.8.2 |
| Flex | 2.6.4 |
| SWIG | 4.5.1 |
| Yosys | Version and binary provenance in the mapping and analysis JSON |

OpenSTA was built from its [official repository](https://github.com/parallaxsw/OpenSTA)
and CUDD from the [upstream 3.0.0 tag](https://github.com/cuddorg/cudd/tree/3.0.0).
Bison, Flex and SWIG came from the conda-forge macOS ARM64 package channel,
installed in `build/tools/opensta-deps`, not globally. CMake, Tcl and Eigen were
already present in separate Anaconda environments. This existing-environment
dependency is explicit: the build used CMake from
`/opt/anaconda3/envs/xcs234-a4/lib/python3.12/site-packages/cmake/data/bin/cmake`,
Tcl headers/library under `/opt/anaconda3`, and Eigen's CMake package under
`/opt/anaconda3/pkgs/eigen-3.4.0-h48ca7d4_0/share/eigen3/cmake`.

## Rebuilding in a local prefix

From the repository root, install the tools in a local environment. A machine
without the existing environments can put all six dependencies in this prefix:

```sh
task_tools="$PWD/build/tools"
CONDA_PKGS_DIRS="$task_tools/opensta-conda-cache" conda create -y \
  --prefix "$task_tools/opensta-deps" --override-channels -c conda-forge \
  bison=3.8.2 flex=2.6.4 swig=4.5.1 cmake=4.0.3 tk=8.6.14 eigen=3.4.0
export PATH="$task_tools/opensta-deps/bin:$PATH"
export M4="$task_tools/opensta-deps/bin/m4"
git clone https://github.com/cuddorg/cudd.git "$task_tools/cudd-src"
git -C "$task_tools/cudd-src" checkout f54f533303640afd5dbe47a05ebeabb3066f2a25
cd "$task_tools/cudd-src"
./configure --prefix="$task_tools/cudd-local" --enable-shared=no
make -j6
make install
cd ../../..
git clone https://github.com/parallaxsw/OpenSTA.git "$task_tools/opensta-src"
git -C "$task_tools/opensta-src" checkout 2f6ccdaeee33bca0073918bafe352000ce243f5a
cmake -S "$task_tools/opensta-src" -B "$task_tools/opensta-build" \
  -DCMAKE_BUILD_TYPE=Release -DCUDD_DIR="$task_tools/cudd-local" \
  -DTCL_LIBRARY="$task_tools/opensta-deps/lib/libtcl8.6.dylib" \
  -DTCL_HEADER="$task_tools/opensta-deps/include/tcl.h" \
  -DEigen3_DIR="$task_tools/opensta-deps/share/eigen3/cmake" \
  -DFLEX_INCLUDE_DIR="$task_tools/opensta-deps/include" \
  -DUSE_TCL_READLINE=OFF \
  -DCMAKE_INSTALL_PREFIX="$task_tools/opensta-local"
cmake --build "$task_tools/opensta-build" -j6
```

The recipe above uses one local dependency prefix. The recorded run used the
existing CMake, Tcl and Eigen paths listed earlier with otherwise identical
configure options. Linux uses its Tcl `.so` library path instead of `.dylib`.
Keep the newer Bison/Flex and GNU M4 on `PATH` during the build; Apple's bundled
versions do not satisfy the upstream requirements.

The resulting executable is `build/tools/opensta-build/sta`. Its shipped
`examples/sdf_delays.tcl` test produced 6.20 ns slack. Its shipped
`examples/power_vcd.tcl` test annotated 937 pins with zero unannotated pins and
reported 0.000771 W. That example has a tap-cell black-box warning; the measured
byte-population designs must have no black boxes.

After producing the mappings, run:

```sh
python3 experiments/analyze_byte_population.py
```

Build products, VCD files, exact Tcl scripts and logs stay under
`build/byte-population/analysis`. The checked-in JSON records tool versions,
source and artifact hashes, all timing assumptions, annotation coverage, power
estimates and register transitions. It is sufficient to audit the numerical
claims without treating the estimates as routed or physical measurements.
