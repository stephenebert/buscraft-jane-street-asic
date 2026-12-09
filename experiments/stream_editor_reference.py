"""Independent whole-message CRC oracle for the bounded stream-editor gate.

Bits arrive most significant bit first. ``poly`` gives the coefficients below
the implicit x**width term. For a message integer M containing n bits, compute

    remainder((seed << n) XOR (M << width), (1 << width) | poly)
        XOR final_xor

The remainder is over GF(2): subtraction is XOR, and division cancels the
highest remaining term until the dividend has degree less than ``width``.
This implementation packs the complete message and uses integer polynomial
long division. It does not use a per-input-bit LFSR recurrence and shares no
transition helper with a streaming implementation under test.

The caller is responsible for keeping seed/final_xor out of the editor's
configuration. This oracle accepts them only to calculate independent expected
frame checksums. These parameters describe a mathematical convention, not a
claim of compliance with a named CRC standard or reflected bit convention.
"""


def crc(bits, width, poly, seed=0, final_xor=0):
    """Return the width-bit CRC of an iterable of MSB-first integer bits.

    The gate uses widths 8 and 16. Other positive widths are supported so small
    cases can be checked by hand. All polynomial coefficients are programmable,
    including the constant coefficient; ``poly`` excludes the leading term.
    """
    if type(width) is not int or width < 1:
        raise ValueError("width must be a positive integer")
    limit = 1 << width
    for name, value in (("poly", poly), ("seed", seed), ("final_xor", final_xor)):
        if type(value) is not int or not 0 <= value < limit:
            raise ValueError("%s must be an unsigned width-bit integer" % name)
    message = 0
    nbits = 0
    for bit in bits:
        if type(bit) is not int or bit not in (0, 1):
            raise ValueError("message entries must be integer bits")
        message = (message << 1) | bit
        nbits += 1
    dividend = (seed << nbits) ^ (message << width)
    divisor = limit | poly
    while dividend.bit_length() > width:
        dividend ^= divisor << (dividend.bit_length() - width - 1)
    return dividend ^ final_xor


def bits_from_bytes(data):
    """Expand bytes into a list of MSB-first integer bits, without CRC logic."""
    if not isinstance(data, (bytes, bytearray)):
        raise TypeError("data must be bytes or bytearray")
    return [(byte >> shift) & 1 for byte in data for shift in range(7, -1, -1)]
