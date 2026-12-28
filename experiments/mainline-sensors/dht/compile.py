"""Compile each model from the Build 7 sources before booting any guest."""
from chip import livechip
from fast import livechip as fast
from hashlib import sha256

# Use the same assembler as the original DHT11 study.
for name, expected in {
    "protocol_program.py": "dd815014f87fba3be71292a310f02643096a89b792666808b2ee649d2e8d877f",
    "hardware_profile.py": "02a0aa89071340de04c481a52507d424997d29e3d5c72d730c4f4cd51f66785a",
}.items():
    assert sha256((livechip.REPO / "tools" / name).read_bytes()).hexdigest() == expected, name
for engine in ("rtl", "gates", "verilator"):
    image = fast.build() if engine == "verilator" else livechip.build(engine)
    print(engine, sha256(image.read_bytes()).hexdigest(), flush=True)
