# Decode public pins with sigrok

The [inventory](inventory.md) starts with all 60 raw logic decoders in Debian's
`libsigrokdecode4` 0.5.3-4. Seven measurements or generic tools and four
parallel bus roles are outside the eight-pad screen. **49 decoders started**
on a synthetic input. Starting a decoder says nothing about whether a program
can implement that protocol.

The [pilot](pilot.json) checks two saved MDIO sessions, each simulated in RTL and
again on the final gates without propagation delays. The unmodified decoder identified all
nine transactions in each recording, including the expected error when
address 2 did not answer. The following read from address 1 succeeded.
Flipping the first returned payload bit in each of the four copies changed
exactly the expected read. These are rechecks of the [earlier
trial](../../blind/README.md), so they contribute no new protocols.

## Reproduce from the repository root

Use Docker and Python 3.11 or later. The existing
[pinned recipe](../../../independent_i2c_decoder/Dockerfile) installs
`sigrok-cli` 0.7.2-1+b1, `libsigrok4` 0.5.2-4 and the decoder package.
The first command needs the registry and Debian snapshot if the image is
absent. It sends only the Dockerfile to the build. The checks run without
a network or a mounted workspace. No third-party decoder code is vendored.

~~~sh
docker build -t protocol-independent-i2c:4dccfc19c9eb16be - < experiments/independent_i2c_decoder/Dockerfile
python3 -B -m experiments.build7.census.external.inventory
python3 -B -m experiments.build7.census.external.pilot
python3 -B -m experiments.build7.census.external.runner \
  results/build7/blind/mdio/gates/pins.csv mdio '{"mdc":0,"mdio":1}' --annotations decode
~~~

The inventory check reads installed decoder declarations, checks their
channel lists with the [sigrok command line](https://sigrok.org/wiki/Sigrok-cli)
and compares the SHA-256 of each decoder's `pd.py` with the saved list.
Its `--write` option replaces the inventory and table. The pilot also
checks the inventory, then runs one short synthetic trace per eligible
decoder. Silence is allowed only in that startup screen. A separate synthetic
SWIM synchronization pulse verifies the native session path.

## Using the reader

~~~python
from experiments.build7.census.external.runner import decode, read_csv

rows = read_csv("results/build7/blind/mdio/gates/pins.csv")
annotations = decode(rows, "mdio", {"mdc": 0, "mdio": 1}, annotations="decode")
~~~

Each row is `(ns, host, drive, pads, oe)`. Only the timestamp and selected
bits of the resolved public `pads` enter the decoder. Capture the initial
levels at time zero and retain a terminal sample after the last transition.
The reader floors timestamps to a 20 ns grid by default, rejects colliding
changes, and accepts `step_ns=1` for finer checks. Use the original timestamps
for precise setup and hold measurements. SWIM receives a native sigrok
session so the sampling rate is known when the decoder starts. Other
decoders receive a VCD. Idle periods remain intact.

The result contains `start_ns`, `end_ns`, `decoder` and `text` per annotation.
By default all classes are returned. A class filter can omit warnings.
Pass decoder parameters in `options`, for example `{"baudrate": 115200}`
for UART. The caller must compare the expected payload, timing, pin
ownership and fault response. Receipt of annotations alone is insufficient.
