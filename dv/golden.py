"""Purpose: Compute bit-exact MMA results independently of the implementation.

Parameters: A/B are unsigned 16-bit encodings and C is FP32. The format
selector is 0 for FP16 and 1 for BF16. Warp words are unsigned 1024-bit values.

Operation: Decode, prioritize specials, align integer magnitudes, and round
each FDA separately. The model returns untimed values. A sink may inspect FDA
inputs and alignment and rounding decisions when collecting stimulus coverage.
"""

from functools import lru_cache
from typing import NamedTuple


FP16, BF16, FP32 = range(3)
FRACTION_BITS = (10, 7, 23)
EXPONENT_BITS = (5, 8, 8)
BIAS = (15, 127, 127)
INFINITY = 0x7F800000
NAN = 0x7FC00000
SIGN = 0x80000000
REGISTER_MASK = (1 << 1024) - 1


# Preserve the decoded exponent separately from the significand scaling.
class Decoded(NamedTuple):
    negative: bool
    exponent: int
    significand: int
    fraction_bits: int
    kind: str


# Preserve product exponents before normalization as required by NUM-006.
class Term(NamedTuple):
    negative: bool
    exponent: int
    significand: int
    fraction_bits: int


# Expose the exact alignment events used to classify otherwise hidden cases.
class Alignment(NamedTuple):
    exponent: int
    total: int
    sticky: bool
    gaps: tuple
    lost: tuple
    integers: tuple


# Decode the three specified formats without host floating-point arithmetic.
@lru_cache(maxsize=131072)
def decode(code, fmt):
    fraction_bits = FRACTION_BITS[fmt]
    exponent_mask = (1 << EXPONENT_BITS[fmt]) - 1
    if not 0 <= code < 1 << (fraction_bits + EXPONENT_BITS[fmt] + 1):
        raise ValueError("Operand is outside its encoding width")
    negative = bool(code >> (fraction_bits + EXPONENT_BITS[fmt]))
    field = (code >> fraction_bits) & exponent_mask
    fraction = code & ((1 << fraction_bits) - 1)
    if field == exponent_mask:
        kind = "nan" if fraction else "inf"
    elif field == 0:
        kind = "subnormal" if fraction else "zero"
    else:
        return Decoded(negative, field - BIAS[fmt], fraction | (1 << fraction_bits), fraction_bits, "normal")
    return Decoded(negative, 1 - BIAS[fmt], fraction, fraction_bits, kind)


# Apply NUM-007 to magnitudes before restoring signs.
def align(terms):
    exponent = max((term.exponent for term in terms if term.significand), default=0)
    integers = []
    gaps = []
    lost = []
    for term in terms:
        if not term.significand:
            gaps.append(None)
            lost.append(False)
            integers.append(0)
            continue
        gap = exponent - term.exponent
        shift = 24 - gap - term.fraction_bits
        if shift >= 0:
            magnitude, remainder = term.significand << shift, 0
        else:
            magnitude, remainder = divmod(term.significand, 1 << -shift)
        gaps.append(gap)
        lost.append(bool(remainder))
        integers.append(-magnitude if term.negative else magnitude)
    return Alignment(exponent, sum(integers), any(lost), tuple(gaps), tuple(lost), tuple(integers))


# Round the integer magnitude on the selected FP32 grid.
def round_fp32(total, exponent, sticky):
    sign = SIGN if total < 0 else 0
    magnitude = abs(total)
    scale = exponent - 24
    unbiased = magnitude.bit_length() - 1 + scale
    spacing = max(unbiased - 23, -149)
    shift = spacing - scale
    if shift > 0:
        quantum = 1 << shift
        retained, discarded = divmod(magnitude, quantum)
        half = quantum >> 1
        # An infinitesimal sticky contribution changes a midpoint, never a non-tie.
        if discarded > half or (discarded == half and (sticky or retained & 1)):
            retained += 1
    else:
        retained = magnitude << -shift

    if unbiased < -126:
        # Retained bit 23 directly encodes the smallest normal if rounding carries.
        return sign | retained
    if retained == 1 << 24:
        retained >>= 1
        unbiased += 1
    if unbiased >= 128:
        return sign | INFINITY
    return sign | ((unbiased + 127) << 23) | (retained & 0x7FFFFF)


