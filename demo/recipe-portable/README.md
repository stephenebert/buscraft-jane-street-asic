# Historical portable recipe check

This optional path runs the existing 120-case recipe qualifier with a small
Debian/Python/Icarus container. It does not rebuild the full reviewer runtime,
Linux kernel or physical-design tools. It preserves the existing RTL, compiler,
stimuli and independent public-port auditor.

Requirements: a clean committed checkout, Git, Python 3.9 or newer, and a **local**
Docker engine. The documented host targets are macOS and Linux. Docker must be
able to run the selected architecture. The dependency build needs Internet
access; qualification runs with container networking disabled. No SSH or GitHub
Actions is used.

The [50 MHz examples](../../examples/README.md) run in this checkout.
For this older qualifier, start in the private engineering repository
`stephenebert/buscraft` and select the recorded revision.

```sh
git worktree add --detach ../protocol-emulator-qualified-recipe \
  21fdc313170cb52f362061684a56409275f143d5
cd ../protocol-emulator-qualified-recipe
```

The current general assembler has stricter input checks. This experiment pins
the older compiler and auditor together, so running it from the later source
tree is deliberately refused. Use absolute `--recipe` or `--candidate` paths
to check new inputs from another checkout. The resulting receipt identifies
the executed source; it does not qualify the newer assembler's implementation.

Python 3.9+ applies to this small launcher. The full reviewer and Linux
workflows retain their separate Python 3.10+ dependency requirements.

Start your local Docker engine before running the example. On macOS, open
Docker Desktop and wait until it is running; on Linux, start your local Docker
service. Check readiness with `docker version`: it must show both **Client**
and **Server** sections. A Client section alone means the command-line tool is
installed, but the engine is not ready. The launcher also checks readiness.

If setup fails, keep its output and retry with a different `--output` directory
after fixing the prerequisite. For example, use `build/portable-recipe-good-2`.
An environment failure (exit 2) is not a firmware rejection (exit 1).

From the repository root, choose `linux/arm64` on Apple silicon/ARM64 or
`linux/amd64` on x86-64. Explicit selection makes cross-architecture execution
visible in the receipt:

```sh
python3 -B demo/recipe-portable/run.py \
  --platform linux/arm64 --fresh-runtime \
  --recipe experiments/recipe_preflight/example.json \
  --hardware-profile flex-v3 --engine 0 \
  --pin-mapping 0,1,2,3 --writable-mask 0x4 \
  --output build/portable-recipe-good
```

Engine 0 observes SDA/SCL on UIO0/UIO1 and drives the event on UIO2. Only logical
P2 has write permission. The fourth mapped pin is UIO3. This example emits
64 words; the repaired compiler emits **at most 64**, depending on the recipe.
Buscraft can accept **1–128 words** of external HEX.

Expected: exit **0**, `status: qualified`, 120 passed cases and
`build/portable-recipe-good/execution/qualification/qualified.hex`.
Inspect `receipt.json` in the output directory for setup and status, and
`execution/qualification/report.json` for individual case results. These are
the portable runner's paths; the larger quickstart uses `run/result/` instead.
Use a new output directory each time. Omit `--fresh-runtime` to reuse the local
image built from the same pinned Dockerfile; execution uses its immutable image
ID, and the receipt says whether it was rebuilt.

To check a deliberately wrong but syntactically valid one-word candidate:

```sh
printf '0000\n' > build/portable-bad.hex
python3 -B demo/recipe-portable/run.py \
  --platform linux/arm64 \
  --recipe experiments/recipe_preflight/example.json \
  --candidate build/portable-bad.hex \
  --hardware-profile flex-v3 --engine 0 \
  --pin-mapping 0,1,2,3 --writable-mask 0x4 \
  --output build/portable-recipe-bad
```

Expected: exit **1**, `status: rejected`, a report identifying failed cases and
**no** `qualified.hex`. Exit **2** means invalid input, incomplete execution or
an environment/evidence problem; it is never a successful rejection control.
The receipt and execution/build logs retain the reason. Existing output is
refused without replacing it.

A rejected candidate can still pass histories that expect no event. A partial
passing count does not qualify it: all 120 histories must pass before the
checker issues `qualified.hex`.

## Dependency identity and evidence

The Dockerfile pins the official Debian `bookworm-20250203-slim` multiarch
image by digest. It also pins Debian snapshot `20250203T000000Z`, Python
package `3.11.2-1+b1` and Icarus package `11.0-1.1+b1`. APT still verifies
signed Release metadata and package checksums. Only the archival freshness check is disabled.
Sources: [official Debian image history](https://github.com/debuerreotype/docker-debian-artifacts),
[Debian snapshot](https://snapshot.debian.org/archive/debian/20250203T000000Z/).
These older tools are a deliberately fixed simulation dependency, not a general
purpose network service.

`receipt.json` records the committed source/tree/archive identities, exact input
hashes, selected profile/engine/routes, local host and Docker architecture,
immutable built image ID, rebuild status, result counts and hashes of the tool
inventory and independent report. `execution/runtime-tools.json` records all
installed package versions and Python/Icarus executable hashes. The qualifier's
own source snapshot, commands, raw CSV, candidate and independent report remain
under `execution/qualification/`.

Different CPU architectures have different binaries/image IDs. We compare the
observed qualification outcomes and pin traces, not image hashes. A successful
emulated AMD64 run on an ARM laptop demonstrates that runtime path; it does not
establish native x86 host support, a different physical computer, complete Linux
integration or independent human usability. This is ideal digital RTL testing,
without SDF delays or physical measurements. The frozen engineering release and
its full runtime remain separate.

The [recorded portability and reuse check](../../docs/archive/notes/reviewer-preparation-check.md)
compares both small runtimes against the existing verified runtime and includes
a fresh-checkout recipe exercise. It records failures as well as successful runs.
