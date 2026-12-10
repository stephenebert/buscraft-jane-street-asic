# Build the Buscraft 8×4 layout

The default build runs the pinned CMOS5L flow on the 8×4 design in `src/`. During routing, [the project constraints](../../src/sensor_route.sdc) give the router a tighter target on sensor output UIO1. [Signoff](../../src/signoff.sdc) uses the standard 25 ns clock and 10 ns of external delay in each direction. The [archived Tiny Tapeout workflow](../../docs/archive/workflows/stock-layout.yaml) used the same source files for this earlier design.

## Build from source

Use a Linux ARM64 Docker engine or Docker Desktop on Apple silicon. The host needs Git, Python 3.11 or newer, and a native Cairo library for the Tiny Tapeout generator. The first command downloads the pinned tools into a fresh directory. With those tools already installed, start at the `attempt` line.

```sh
mkdir -p build
assets="$PWD/build/layout-tools"
bash experiments/qualification_8x4/setup_assets.sh "$assets"
attempt="$PWD/build/layout"
py="$assets/tt-env/bin/python"
"$py" -B experiments/qualification_8x4/run_layout.py \
  --assets "$assets" --tt-python "$py" --output "$attempt"
"$py" -B experiments/qualification_8x4/audit_layout.py \
  --run "$attempt" --output "$attempt/audit.json"
```

The offline build starts from source in an empty directory. Its final GDS, LEF, functional gate netlist, SDC, nominal SPEF and three SDFs are under `$attempt/run/final/`. The preparation receipt identifies the pinned LibreLane image, PDK, source, generated configuration and both SDC hashes. The audit checks the container mounts, the constraints used at each signoff corner, all 28 physical metrics and the final exports.

