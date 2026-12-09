# A Linux SocketCAN endpoint for the simulated bus

One ARM64 QEMU guest stays up for the whole session. Its unchanged Linux
[serial CAN driver](https://github.com/torvalds/linux/blob/50bdc4d44110acb5f45670227b16b9fbbaf08527/drivers/net/can/slcan.c)
attaches to the slave end of a pseudo-terminal. BusyBox `ip` renames
`slcan0` to `can0` and brings it up. For each application send, Debian’s
unmodified `cansend` opens a SocketCAN socket. The [guest relay](relay.c)
reads the resulting serial bytes at the master end and sends the text over
QEMU’s console. The Python [guest runner](run.py) restores the carriage
return and passes those bytes to the [simulator bridge](../run.py).

In the other direction the bridge accepts or rejects a frame from its
wire samples. It supplies an SLCAN record for each accepted reply. The relay
puts it through the same pseudo-terminal, and an unmodified `candump`
reports what the kernel delivered. The receiver filters for standard
data frames on ID `555` (hex). The test never sends that identifier from
Linux. Every received line must say `RX`, and Linux’s transmit and receive
packet counters must match separately. A quiet check polls the monitor
for 50 guest milliseconds and verifies the PTY queue and kernel counters.
It measures a queue state, not an application or CAN timing deadline.

The node and the bridge race at the simulated bit level. The bridge handles
arbitration, retry, acknowledgements and CRC errors. Linux sees serial
frames. The simulated circuit waits while the application runs. The guest
can wait indefinitely between commands. The QEMU machine has no virtual NIC
and both the guest build and execution containers use `--network none`.

## Check a saved session

From the repository root with Python 3.11 or later, set `trace` to a saved
guest directory containing `guest.log` (or `guest.txt`), `guest-build.json`
and `stream.json`. The [checker](check.py) reconstructs the expected serial
commands from the [locked trial](../trial.py) and reads the transcript in
order. Six in-memory edits exercise its rejection paths.

~~~sh
python3 -B -m experiments.build7.socketcan.guest.check "$trace"
python3 -B -m experiments.build7.socketcan.guest.controls "$trace"
~~~

These offline checks compare observations and recorded digests. A fresh
boot requires the guest files below. The simulator’s own [pin checker](../check.py)
decodes the electrical logic levels separately.

## Build a new guest

Use a local ARM64 Docker engine. The recorded run used an existing
Debian Bookworm image. The following repository recipes install the tools
in a new environment. Only the dependency installation and public source
downloads need a network connection.

~~~sh
docker build --platform linux/arm64 -t buscraft-reviewer-local demo/reviewer
export B7_CAN_IMAGE=buscraft-socketcan-local
docker build --platform linux/arm64 --build-arg REVIEWER_IMAGE=buscraft-reviewer-local \
  -t "$B7_CAN_IMAGE" experiments/release_integration

mkdir -p build/socketcan-inputs
curl -fL https://codeload.github.com/torvalds/linux/tar.gz/50bdc4d44110acb5f45670227b16b9fbbaf08527 \
  -o build/socketcan-inputs/linux.tar.gz
docker run --rm -v "$PWD/build/socketcan-inputs:/inputs" -w /inputs \
  "$B7_CAN_IMAGE" sh -ec 'apt-get update && apt-get download can-utils=2020.11.0-1'
python3 -B -m experiments.build7.socketcan.guest.build \
  --linux build/socketcan-inputs/linux.tar.gz \
  --can-utils build/socketcan-inputs/can-utils_2020.11.0-1_arm64.deb \
  --out build/socketcan-guest
~~~

For an existing image with the same tools, set `B7_CAN_IMAGE` to its tag
or immutable ID before building and running. Use a new output path for
each build. Pass `--guest-build build/socketcan-guest` to the simulator
runner for each live session. The [kernel recipe](kernel.sh) verifies the
Linux archive, adds the CAN options to the [existing guest configuration](../../../linux_integration/kernel.config)
and builds the unpatched source. The [root filesystem recipe](rootfs.sh)
checks the signed-snapshot package by SHA-256, copies the original utilities
and compiles the relay. The fixed kernel build timestamp is for reproducibility.

The evidence records the compiler, QEMU version, kernel, package, image
ID and binary hashes. The source and binary packages for
[Linux](https://github.com/torvalds/linux/tree/50bdc4d44110acb5f45670227b16b9fbbaf08527),
[can-utils](https://sources.debian.org/src/can-utils/2020.11.0-1/),
[BusyBox](https://packages.debian.org/bookworm/busybox-static) and
[QEMU](https://packages.debian.org/bookworm/qemu-system-arm) come from
their upstream projects or Debian. The checkout contains the integration
code and observations. The kernel, guest image and external binaries stay
in the local build directory.
