# SPDX-License-Identifier: Apache-2.0
"""Expose the existing single-writer mailbox flag to the SPI host."""
from examples.build7.bridge.firmware import PROFILE, READY
from tools import protocol_program as asm


def observer():
    code = asm.Assembler(PROFILE, instruction_set=asm.SHARED_INSTRUCTION_SET)
    code.emit(asm.out(0), asm.direction(1))
    code.label("read")
    code.emit(asm.data_load(READY), asm.skip_ne(1))
    code.branch("jmp", "busy")
    code.emit(asm.out(0))
    code.branch("jmp", "read")
    code.label("busy")
    code.emit(asm.out(1))
    code.branch("jmp", "read")
    return code.finish().words
