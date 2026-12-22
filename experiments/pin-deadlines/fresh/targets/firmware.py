"""Assemble two independent, single-engine targets for Buscraft's wide profile.

Run with the Buscraft checkout on PYTHONPATH. Only the public assembler is used.
The host sends no data to the loader after START.
"""
import json
from pathlib import Path

from tools import protocol_program as a
from tools.hardware_profile import WIDE

CLK, DOUT, DIN, SEL = range(4)
DRIVE = 1 << DOUT


def jtag_image():
    """TMS-controlled TAP subset. Four-bit IR, USER 2 (eight bits) or BYPASS."""
    p = a.Assembler(WIDE, instruction_set=a.WORD_INSTRUCTION_SET)

    # Enter each state just *after* a rising edge. Its outgoing transition
    # depends on TMS at the following rise. Keep TDO off outside scans.
    def state(name, low, high):
        p.label(name)
        p.emit(a.wait_pin(CLK, 0), a.wait_pin(CLK, 1))
        p.branch("jpin", high, SEL, 1)
        p.branch("jmp", low)

    def scan(name, update, bypass=False):
        # The first falling edge after Capture -> Shift launches bit 0.
        # Later edges use the same PC, with direction already enabled.
        p.label(name + "_launch")
        p.emit(a.edge_shift(CLK, 0, DOUT), a.direction(DRIVE),
               a.wait_pin(CLK, 1), a.in_bit(DIN, right=not bypass))
        if bypass:  # TX[0] now follows the previous TDI sample.
            p.emit(a.copy_rx())
        p.branch("jpin", name + "_launch", SEL, 0)
        # Exit1. Release on the next fall, including when entering Pause.
        p.label(name + "_exit1")
        p.emit(a.wait_pin(CLK, 0), a.direction(0), a.wait_pin(CLK, 1))
        p.branch("jpin", update, SEL, 1)
        state(name + "_pause", name + "_pause", name + "_exit2")
        state(name + "_exit2", name + "_launch", update)

    # W holds {selected instruction (2 or 0), saved USER byte}.
    p.label("reset")
    p.emit(a.word_clear())
    state("reset_hold", "idle", "reset_hold")
    state("idle", "idle", "select_dr")
    state("select_dr", "capture_dr", "select_ir")
    state("select_ir", "capture_ir", "reset")

    p.label("capture_ir")
    p.emit(a.load(1), a.acc_load(0), a.rx_from_acc(),
           a.wait_pin(CLK, 0), a.wait_pin(CLK, 1))
    p.branch("jpin", "ir_exit1", SEL, 1)
    scan("ir", "update_ir")
    p.label("update_ir")
    # Four LSB-first inputs occupy RX[7:4]. Preserve the saved USER byte.
    p.emit(a.skip_ne(2 << 4))
    p.branch("jmp", "select_user")
    p.emit(a.word_read(), a.acc_load(0))
    p.branch("jmp", "commit")
    p.label("select_user")
    p.emit(a.word_read(), a.acc_load(2))
    p.branch("jmp", "commit")

    p.label("capture_dr")
    p.emit(a.word_read(), a.copy_rx(), a.rx_from_acc(),
           a.wait_pin(CLK, 0), a.wait_pin(CLK, 1))
    p.branch("jpin", "bypass_exit1", SEL, 1)
    p.emit(a.skip_ne(2))
    p.branch("jmp", "user_launch")
    p.emit(a.load(0))  # BYPASS captures zero, regardless of the saved USER byte.
    scan("bypass", "updated", bypass=True)
    scan("user", "commit")
    p.label("commit")
    p.emit(a.word_load())
    state("updated", "idle", "select_dr")
    return p.finish()


def microwire_image():
    """One write-enabled x8 cell at address 0x12. DATA lives in ACC."""
    p = a.Assembler(WIDE, instruction_set=a.WORD_INSTRUCTION_SET)

    def receive(name):
        # The CS check also catches an abort while SK is held low.
        p.emit(a.count(8))
        p.label(name + "_low")
        p.emit(a.wait_pin(CLK, 0))
        p.label(name + "_rise")
        p.branch("jpin", "idle", SEL, 0)
        p.branch("jpin", name + "_rise", CLK, 0)
        p.emit(a.in_bit(DIN))
        p.branch("loop", name + "_low")

    p.label("idle")
    p.emit(a.wait_pin(SEL, 0), a.wait_pin(SEL, 1))
    p.label("start_low")
    p.emit(a.wait_pin(CLK, 0))
    p.label("start_rise")
    p.branch("jpin", "idle", SEL, 0)
    p.branch("jpin", "start_rise", CLK, 0)
    p.branch("jpin", "start_low", DIN, 0)
    p.emit(a.wait_pin(CLK, 0), a.wait_pin(CLK, 1))
    p.branch("jpin", "read", DIN, 1)

    # RX receives the low opcode bit followed by all seven address bits.
    receive("write_header")
    p.emit(a.skip_ne(0x80 | 0x12))
    p.branch("jmp", "data")
    p.branch("jmp", "idle")
    p.label("data")
    receive("write_data")
    p.emit(a.acc_load(0), a.acc_add_rx())
    p.branch("jmp", "idle")

    p.label("read")
    receive("read_header")
    p.emit(a.skip_ne(0x12))
    p.branch("jmp", "dummy")
    p.branch("jmp", "idle")
    p.label("dummy")
    p.emit(a.set_pin(DOUT, 0), a.direction(DRIVE), a.rx_from_acc(),
           a.copy_rx(reverse=True), a.count(8))
    p.label("next")
    p.emit(a.wait_pin(CLK, 0))
    p.label("read_launch")
    p.emit(a.wait_pin(CLK, 1), a.shift(DOUT))
    p.branch("loop", "next")
    p.emit(a.wait_pin(SEL, 0), a.direction(0))
    p.branch("jmp", "idle")
    return p.finish()


def build(out):
    """Return the decimal program counters used for the response data."""
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    info = {}
    for name, image, label in (("jtag", jtag_image(), "user_launch"),
                               ("microwire", microwire_image(), "read_launch")):
        pc = image.labels[label]
        info[name] = dict(labels=image.labels, words=len(image.words),
                          qualifier_pc=pc, data_pc=pc + int(name == "microwire"),
                          pcs=[pc] * 8)
        (out / (name + ".hex")).write_text("".join(f"{w:04x}\n" for w in image.words))
        lines = []
        for addr, word in enumerate(image.words):
            marks = " ".join(k for k, v in image.labels.items() if v == addr)
            lines.append(f"{addr:03d}  {word:04x}" + (f"  {marks}" if marks else ""))
        (out / (name + ".lst")).write_text("\n".join(lines) + "\n")
    (out / "images.json").write_text(json.dumps(info, indent=2) + "\n")
    return info


if __name__ == "__main__":
    build(Path(__file__).resolve().parent)
