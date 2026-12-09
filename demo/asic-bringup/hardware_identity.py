# SPDX-License-Identifier: Apache-2.0
"""Supported diagnostic register tuples for the MicroPython and Linux adapters."""

# All supported diagnostic builds return these six words in the same order.
IDENTITY = (('magic', 0xBCF1), ('loader_abi', 0x0100), ('isa', 2),
            ('features', 0x001F), ('program_words', 128), ('build_profile', 3))
EDGE_FEATURE = 0x0020
EDGE_IDENTITY = (('magic', 0xBCF1), ('loader_abi', 0x0100), ('isa', 3),
                 ('features', 0x001F | EDGE_FEATURE), ('program_words', 128), ('build_profile', 4))
SRAM_IDENTITY = (('magic', 0xBCF1), ('loader_abi', 0x0100), ('isa', 5),
                 ('features', 0x00FF), ('program_words', 512), ('build_profile', 0x0501))
QUAD_IDENTITY = (('magic', 0xBCF1), ('loader_abi', 0x0101), ('isa', 6),
                 ('features', 0x01FF), ('program_words', 512), ('build_profile', 0x0601))


WIDE_IDENTITY = (('magic', 0xBCF1), ('loader_abi', 0x0101), ('isa', 7),
                 ('features', 0x03FF), ('program_words', 512), ('build_profile', 0x0701))


def supports_identity(identity, require_edge=False, program_words=128, quad=False, wide=False):
    """Check the entire register tuple, including the type of every word."""
    if not isinstance(identity, dict) or len(identity) != len(IDENTITY):
        return False
    if wide:
        if not quad or program_words != 512:
            return False
        choices = (WIDE_IDENTITY,)
    elif quad:
        if program_words != 512:
            return False
        choices = (QUAD_IDENTITY,)
    elif program_words == 512:
        choices = (SRAM_IDENTITY,)
    elif program_words == 128:
        choices = (EDGE_IDENTITY,) if require_edge else (IDENTITY, EDGE_IDENTITY)
    else:
        return False
    for expected in choices:
        if all(type(identity.get(k)) is int and identity[k] == value for k, value in expected):
            return True
    return False


def uses_edge_shift(words):
    return any(0x8100 <= word <= 0x811f for word in words)
