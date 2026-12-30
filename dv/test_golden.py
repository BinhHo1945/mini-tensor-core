"""Purpose: Validate the golden model against independent expected results.

Parameters: No external files. The random oracle uses a fixed local seed.

Operation and cases: Check Appendix A tiles, encoding and lane mapping,
specials, rounding boundaries, finite FDA agreement with a rational oracle,
and completion-cycle reset retention in the vector scoreboard.
"""

from fractions import Fraction
from io import StringIO
from random import Random

import numpy as np
import pytest

from golden import BF16, FP16, FP32, INFINITY, NAN, SIGN, decode, fda, mma, pack_registers, unpack_registers
from vectors import Schedule, uniform


# Create an otherwise neutral tile for isolated Appendix A cases.
def tile():
    return [[0] * 16 for _ in range(16)], [[0] * 8 for _ in range(16)], [[0] * 8 for _ in range(16)]


# Place one dot product in an otherwise zero tile and compare every output.
@pytest.mark.parametrize(("acc", "products", "expected"), [
    (0x4B800000, {0: 0x3C00, 1: 0x3C00}, 0x4B800001),
    (0x4B800000, {0: 0x3C00, 8: 0x3C00}, 0x4B800000),
    (0x4C000000, dict.fromkeys(range(8), 0x3C00), 0x4C000000),
    (0x4B800000, dict.fromkeys(range(3), 0x3C00), 0x4B800002),
    (0x4B800000, {0: 0x3C00, 1: 0x3800}, 0x4B800001),
    (0x4B800000, {0: 0x3C00, 1: 0xB800}, 0x4B800001),
    (0, {0: 0x7C00}, INFINITY),
])
def test_appendix_isolated(acc, products, expected):
    a, b, c = tile()
    c[0][0] = acc
    for k, code in products.items():
        a[0][k] = code
        b[k][0] = 0x3C00
    computed = mma(pack_registers(a, b, c), FP16)
    expected_c = [[0] * 8 for _ in range(16)]
    expected_c[0] = [expected] + ([NAN] if expected == INFINITY else [0]) * 7
    assert computed == pack_registers(a, b, expected_c)[6:]


# Check the full-tile Appendix examples and the invalid product in A.8.
def test_appendix_full_and_invalid():
    a = [[0x3C00] * 16 for _ in range(16)]
    b = [[0x4000] * 8 for _ in range(16)]
    c = [[0x41200000] * 8 for _ in range(16)]
    words = pack_registers(a, b, c)
    first = mma(words, FP16)
    assert first == (int("42280000" * 32, 16),) * 4
    assert mma(words[:6] + first, FP16) == (int("42940000" * 32, 16),) * 4
    a, b, c = tile()
    a[0][0] = 0x7C00
    expected_c = [[0] * 8 for _ in range(16)]
    expected_c[0] = [NAN] * 8
    assert mma(pack_registers(a, b, c), FP16) == pack_registers(a, b, expected_c)[6:]


# Verify unique element preservation and independent absolute field anchors.
def test_layout():
    a = [[1 + 16 * row + k for k in range(16)] for row in range(16)]
    b = [[257 + 8 * k + col for col in range(8)] for k in range(16)]
    c = [[0x80000000 + 8 * row + col for col in range(8)] for row in range(16)]
    words = pack_registers(a, b, c)
    assert unpack_registers(words) == (a, b, c)
    assert tuple(word & 0xFFFFFFFF for word in words) == (
        0x00020001, 0x00820081, 0x000A0009, 0x008A0089,
        0x01090101, 0x01490141, 0x80000000, 0x80000001, 0x80000040, 0x80000041,
    )
    assert words[0] >> (31 * 32) == (a[7][7] << 16) | a[7][6]
    assert words[9] >> (31 * 32) == c[15][7]


# Translate decoded finite operands to FP64 for an independent encoding audit.
@pytest.mark.parametrize("fmt", [FP16, BF16])
def test_all_encodings_against_numpy(fmt):
    codes = np.arange(65536, dtype=np.uint16)
    if fmt == FP16:
        reference = codes.view(np.float16)
    else:
        reference = (codes.astype(np.uint32) << 16).view(np.float32)
    for code, value in enumerate(reference):
        decoded = decode(code, fmt)
        if np.isnan(value):
            assert decoded.kind == "nan"
        elif np.isinf(value):
            assert decoded.kind == "inf"
            assert decoded.negative == np.signbit(value)
        else:
            magnitude = decoded.significand * 2.0 ** (decoded.exponent - decoded.fraction_bits)
            actual = -magnitude if decoded.negative else magnitude
            assert actual == value
            assert np.signbit(actual) == np.signbit(value)


# Decode finite values directly as fractions without calling the production decoder.
def rational_decode(code, mantissa, exponent_bits):
    field = (code >> mantissa) & ((1 << exponent_bits) - 1)
    bias = (1 << (exponent_bits - 1)) - 1
    exponent = (field or 1) - bias
    value = Fraction((code & ((1 << mantissa) - 1)) + ((1 << mantissa) if field else 0))
    value *= Fraction(2) ** (exponent - mantissa)
    return (-value if code >> (mantissa + exponent_bits) else value), exponent


