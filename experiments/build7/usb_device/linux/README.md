# What Linux actually enumerated

An ARM64 QEMU guest ran the unpatched Linux 5.13-rc1 USB core, its USB/IP
virtual host controller and Debian's `lsusb`. On both RTL and functional
gates the kernel selected configuration 1. Its sysfs descriptor file held the
same 18 device bytes and 18 configuration bytes recovered at the pins.
`lsusb` reported `Bus 001 Device 002: ID 1209:b707`. The IDs are test values.
The device has one vendor-defined interface and only the default control pipe.

## Where the adapter sits

The [guest relay](relay.c) attaches an isolated socket pair to the guest's
virtual root port at low speed. The Linux USB core issues the requests.
The relay copies the control headers over a serial console. The [adapter](__init__.py)
passes them to the [digital host](../host.py), which drives tokens and data
packets, decodes replies from the simulated pins and supplies the returned
bytes. The four descriptor reads and SET_CONFIGURATION cross this path in
both directions. The adapter supplies no descriptor bytes. The [checker](check.py)
compares them with the expected bytes after shutdown.

Linux submitted **six** control transfers. Five traversed the
[USB/IP transport](https://www.kernel.org/doc/html/latest/usb/usbip_protocol.html).
The [virtual host controller](https://github.com/torvalds/linux/blob/50bdc4d44110acb5f45670227b16b9fbbaf08527/drivers/usb/usbip/vhci_hcd.c#L753-L772)
completed SET_ADDRESS locally. The relay also recorded every submission and
completion with [usbmon](https://www.kernel.org/doc/html/latest/usb/usbmon.html).
Before sending the next request, the adapter mirrored the exact eight
SET_ADDRESS bytes from usbmon at device address 0 and required a successful
status response. The subsequent requests went to address 2. Linux had
already completed its address request, so it could not see a device-side
failure of that one transfer.

| Linux request | Source for the pin transaction | Returned bytes |
|---|---|---:|
| Read device descriptor, up to 64 | USB/IP | 18 |
| Set address 2 | usbmon | 0 |
| Read device descriptor, 18 | USB/IP | 18 |
| Read configuration header, 9 | USB/IP | 9 |
| Read configuration, 18 | USB/IP | 18 |
| Select configuration 1 | USB/IP | 0 |

The [QEMU wrapper](pause.py) stops the guest while the simulator processes
a request. The simulator waits for the next host action between packets.
The driver sees control transfers. A simulated host schedules the individual
packets and handshakes. This setup tests enumeration at the control-transfer
level, plus separate packet behavior on the digital pins. The adapter supplies
the low-speed attachment. It does not forward physical connection, bus resets,
keep-alives or real-time guest deadlines. No physical USB devices are attached
to QEMU. The container and VM run without a network interface to the outside.

## Check a saved guest

Run these commands from the repository root with Python 3.11 or later. Set
`trace` to one run's guest directory with `guest.log`, `stream.json` and
`guest-build.json`. Neither command starts Docker or QEMU.

~~~sh
python3 -B -m experiments.build7.usb_device.linux.check "$trace"
python3 -B -m experiments.build7.usb_device.linux.controls "$trace"
~~~

The second check validates the bridge file digests and selected guest identity
records. It rejects eleven altered copies, including an address labeled as
ordinary USB/IP traffic, a changed descriptor, a negative completion status and
a forged `lsusb` result. These checks cover the guest record. Reconstructing the
device's replies separately from the pin capture is essential.

## Rebuild the guest

Use a local ARM64 Docker engine. The tested image was built from the existing
[reviewer](../../../../demo/reviewer/Dockerfile) and
[Linux integration](../../../release_integration/Dockerfile) recipes.
Only installing tools and obtaining these upstream inputs needs a network.
The two build stages below check the source archive and the Debian package
by SHA-256 before extraction. Each simulation records its tool versions,
image ID and binary digests. The Linux source archive, Debian package,
kernel and initramfs stay outside the source tree.

~~~sh
docker build --platform linux/arm64 -t buscraft-reviewer-local demo/reviewer
image=buscraft-usb-local
docker build --platform linux/arm64 --build-arg REVIEWER_IMAGE=buscraft-reviewer-local \
  -t "$image" experiments/release_integration
mkdir -p build/usb-inputs
curl -fL https://codeload.github.com/torvalds/linux/tar.gz/50bdc4d44110acb5f45670227b16b9fbbaf08527 \
  -o build/usb-inputs/linux.tar.gz
docker run --rm -v "$PWD/build/usb-inputs:/inputs" -w /inputs "$image" \
  sh -ec 'apt-get update && apt-get download usbutils=1:014-1+deb12u1'
export B7_USB_GUEST="$PWD/build/usb-guest"
python3 -B -m experiments.build7.usb_device.linux.build \
  --image "$image" --linux build/usb-inputs/linux.tar.gz \
  --usbutils build/usb-inputs/usbutils_*_arm64.deb --out "$B7_USB_GUEST"
~~~

The [kernel recipe](kernel.sh) extends the
[existing guest configuration](../../../linux_integration/kernel.config).
The [initramfs recipe](rootfs.sh) installs the relay, BusyBox, the original
`lsusb` executable and its runtime libraries. A separate rebuild reproduced
the kernel and initramfs byte for byte. To run the chip simulation, start at the root of [`buscraft-review-50mhz-r2`](../../../../docs/current-release.md#check-the-tagged-checkout). With Icarus on PATH and
`B7_PHYSICAL` set to the local physical archive, choose fresh output paths.

~~~sh
python3 -B -m experiments.build7.usb_device.host build/usb-rtl rtl --linux
python3 -B -m experiments.build7.usb_device.host build/usb-gates gates --linux
python3 -B -m experiments.build7.usb_device.host build/usb-slow slow --linux
~~~
