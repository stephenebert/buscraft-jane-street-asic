# SPDX-License-Identifier: Apache-2.0
"""CPython upload boundary for assembled images and declared target capabilities.

Raw Engine.replace/Loader.replace remain untyped transports for low-level tests.
This helper validates the final image before calling them. The selected ISA is
an operator declaration on legacy hardware. Edge shifts require a live ID. Use
upload_verified_program for hardware identity and instruction-memory readback.
"""
import hashlib
from collections.abc import Mapping

from tools.hardware_profile import QUAD, ROUTING, SRAM, WIDE, profile
from tools.protocol_program import (
    Program, BASE_INSTRUCTION_SET, EDGE_INSTRUCTION_SET, supports_instruction_set,
    validate_instruction_set, validate_words,
)


def default_upload_profile(engine):
    """Infer the SRAM variant only from an explicit adapter declaration."""
    declared = getattr(engine, "hardware_profile", None)
    return declared if declared in (SRAM, QUAD, WIDE) else ROUTING


def supports_identity(identity, require_edge=False, program_words=128, quad=False, wide=False):
    # Legacy uploads can run from a tools-only installation.
    from importlib import import_module
    board = import_module("demo.asic-bringup.hardware_identity")
    return board.supports_identity(identity, require_edge, program_words, quad, wide)


def upload_program(engine, program, *, hardware_profile=None,
                   hardware_instruction_set=BASE_INSTRUCTION_SET,
                   allow_terminal_pause=False):
    """Validate a Program, replace only the selected engine, and return a receipt.

    Defaults accept the frozen instruction set. Candidate byte operations need
    explicit byte-ops-v1 target selection. The caller owns reset, clock, routing
    and serialized transport access; this helper does not START execution.
    """
    if hardware_profile is None:
        hardware_profile = default_upload_profile(engine)
    target = validate_instruction_set(hardware_instruction_set, hardware_profile)
    if not isinstance(program, Program):
        raise ValueError("upload requires an assembled Program with ISA metadata")
    required = validate_instruction_set(program.instruction_set, hardware_profile)
    if not supports_instruction_set(target, required):
        raise ValueError("program instruction set is not supported by the declared target")
    if not isinstance(program.labels, Mapping) or any(type(name) is not str for name in program.labels):
        raise ValueError("program labels must map string names to loaded addresses")
    labels = dict(program.labels)
    words = tuple(validate_words(program.words, hardware_profile, labels=labels,
                                 instruction_set=required, allow_terminal_pause=allow_terminal_pause))
    replace = getattr(engine, "replace", None)
    if not callable(replace):
        raise ValueError("target must provide a replace(words) transport")
    if getattr(engine, "hardware_profile", hardware_profile) != hardware_profile:
        raise ValueError("transport hardware profile differs from the declared target")
    identity = None
    capacity = profile(hardware_profile)["program_words"]
    requires_edge = supports_instruction_set(target, EDGE_INSTRUCTION_SET)
    if requires_edge or capacity > 128:
        requirement = f"{capacity}-word SRAM profile" if capacity > 128 else EDGE_INSTRUCTION_SET
        identify = getattr(engine, "identify", None)
        if not callable(identify):
            raise ValueError(f"{requirement} requires live hardware identification before upload")
        observed = identify()
        if not supports_identity(observed, require_edge=requires_edge, program_words=capacity,
                                 quad=hardware_profile in (QUAD, WIDE), wide=hardware_profile == WIDE):
            raise ValueError(f"{requirement} is unsupported by the connected hardware")
        identity = dict(observed)
    receipt = replace(words)
    if (not isinstance(receipt, Mapping) or type(receipt.get("words_loaded")) is not int
            or receipt["words_loaded"] != len(words)):
        raise RuntimeError("transport did not confirm the requested word count")
    result = dict(schema="buscraft-program-upload-v1",
                hardware_profile_declared=hardware_profile,
                hardware_instruction_set_declared=target, program_instruction_set=required,
                capability_source="caller declaration; no hardware capability readback",
                image_encoding="uint16-little-endian",
                image_sha256=hashlib.sha256(b"".join(word.to_bytes(2, "little") for word in words)).hexdigest(),
                words_requested=len(words), labels=labels,
                allow_terminal_pause=allow_terminal_pause, transport_receipt=dict(receipt))

    if identity is not None:
        result["hardware_identity"] = dict(identity)
        result["capability_source"] = "hardware identity before upload"
    return result