- [Competition announcement](https://blog.janestreet.com/protocol-emulator-asic-competition/)
- [CMOS5L floorplan](https://github.com/TinyTapeout/tt-support-tools/blob/0922544e6c7f6126047c3fba720b0437fa32a1b8/tech/ihp-sg13cmos5l/tile_sizes.yaml)

The gate tests and official prechecks are described below. To read the hardware ID through the routed loader pins, run with Icarus Verilog and VVP on the path.

```sh
"$py" -B experiments/qualification_8x4/check_gate_identity.py \
  --assets "$assets" --netlist "$attempt/run/final/nl/tt_um_stephen_ebert_flex.nl.v" \
  --expected-build 4 --output "$attempt/identity-early"
```

The [sensor replay](../prepared_bit/README.md#replay-a-routed-implementation) exercises the routed netlist. Its [strict acceptance command](../prepared_bit/checks/README.md#reviewing-the-routed-bounds) requires 3,750 correct samples and a bound below 100 ns in all three corners. The local layout command and the GDS workflow both select the repaired build without a profile switch.

## Earlier layouts

Use a distinct output directory for each control. The comparison's build-3 sources are in `hardware/build3/`. The row labelled *first build 4* is the direct control for the output-path repair.

| Layout | Extra options to `run_layout.py` |
|---|---|
| Default build 4, project routing constraints | none |
| November 20 release with the hand-applied output repair | `--identified-edge --area-0 --sensor-output-eco` |
| First build 4, before repair | `--identified-edge --area-0` |
| Older edge-shift prototype, build-3 loader | `--edge-shift --area-0` |
| Original build-3 logic on 8×4 | `--historical-baseline --area-0` |
| Same logic with its separate fanout repair | `--historical-baseline --area-0 --fanout-eco` |

## Initial routing attempts

The first launch stopped before CAD because LibreLane requires the supplied run directory to exist. The corrected launcher creates an empty directory for each attempt. Two subsequent builds using the new toolchain's implicit `DELAY 4` mapping reached clock-tree synthesis and congestion retries in global routing. The post-placement overflow estimates covered 1,424 grid tiles for unchanged RTL and 2,061 for the new instruction. With only `SYNTH_STRATEGY` changed to `AREA 0`, the corresponding estimates fell to 22 and 7. Both layouts completed global routing with zero final overflow, in 3.483 and 3.642 seconds respectively. The initial pair was voluntarily stopped to prioritize the two `AREA 0` signoff runs. Their stage snapshots and explicit stop receipts are retained in the original attempts. Their final electrical and physical outcomes are unknown.

## Baseline fanout repair

The first unchanged AREA 0 layout completed all 74 LibreLane stages. Detailed routing added antenna diodes `ANTENNA_24` and `ANTENNA_25` to `net2765`. The driving pin `fanout2765/X` had eight loads before detailed routing and ten after it. The standard-cell library supplies a fanout limit of eight. The final signoff check failed in each corner. The fused AREA 0 layout passed all 28 acceptance checks and needed no repair.

For an independent baseline recovery, add `--fanout-eco` to the baseline launcher. It rebuilds the same input files and inserts one standard non-inverting buffer before final legalization and routing. Four nearby mux pins move to the new buffer. The hook verifies the existing pin connectivity before and after the change. The runner verifies the original resizer script against its image SHA-256 and records the exact patched script, hook and read-only mount. The official constraints, qualified RTL and foundry libraries remain byte-identical. Each resulting GDS and extracted timing file needs its own audits and gate tests.

## Run the six functional gate tests

Use the same `assets` and completed `attempt` directories as the layout command above. The native runner needs Python 3.11 or newer, GNU Make and Icarus Verilog. On Ubuntu 24.04 x86-64 the official gate action installs Icarus 13.0 from this release. From the repository root:

```sh
sudo apt-get update
sudo apt-get install -y make curl python3-venv libpython3.12t64
curl --fail --location --output build/iverilog_13.0-1_amd64.deb \
  https://github.com/TinyTapeout/iverilog/releases/download/v13.0/iverilog_13.0-1_amd64.deb
echo '888bca6b06289ea8b55368d43db38dc88932938319ab40d45a763ce5114e8505  build/iverilog_13.0-1_amd64.deb' | sha256sum --check &&
  sudo apt-get install -y ./build/iverilog_13.0-1_amd64.deb
```

On Apple silicon, put a matching Icarus 13.0 or 14.0 compiler and runtime on `PATH`. The local rehearsal used OSS CAD Suite's 14.0 development build. Then, on either platform:

```sh
python3 -m venv build/gate-tools
build/gate-tools/bin/python -m pip install -r test/requirements.txt
build/gate-tools/bin/python -B experiments/qualification_8x4/check_layout.py gate \
  --native-gate --assets "$assets" --run "$attempt" --output "$attempt/gate"
```

This command starts a new simulation from `run/final/nl/` even if the layout directory has an older gate result. It checks the three foundry-model hashes, runs the six named cases at a 25 ns project clock, and checks their module identities and completion. The strict sensor replay expects this result at `$attempt/gate`. Use a new output directory for a standalone repeat if `gate/` already exists. Inspect `gate/result.json`, `gate/test/results.xml` and `gate/inputs.json` for the verdict, individual tests and tool identities. These gates use functional models. The separate HX711 reader test applies SDF delays. [Official gate action](https://github.com/TinyTapeout/tt-gds-action/blob/e7a50f8f46f9f8df4b2c9935bfeb1cbc6b6ae4f6/gl_test/action.yml)

## Run the official layout checks

The precheck uses the official Python checker, KLayout 0.30.8 and the rules from the pinned PDK. The original Linux ARM64 run completed nine cases before the Docker VM killed its DRC process under memory pressure. On Apple silicon we reran all ten using KLayout’s standalone 0.30.8 macOS Tahoe distribution, its matching Python wheel and the same GDS, LEF and netlist. The qualified workstation runner uses its recorded runtime under `$assets`:

```sh
"$py" -B experiments/qualification_8x4/check_layout.py precheck \
  --native-klayout --assets "$assets" --run "$attempt" --output "$attempt/precheck"
```

The native distribution is `arm64ST-klayout-0.30.8-macOS-Tahoe-1-qt5MP-RsysPsys`. Its saved `native-klayout-0308/distribution.json` records the publisher and checked SHA-256. The independent precheck setup follows below. [KLayout binary distributions](https://www.klayout.de/build.html)

The native macOS pin-label checker calls `nproc` to choose its worker count. When that Linux command is absent, the wrapper exposes the host’s active processor count through `/usr/sbin/sysctl -n hw.activecpu`. Its digest and result are recorded per run. The initial native full-check attempts used the unmodified shell environment and retained that pin-label dependency failure alongside their successful foundry DRC reports.

For an independent precheck, install the requirements and Nix environment from the exact support-tools revision listed above. In a staging directory place the generated candidate info.yaml beside a folder containing the GDS, LEF and netlist. Give all three files the top module's basename, with .gds, .lef and .v suffixes. Run the official precheck/precheck.py from its own directory with PDK=ihp-sg13cmos5l, PDK_ROOT set to the Ciel directory, --gds pointing at the staged GDS and --tech ihp-sg13cmos5l. Verify the ten named cases and their XML results.

- [Official precheck workflow](https://github.com/TinyTapeout/tt-gds-action/blob/e7a50f8f46f9f8df4b2c9935bfeb1cbc6b6ae4f6/precheck/action.yml)
- [Gate workflow](https://github.com/TinyTapeout/tt-gds-action/blob/e7a50f8f46f9f8df4b2c9935bfeb1cbc6b6ae4f6/gl_test/action.yml)
