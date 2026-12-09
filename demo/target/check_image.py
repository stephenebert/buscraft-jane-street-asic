#!/usr/bin/env python3
"""Check linked ARM images, fixed witness layout and reset vectors without deps."""
import json
from pathlib import Path
import struct
import sys


def inspect(path):
    image = Path(path).read_bytes()
    if image[:7] != b"\x7fELF\x01\x01\x01":
        raise ValueError("expected a little-endian ELF32 image")
    header = struct.unpack_from("<16sHHIIIIIHHHHHH", image)
    (_, kind, machine, _, entry, _, shoff, _, _, _, _, shsize,
     shnum, shnames) = header
    if kind != 2 or machine != 40 or shsize != 40:
        raise ValueError("expected an executable ARM ELF32 image")
    sections = [struct.unpack_from("<10I", image, shoff + n * shsize)
                for n in range(shnum)]

    def contents(section):
        return image[section[4]:section[4] + section[5]]

    def string(table, offset):
        return table[offset:table.index(b"\0", offset)].decode("ascii")

    names = contents(sections[shnames])
    by_name = {string(names, section[0]): section for section in sections}
    vectors = by_name[".isr_vector"]
    if vectors[3] != 0x08000000 or vectors[5] != 59 * 4:
        raise ValueError("incorrect medium-density reset vector table")
    initial_sp, reset = struct.unpack_from("<II", contents(vectors))
    if initial_sp != 0x20005000:
        raise ValueError("initial stack must be at the end of 20 KiB SRAM")
    if reset != entry or not reset & 1 or not 0x08000000 <= reset < 0x08010000:
        raise ValueError("invalid Thumb reset entry in flash")
    witness = by_name[".witness"]
    if witness[1] != 8 or witness[3] != 0x20000000 or witness[5] != 24:
        raise ValueError("witness must occupy 24 NOLOAD bytes at SRAM base")
    symtab = by_name[".symtab"]
    strings = contents(sections[symtab[6]])
    symbols = {}
    for offset in range(0, symtab[5], symtab[9]):
        name, value, size, _, _, _ = struct.unpack_from(
            "<IIIBBH", image, symtab[4] + offset)
        symbols[string(strings, name)] = (value, size)
    if symbols.get("demo_witness") != (0x20000000, 24):
        raise ValueError("incorrect C witness symbol")
    if symbols["_bss_end"][0] > initial_sp - 2048:
        raise ValueError("image leaves less than 2 KiB for the stack")
    allocated = [section for section in sections if section[2] & 2]
    for section in allocated:
        start, end = section[3], section[3] + section[5]
        if not (0x08000000 <= start <= end <= 0x08010000 or
                0x20000000 <= start <= end <= 0x20005000):
            raise ValueError("allocated section outside specified flash/SRAM")
    return {"image": str(path), "reset": hex(reset),
            "initial_sp": hex(initial_sp), "witness": hex(witness[3]),
            "witness_bytes": witness[5], "status": "layout checks pass"}


if __name__ == "__main__":
    if len(sys.argv) < 2:
        raise SystemExit("usage: check_image.py image.elf [image.elf ...]")
    for filename in sys.argv[1:]:
        print(json.dumps(inspect(filename), sort_keys=True))
