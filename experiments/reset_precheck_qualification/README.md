# Isolated official CMOS5L precheck qualification

The earlier local prerequisite attempt stopped because two exact Python versions
had no native Linux ARM64 wheel. This experiment builds the pinned source archives
in a fresh environment and then runs an unchanged copy of the official checker.
The historical tools, virtual environment, source archives and results are not
modified. All nine expected CMOS5L checks must pass without errors or skips.

The native build uses Python 3.11.14 from the cached official runtime and a Nix
development shell pinned to the same `cee01fe2c16da2d972b56c595d96b53fdd8ecc3f`
revision. `gdstk==0.9.52` and `klayout==0.28.17.post1` are built from the previously
downloaded, hash-verified archives. The six other official Python requirements
retain their exact pins. Build-only packages are explicitly pinned in
`bootstrap.sh`; no project RTL or library source is patched to make them compile.
This native ARM runtime is different from the prior hosted x86-64 CI runtime.

To reproduce prerequisite preparation, choose a new environment directory:

```sh
.venv/bin/python experiments/reset_precheck_qualification/prepare.py \
  --output build/reset-precheck-environment-02
docker exec protocol-physical-closure bash -lc \
  'nix-shell /work/build/reset-precheck-environment-02/build-shell.nix --run "bash /work/build/reset-precheck-environment-02/bootstrap.sh /work/build/reset-precheck-environment-02"' \
  > build/reset-precheck-environment-02/bootstrap.log 2>&1
```

The existing local container and historical runtime must already be available.
Preparation verifies the two archive hashes and all 172 official tools source
hashes before copying them. The first environment was prepared by the same
copy/hash operations before this reusable preparation script was added; its
original logs, copied scripts and baseline manifest are retained.

Before inspecting a layout, the runner verifies all eight Python package
versions and imports, KLayout CLI 0.30.4, Magic CLI 8.3.568, and the unchanged
pinned PDK checkout. KLayout's Python package version and CLI version are
intentionally distinct, as in the official requirements. The CMOS5L check set
includes its KLayout DRC deck; Magic DRC is not one of the nine selected checks.

Run from the repository root once the new environment and candidate outputs
have completed:

```sh
.venv/bin/python experiments/reset_precheck_qualification/run.py \
  --environment build/reset-precheck-environment-01 \
  --output build/reset-precheck-candidate-01 \
  --gds build/reset-physical-02/runs/candidate/final/gds/tt_um_stephen_ebert_protocol.gds \
  --lef build/reset-physical-02/runs/candidate/final/lef/tt_um_stephen_ebert_protocol.lef \
  --info build/reset-physical-02/input/info.yaml \
  --provenance build/reset-physical-02/preparation.json
```

The runner refuses an existing output directory, snapshots the inputs and
checker, invokes the unchanged entry point in the local container, and checks
the exact ordered nine-case XML result. It preserves the log and first failure
if prerequisites or any check fail. No physical hardware or remote machine is
used. These layout checks cannot establish reset timing, metastability, minimum
pulse width or silicon behavior, and do not promote the candidate.

An optional `--completed-views` manifest permits early checking of the completed
stage63 input views while later flow stages are still running. In this mode,
pass the stage GDS/LEF paths named by that manifest. The runner verifies the
candidate RTL identity, stage63 state hash, exact state GDS/LEF paths, and both
file hashes before copying them. The report explicitly says final-export byte
identity is pending; those checks cannot be presented as final-flow evidence
until the exported GDS/LEF are independently confirmed byte-identical. The
default mode requires actual final-directory inputs.
