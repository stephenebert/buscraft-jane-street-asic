"""Check the saved 50 MHz word-instruction replay with the Python standard library."""

import argparse
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from zipfile import ZipFile


ROOT = Path(__file__).resolve().parent


def check_hash(data, expected, name):
    if sha256(data).hexdigest() != expected:
        raise ValueError(f"SHA-256 mismatch for {name}")


def receipt(name, original, qualification):
    data = (ROOT / name).read_bytes()
    check_hash(data, qualification["files"][original], name)
    return json.loads(data)


def expected_words(index):
    # Clear, carry, wraparound, then CRC-16/MODBUS of the standard check string.
    words = [0, 256, 0, 0x4B37]
    crc = 0xFFFF
    for byte in b"123456789":
        crc = update_crc(crc, byte)
    if crc != words[-1]:
        raise ValueError("CRC-16 check vector failed")
    for byte in range(index, 256, 4):
        crc = update_crc(crc, byte)
        words.append(crc)
    return words


def update_crc(crc, byte):
    crc ^= byte
    for _ in range(8):
        crc = (crc >> 1) ^ (0xA001 if crc & 1 else 0)
    return crc


def check_engines(rtl, gates):
    engines = rtl["engines"]
    if engines != gates["engines"] or sorted(e["index"] for e in engines) != list(range(4)):
        raise ValueError("Expected matching results for engines 0 through 3")
    for engine in engines:
        index = engine["index"]
        if engine["slots"] != 512 or engine["length"] != 507:
            raise ValueError(f"Engine {index} instruction count mismatch")
        if engine["results"] != expected_words(index):
            raise ValueError(f"Engine {index} word results differ from the reference")


def check_host(archive, gates):
    transport = archive.read("transport.jsonl")
    responses = archive.read("gates.txt")
    check_hash(transport, gates["reference_transport_sha256"], "transport.jsonl")
    check_hash(responses, gates["responses_sha256"], "gates.txt")
    tx = BytesIO(archive.read("requests.txt"))
    rx = BytesIO(responses)
    if rx.readline() != b"READY\n":
        raise ValueError("Missing simulator greeting")

    cycles = 6  # The bridge runs three cycles on each side of reset before READY.
    count = 0
    for count, line in enumerate(BytesIO(transport), 1):
        op, value, reply = json.loads(line)
        if tx.readline() != f"{op} {value}\n".encode():
            raise ValueError(f"Gate request {count} differs from the RTL session")
        if rx.readline() != f"{reply}\n".encode():
            raise ValueError(f"Gate response {count} differs from the RTL session")
        if count == gates["requests"]:
            if (op, value, reply) != (4, 0, "BYE"):
                raise ValueError("Missing final shutdown acknowledgment")
        elif op not in (0, 1, 2) or not reply.startswith("RESP "):
            raise ValueError(f"Unexpected exchange {count}")
        if op == 1:
            cycles += value
    if count != gates["requests"] or count != 516_933 or tx.read(1) or rx.read(1):
        raise ValueError("Wrong exchange count or trailing data")
    return count, cycles


def check_pins(archive, gates, cycles):
    data = archive.read("gate-pins.csv")
    check_hash(data, gates["pins_sha256"], "gate-pins.csv")
    if data != archive.read("rtl-pins.csv"):
        raise ValueError("RTL and gate pin samples differ")
    rows = BytesIO(data)
    if rows.readline() != b"cycle,uo_out,uio_out,uio_oe\n":
        raise ValueError("Unexpected pin header")
    for cycle in range(cycles):
        if not rows.readline().startswith(f"{cycle},".encode()):
            raise ValueError(f"Missing or out-of-order sample at cycle {cycle}")
    if cycles != 260_918 or rows.read(1):
        raise ValueError("Wrong pin sample count")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("qualification", type=Path, nargs="?", default=ROOT.parent / "qualification.json")
    qualification = json.loads(parser.parse_args().qualification.read_bytes())
    rtl = receipt("rtl.json", "compat/third-words/summary.json", qualification)
    gates = receipt("gates.json", "gates/route08/words/summary.json", qualification)
    if qualification["clock_hz"] != 50_000_000 or rtl["clock_ns"] != 20 or gates["clock_ns"] != 20:
        raise ValueError("Expected a 50 MHz replay")
    if gates["netlist_sha256"] != qualification["netlist"] or rtl["netlist"] is not None:
        raise ValueError("Unexpected netlist identity")
    check_engines(rtl, gates)
    with ZipFile(ROOT / "captures.zip") as archive:
        count, cycles = check_host(archive, gates)
        check_pins(archive, gates, cycles)
    print(f"PASS 4 engines, {count:,} host exchanges ({count - 1:,} replies and one shutdown "
          f"acknowledgment), {cycles:,} matching pin samples")


if __name__ == "__main__":
    main()