# Evaluate one FDA and optionally publish its port-derived numeric evidence.
def fda(c_code, a_codes, b_codes, fmt, observe=None):
    if fmt not in (FP16, BF16) or len(a_codes) != 8 or len(b_codes) != 8:
        raise ValueError("FDA requires FP16 or BF16 and eight products")
    c = decode(c_code, FP32)
    pairs = tuple((decode(a, fmt), decode(b, fmt)) for a, b in zip(a_codes, b_codes))
    terms = [Term(*c[:4])]
    invalid = c.kind == "nan"
    infinities = {c.negative} if c.kind == "inf" else set()
    for a, b in pairs:
        sign = a.negative ^ b.negative
        kinds = {a.kind, b.kind}
        if "nan" in kinds or kinds == {"inf", "zero"}:
            invalid = True
        elif "inf" in kinds:
            infinities.add(sign)
        else:
            terms.append(Term(sign, a.exponent + b.exponent, a.significand * b.significand,
                              a.fraction_bits + b.fraction_bits))
    alignment = None
    if invalid or len(infinities) == 2:
        output = NAN
    elif infinities:
        output = INFINITY | (SIGN if True in infinities else 0)
    else:
        alignment = align(terms)
        if alignment.total:
            output = round_fp32(alignment.total, alignment.exponent, alignment.sticky)
        else:
            output = SIGN if all(term.negative and not term.significand for term in terms) else 0
    if observe is not None:
        observe(c_code, a_codes, b_codes, fmt, output, alignment)
    return output


# Enumerate each word in lane order with its matrix coordinates and field width.
def fragment_layout(register):
    if not 0 <= register < 10:
        raise ValueError("Invalid warp register address")
    for lane in range(32):
        group, thread = divmod(lane, 4)
        if register < 4:
            for half in range(2):
                yield 0, group + 8 * (register % 2), 2 * thread + half + 8 * (register // 2), lane * 32 + half * 16, 16
        elif register < 6:
            for half in range(2):
                yield 1, 2 * thread + half + 8 * (register - 4), group, lane * 32 + half * 16, 16
        else:
            c_register = register - 6
            yield 2, group + 8 * (c_register // 2), 2 * thread + c_register % 2, lane * 32, 32


# Cache the normative mapping because every generated tile uses it.
LAYOUT = tuple(tuple(fragment_layout(register)) for register in range(10))


# Assemble the host image and reject encodings wider than their fields.
def pack_registers(a, b, c):
    matrices = (a, b, c)
    words = []
    for fields in LAYOUT:
        word = 0
        for matrix, row, column, shift, width in fields:
            value = matrices[matrix][row][column]
            if not 0 <= value < 1 << width:
                raise ValueError("Matrix element is outside its encoding width")
            word |= value << shift
        words.append(word)
    return tuple(words)


# Recover the full tile without assuming an internal RTL register structure.
def unpack_registers(words):
    if len(words) != 10 or any(not 0 <= word <= REGISTER_MASK for word in words):
        raise ValueError("Expected ten 1024-bit warp words")
    matrices = (
        [[0] * 16 for _ in range(16)],
        [[0] * 8 for _ in range(16)],
        [[0] * 8 for _ in range(16)],
    )
    for word, fields in zip(words, LAYOUT):
        for matrix, row, column, shift, width in fields:
            matrices[matrix][row][column] = (word >> shift) & ((1 << width) - 1)
    return matrices


# Compute both rounded halves in order and preserve the four C/D output words.
def mma(words, fmt, observe=None):
    a, b, c = unpack_registers(words)
    columns = tuple(zip(*b))
    for row in range(16):
        for column in range(8):
            first = fda(c[row][column], a[row][:8], columns[column][:8], fmt, observe)
            c[row][column] = fda(first, a[row][8:], columns[column][8:], fmt, observe)
    return pack_registers(a, b, c)[6:]
