# Does Linux still enumerate the device if QEMU keeps running?

**Yes on RTL, twice.** With the same firmware and guest, unpaused functional
gates took too long on this machine. The guest relay stopped after the first
request. The original [pause wrapper](../build7/usb_device/linux/pause.py)
allowed both models to complete.

I booted the submitted Linux 5.13-rc1 guest eight times. The first low-speed
USB descriptor request advanced the pin simulator by **459.910 µs** in
every run. The table measures elapsed time on the computer running Icarus
from receipt of that USB/IP request through flushing the reply. It includes
adapter overhead, simulator execution, host scheduling and any added delay.

| Model | Guest during callback | Extra first reply delay | Linux initial timeout | First reply, wall time | Result |
|---|---|---:|---:|---:|---|
| RTL, two boots | Running | 0 | 5 s | 372 and 305 ms | Both configured |
| RTL | Paused | 0 | 5 s | 303 ms | Configured |
| RTL | Running | 5.5 s | 5 s | 5.818 s | Relay stopped |
| RTL | Paused | 5.5 s | 5 s | 5.862 s | Configured |
| RTL | Running | 5.5 s | 8 s | 5.816 s | Configured |
| Functional gates | Running | 0 | 5 s | 12.285 s | Relay stopped |
| Functional gates | Paused | 0 | 5 s | 11.621 s | Configured |

The delay control held a correct reply **after** the simulated pin exchange.
Changing only the boot argument `usbcore.initial_descriptor_timeout=8000`
restored unpaused enumeration with the same hold. In the [guest kernel
source](../build7/usb_device/linux/kernel.sh) the initial read uses
`initial_descriptor_timeout` in `drivers/usb/core/hub.c` lines 72 and 4761.
The default comes from `USB_CTRL_GET_TIMEOUT` in `include/linux/usb.h` line
1864. The [relay's](../build7/usb_device/linux/relay.c#L78) separate poll
waits for the next submission and does not time a reply.

Each successful boot selected configuration 1 and reported `1209:b707`.
All 69 packets including 23 replies matched the corresponding original
[pin recording](../../results/build7/usb_device/captures.zip). In both
failures, all 15 packets of the first exchange matched, including five
replies. The next [relay check](../build7/usb_device/linux/relay.c#L86)
reported `FAIL expected EP0`. It does not print the rejected header, so
these logs cannot identify its command or establish a specific errno from
the USB core.

These runs exercise guest deadlines on one computer. QEMU kept running in
the unpaused trials, but the pin simulator still waited between host actions.
The adapter still mirrored SET_ADDRESS after Linux completed it locally.
Wall times depend on the simulation environment. They give no physical
latency bound and do not test electrical USB behavior.

## Check the eight boots

From the repository root with Python 3.11 or later, run the offline checker.

~~~sh
python3 -B experiments/usb-guest-timing/verify.py
~~~

The [checker](verify.py) reads the [guest logs, callback times and pin
captures](captures.zip), decodes bus ownership, checksums and turnaround,
and compares both successful and partial histories with the submitted traces.
The [results](results.json) include each USB/IP request in order. The second
callback includes the mirrored address change. Wall times and the pause and
delay settings are experiment records. Pin traces alone cannot recover them.

## Repeat a run

Use the [original guest build](../build7/usb_device/linux/README.md), its
local ARM64 Docker image, the [physical archive](../../docs/current-release.md),
Icarus Verilog 14 and a checkout containing commit `0412b55`. The
[runner](replay.py) extracts its frozen test rig in scratch. The container
uses read-only inputs, no network and no image pull. Each run needs a new
output directory.

~~~sh
python3 -B experiments/usb-guest-timing/replay.py \
  --physical "$B7_PHYSICAL" --guest "$B7_USB_GUEST" --out build/usb-running
~~~

Add `--paused` for the original stop-and-resume behavior, `--model gates`
for functional gates or `--extra-ms 5500` to hold the first reply.
Combine the hold with `--descriptor-ms 8000` for the longer initial timeout
on a running guest. A relay failure exits nonzero and leaves `guest.log`,
`timing.json` and `sim/pins.csv`. Omitting `--guest` replays saved requests
without a VM. Such replays are excluded from the table.