# Locate the nearest FP32 encoding by binary search on its represented value.
def rational_round(value):
    sign = SIGN if value < 0 else 0
    value = abs(value)
    lower, upper = 0, INFINITY
    while upper - lower > 1:
        middle = (lower + upper) // 2
        if rational_decode(middle, 23, 8)[0] <= value:
            lower = middle
        else:
            upper = middle
    below = rational_decode(lower, 23, 8)[0]
    above = Fraction(2) ** 128 if upper == INFINITY else rational_decode(upper, 23, 8)[0]
    midpoint = (above + below) / 2
    return sign | (upper if value > midpoint or (value == midpoint and lower % 2) else lower)


# Recalculate per-term truncation on the rational grid and apply an exact tiny bias.
def rational_fda(c, av, bv, fmt):
    mantissa, width = (10, 5) if fmt == FP16 else (7, 8)
    terms = [rational_decode(c, 23, 8)]
    for a, b in zip(av, bv):
        a_value, a_exp = rational_decode(a, mantissa, width)
        b_value, b_exp = rational_decode(b, mantissa, width)
        terms.append((a_value * b_value, a_exp + b_exp))
    nonzero = [(value, exponent) for value, exponent in terms if value]
    if not nonzero:
        raise ValueError("Oracle callers shall supply a nonzero finite term")
    unit = Fraction(2) ** (max(exp for _, exp in nonzero) - 24)
    aligned = [value / unit for value, _ in nonzero]
    truncated = [int(value) for value in aligned]
    value = sum(truncated) * unit
    if value and any(a != t for a, t in zip(aligned, truncated)):
        bias = Fraction(2) ** -512
        value += bias if value > 0 else -bias
    return rational_round(value)


# Exercise finite ranges, signs, and permutation invariance in each input format.
@pytest.mark.parametrize("fmt", [FP16, BF16])
def test_rational_oracle(fmt):
    rng = Random(803 + fmt)
    limit = 0x7C00 if fmt == FP16 else 0x7F80
    for _ in range(320):
        av = [rng.randrange(limit) | (rng.randrange(2) << 15) for _ in range(8)]
        bv = [rng.randrange(limit) | (rng.randrange(2) << 15) for _ in range(8)]
        c = rng.randrange(1, INFINITY) | (rng.randrange(2) << 31)
        expected = rational_fda(c, av, bv, fmt)
        assert fda(c, av, bv, fmt) == expected
        assert fda(c, av[::-1], bv[::-1], fmt) == expected


# Separate underflow zero, negative zero, sticky cancellation, and Inf precedence.
def test_boundary_witnesses():
    zeros = [0] * 8
    one = 0x3F80
    assert fda(SIGN, [0x8000] * 8, zeros, BF16) == SIGN
    assert fda(SIGN, zeros, zeros, BF16) == 0
    assert fda(0, [0x8001] + zeros[1:], [1] + zeros[1:], BF16) == SIGN
    assert fda(0, [0x0080] + zeros[1:], [0x3400] + zeros[1:], BF16) == 1
    assert fda(0, [0x7F7F] + zeros[1:], [0x7F7F] + zeros[1:], BF16) == INFINITY
    assert fda(0, [0xFF7F] + zeros[1:], [0x7F7F] + zeros[1:], BF16) == SIGN | INFINITY
    assert fda(INFINITY, [0xFF80] + zeros[1:], [one] + zeros[1:], BF16) == NAN
    assert fda(SIGN | INFINITY, [0x7F81] + zeros[1:], [one] + zeros[1:], BF16) == NAN
    seen = []
    assert fda(0x3F800000, [0xBF80, 0x3300] + zeros[2:], [one, one] + zeros[2:],
               BF16, lambda *event: seen.append(event[-1])) == 0
    assert seen[0].total == 0 and seen[0].sticky


# Check RST-008 using a manually computed 1 + 16 + 16 sequence.
@pytest.mark.parametrize("fmt", [FP16, BF16])
def test_completion_reset_preserves_d(fmt):
    stream = StringIO()
    schedule = Schedule(stream, seed=1)
    words = uniform(fmt)
    schedule.load(words)
    start = schedule.cycle
    schedule.edge(start=True, fmt=fmt)
    for _ in range(35):
        schedule.edge()
    schedule.edge(reset=True, start=True)
    schedule.edge(reset=True)
    schedule.read_all()
    assert tuple(schedule.registers) == words[:6] + (int("41880000" * 32, 16),) * 4
    schedule.execute(fmt)
    assert tuple(schedule.registers[6:]) == (int("42040000" * 32, 16),) * 4

    samples = [row.split() for row in stream.getvalue().splitlines()]
    e35, e36 = samples[start + 35:start + 37]
    assert (e35[0], e35[8], e35[9], e35[-1]) == ("1", "1", "0", "35")
    assert (e36[0], e36[8], e36[9], e36[-1]) == ("0", "0", "0", "36")
    retained_reads = samples[start + 39:start + 43]
    assert [(row[10], row[11]) for row in retained_reads] == [("1", "41880000" * 32)] * 4
