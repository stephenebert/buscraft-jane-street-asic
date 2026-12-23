# USB gamepad replay

**The gamepad sent the pressed report twice. Linux saw one press.** The button pin and the USB data toggle selected one of four pre-encoded packets. On poll 4 the simulated host accepted the pressed report and withheld its acknowledgement. On poll 5 the gamepad repeated the same packet. The host acknowledged the duplicate and discarded it. On poll 6 the release reached Linux. The polls were 10 ms apart in simulated time.

The first firmware kept sending unchanged reports after Linux asked for updates only on changes. I registered a separate trial for the fix. For each version I locked the firmware before a local random draw picked the press and release polls. I ran each version with and without the dropped acknowledgement on RTL and functional routed gates. In all four corrected runs, the Linux 5.13-rc1 USB monitor recorded three completed reports, `00 01 00` (released, pressed, released). The input driver delivered one press and one release.

In an earlier wire-only pilot, I released the button before the retry. The first firmware still repeated the pressed report. That pilot used RTL and routed gates before the first draw. All gamepad gate runs used the submitted netlist without propagation delays.

Download `Buscraft-usb-gamepad.zip` from [the release assets](https://github.com/stephenebert/buscraft-jane-street-asic/releases). These commands use Python 3.11 or newer to decode saved pins and check them against the saved Linux logs. The ZIP’s README gives separate instructions for running new simulations. Start in your download directory and extract into a fresh folder.

~~~sh
echo 'e7f861c8cdd0c8591d89a948bfa44830174021daae73f1cfd00519287dcf95fd  Buscraft-usb-gamepad.zip' | shasum -a 256 -c -
unzip -q Buscraft-usb-gamepad.zip -d buscraft-gamepad
cd buscraft-gamepad
shasum -a 256 -c SHA256SUMS
python3 -B verify.py
~~~

Look for `Corrected gates-drop: 3 idle NAKs, 3 completed Linux reports, BTN_GAMEPAD [1, 0]`. A NAK here means the device had no changed state to send.

I took my Mac’s directory names out of the eight command records and sixteen simulator logs. The logs and working directories use paths from the root of the ZIP. The commands use `python3` and resolve paths from their working directories. The pin recordings, Linux logs and results are unchanged.

## USB retry proof

What if you release the button *before* the host retries? The corrected firmware keeps the outstanding report and its DATA0 or DATA1 toggle until it receives an ACK. Once the host acknowledges the retry, the next poll can report the release. The proof covers a configured endpoint receiving valid, consecutive polls. It assumes the receiver delivers each packet event and the device stays configured.

I also checked the wires for both button states and both toggles. All four cases passed on RTL and again on functional routed gates. The original poll and its retry began 10 ms apart. The other polls were 200 µs apart. For those four host schedules, the RTL proof covers any digital button changes during the retry interval. The USB data edges matched on gates. Two auxiliary receiver signals sometimes changed one 20 ns clock earlier on gates. These tests exercise the device with a simulated host. The Linux result is in the replay above.

Download `Buscraft-USB-retry-proof.zip` from [the release assets](https://github.com/stephenebert/buscraft-jane-street-asic/releases). In your download directory, use Python 3.11 or newer to replay the saved pins and check the report selected by the firmware.

~~~sh
echo '585b61f821b165bd90cdc214fb64f925b01e323374628e9ed4ba48aea8e309cc  Buscraft-USB-retry-proof.zip' | shasum -a 256 -c -
unzip -q Buscraft-USB-retry-proof.zip -d buscraft-usb-retry-proof
cd buscraft-usb-retry-proof
shasum -a 256 -c SHA256SUMS
python3 -B verify.py
~~~

To run the proofs again, use `python3 -B verify.py --prove` in the extracted directory with the Python package `z3-solver` installed and `yosys` on your PATH. I used Z3 4.15.3 and Yosys 0.69+75.
