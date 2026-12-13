# Replay the eight-role trial

Seven of the eight programs met the registered rule on both RTL and the routed gates. Four replied on their own bus. Three decoded accelerated inputs and reported a value on a separate pin. DALI passed on RTL and reached the registered 30-minute wall-time limit on gates. Its separate, longer run started alongside the registered attempt and matched all 270 RTL pin records. The [scorecard](https://github.com/stephenebert/buscraft-jane-street-asic/blob/0bb9f210380c25227e7efaac57ef1e2ea5d638b9/experiments/build7/receive_eight/README.md) includes each role, its wire speed and its fault case.

I registered the plan and the eight programs on 11 December 2026 (UTC). The replay uses the GitHub events saved with the [role draw](https://github.com/stephenebert/buscraft-jane-street-asic/blob/538e86d8076953efbfbc3d8b3f10745e677612b7/experiments/build7/receive_eight/role-draw.json) and [input draw](https://github.com/stephenebert/buscraft-jane-street-asic/blob/538e86d8076953efbfbc3d8b3f10745e677612b7/experiments/build7/receive_eight/input-draw.json). GitHub shows 13 December (UTC) here because that’s when I copied both branches into this repository.

## Check the saved pins

Use Bash, Git, Python 3.11 or newer with `venv` and `pip`, and a running Docker daemon that supports Linux ARM64. On x86, enable ARM64 emulation. Setup downloads the trial branch, Python packages and Debian packages for the decoder image. The checks then run locally.

~~~sh
review_work=$(mktemp -d)
git clone --branch trial/receive-respond-20261211 --single-branch \
  https://github.com/stephenebert/buscraft-jane-street-asic.git "$review_work/trial"
cd "$review_work/trial"
git switch --detach 538e86d8076953efbfbc3d8b3f10745e677612b7
python3 -m venv "$review_work/venv"
source "$review_work/venv/bin/activate"
python -m pip install 'py-ecc==8.0.0'
export DOCKER_DEFAULT_PLATFORM=linux/arm64
decoder_image=protocol-independent-i2c:4dccfc19c9eb16be
if ! docker image inspect "$decoder_image" >/dev/null 2>&1; then
  docker build -t "$decoder_image" - < experiments/independent_i2c_decoder/Dockerfile
fi
python -B -m experiments.build7.receive_eight.verify_draws
python -B -m experiments.build7.receive_eight.replay all
~~~

The first check verifies both signed draws, the original pool and the eight locked hand-ins. The second regenerates the test inputs, checks the recorded pin changes and tests whether the grader rejects corrupted replies. Expect seven `pass` lines, `dali did not pass` and `DALI extended: passed; full trace matches RTL`. The three diagnostic roles use the pinned sigrok decoders. If Docker assigns a rebuilt image a different ID, the checker prints both IDs and verifies the pinned package versions and decoder source hashes. It still compares every decoded field, annotation and control. The five bus-reply roles use the trial's pin parsers.

## Run a fresh simulation

To see a program run on both hardware models, continue in the same shell. SWD is a short example. It stores an address from a valid write, rejects a bad header and returns the stored address on a later read. This uses the pinned Linux ARM64 simulator recipe. The commands were tested on Apple Silicon with Docker Desktop. Other hosts need Docker support for Linux ARM64, including emulation on x86. Simulator speed affects wall-time cutoffs.

The download command uses GitHub CLI. If you already have [`Buscraft-physical.zip`](current-release.md#get-the-review-package), create `$review_work/assets/`, copy the ZIP there and skip the `gh release download` command.

~~~sh
trial=experiments/build7/receive_eight
gh release download buscraft-review-50mhz-r2 --repo stephenebert/buscraft-jane-street-asic \
  --pattern Buscraft-physical.zip --dir "$review_work/assets"
export BUSCRAFT_SIMULATOR=buscraft-receive-trial:oss20260919
docker build --platform linux/arm64 -t "$BUSCRAFT_SIMULATOR" demo/reviewer
python -B "$trial/fixture/run.py" --prepare --source . \
  --physical "$review_work/assets/Buscraft-physical.zip"
python -B -m experiments.build7.receive_eight.replay swd \
  --simulate-to "$review_work/fresh-simulation"
~~~

Expect `swd pass`. The new pin captures and grader output are under `$review_work/fresh-simulation/swd`. Preparation verifies the release archive, cell models, RTL and routed netlist against the hardware freeze. Both models run in four-state functional simulation without propagation delays. For a different role, use its ID from the draw check and a fresh output directory.

## Optional longer DALI run

The saved-pin replay above already grades the extended capture. To generate it again, use the physical archive from the preceding section and install the [19 September 2026 OSS CAD Suite](https://github.com/YosysHQ/oss-cad-suite-build/releases/tag/2026-09-19) for your operating system. Set `OSS_CAD_SUITE` below to the extracted directory containing `bin` and `libexec`. The recorded run took 54 minutes with native four-state Icarus. This runner allows three hours.

~~~sh
OSS_CAD_SUITE=/absolute/path/to/oss-cad-suite
dali_fixture="$review_work/dali-native"
mkdir "$dali_fixture"
cp "$trial/fixture/"{pins_tb.sv,run.py,prepare_native_kit.py,extended_icarus.py} "$dali_fixture/"
python -B "$dali_fixture/prepare_native_kit.py" --source . \
  --physical "$review_work/assets/Buscraft-physical.zip"
python -B "$dali_fixture/extended_icarus.py" prepare --source . \
  --oss-bin "$OSS_CAD_SUITE/bin"
python -B "$dali_fixture/extended_icarus.py" dali --repo . \
  --primary "$trial/evidence/dali" --out "$review_work/dali-extended"
~~~

In `$review_work/dali-extended/supplement.json`, look for `supplementary_verdict` equal to `passed`, `rtl_pins_identical` equal to `true` and `rows` equal to 270. The registered result remains 7 of 8.
