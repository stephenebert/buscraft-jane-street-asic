# Run the MAX31855 acquisition on the final 8×4

> **Earlier design, November 8×4 at 40 MHz.** The [final results](results.md) include the five acquisition boots and the separate delay sweep at 50 MHz.

Linux reads the sensor during diagnostics, before the buffered application
starts. Can Buscraft still deliver the healthy, fault and recovery samples in
order? On the November 22 routed netlist, three boots did, even after seven
extra diagnostic reads. Two more boots exercised deliberate firmware and
controller faults. UART ran on the other engine in all five.

## Check the recorded result

For the 50 MHz chip, [check the historical replays](historical-replays.md#check-the-recordings). The commands below use a separate November 8×4 packet from `buscraft-review-8x4-2026-11-22-standard`. Set `NOVEMBER_ASSETS` to the absolute path of the folder containing that packet and its checksum.

Start in a Buscraft submission checkout and use Python 3.11 or later. The application packet
includes the Linux consoles, SPI and UART pin captures, and their verifier.

```sh
repo=$(git rev-parse --show-toplevel)
mkdir -p "$repo/build"
work=$(mktemp -d "$repo/build/max31855-final-8x4-XXXXXX")
cd "$work"
downloads="${NOVEMBER_ASSETS:?Set NOVEMBER_ASSETS to the November 8x4 downloads directory}"
app=buscraft-8x4-application-supplement-2026-11-23.zip
cp "$downloads/$app" "$downloads/$app.sha256" .
shasum -a 256 -c "$app.sha256"
unzip -q "$app" '*/acquisition/*'
cd buscraft-8x4-application-supplement/acquisition
shasum -a 256 -c SHA256SUMS
tar -xzf buscraft-acquisition-evidence.tar.gz
packet="$PWD/max31855-acquisition"
python3 -B "$packet/verify.py"
```

The check decodes **48 SPI words and 156 UART frames**. In the three successful
boots, Linux read `01941400`, `01951401`, then `ff5c1400`. Skipping the rearm
repeated the last word. Firmware that never advanced repeated the first. The
verifier checks both failures against the application output and wire captures.

## Requirements for a fresh five-boot run

The archived launcher requires the measured Linux ARM64 Docker image. The
release supplies the launcher and the Git repository supplies the kernel and
fixture module. The Docker image must already be in the local engine, or be
loaded from a trusted `docker save` export of that image using `docker load`.
The review assets do not distribute it. A freshly built image with another
ID will fail the launcher's identity check. The archived launcher also needs
the original fixture ref listed below. The submission repository has curated
history and does not carry that ref. Use the recording check for a self-contained
offline verification. The remaining commands document the original launch.

Continue in the same shell. Confirm the local image is present before
preparing the layout. The launcher uses the Unix socket at
`/var/run/docker.sock`, two CPUs and 3 GiB of container memory.

```sh
image=sha256:7d05ca9eaa9251de4bdcc00abf357c9c7e5fa8b860bbc763aa0a2d416decb21e
docker --host unix:///var/run/docker.sock image inspect "$image" \
  --format '{{.Id}} {{.Os}}/{{.Architecture}}'
```

The result must show that image ID and `linux/arm64`. The `NOVEMBER_ASSETS`
folder must also contain the hosted layout, the I²C supplement and its checksum. The I²C supplement contains
the model files used by this same netlist.

```sh
cd "$work"
layout=buscraft-8x4-hosted-layout.zip
cells=buscraft-8x4-i2c-uart-supplement-2026-11-23.zip
cp "$downloads/$layout" "$downloads/$cells" "$downloads/$cells.sha256" .
shasum -a 256 -c "$cells.sha256"
unzip -q "$cells" '*/sources/gates/sg13cmos5l_*.v'
models="$work/buscraft-8x4-i2c-uart-supplement/sources/gates"

python3 -B "$packet/simulate.py" prepare --repository "$repo" \
  --layout "$work/$layout" --models "$models" --output "$work/run"
python3 -B "$packet/simulate.py" run --output "$work/run"
```

Preparation verifies the layout ZIP, both cell models, the extracted netlist
and the pinned guest inputs. It selects fixture source from the repository's
`buscraft-freeze-2026-11-23` tag. The chip simulated is the final 8×4 gate
netlist from hosted run `45102735164`, built from hardware commit `7618e92`.
The five guests run offline against functional gates without SDF delays.
Read `run/evidence/boot/linux-result.json` for the individual case verdicts
and `run/evidence/boot/launch.json` for the overall result and input hashes.
