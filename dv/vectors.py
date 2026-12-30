"""Purpose: Generate replayable pin stimulus and expected cycle observations.

Parameters: --test selects T01–T12, --seed selects a deterministic stream,
and --out names the simulator artifact directory. The output is cycles.txt.

Operation: Schedule transactions at sampled rising-edge indices. Emit one
record per cycle with input pins, expected status, and qualified read data.
Capture format and write-before-start state at acceptance.
"""

import argparse
from collections import Counter
import json
from pathlib import Path
from random import Random

from golden import BF16, FP16, SIGN, decode, mma, pack_registers


TESTS = tuple(f"T{index:02}" for index in range(1, 13))
RANDOM_TESTS = {"T10", "T11", "T12"}


# Provide deliberately neutral padding for unused matrix positions.
def tile(a=0, b=0, c=0):
    return [[a] * 16 for _ in range(16)], [[b] * 8 for _ in range(16)], [[c] * 8 for _ in range(16)]


# Use representably distinct finite signatures under both interpretations.
def uniform(fmt):
    one = 0x3C00 if fmt == FP16 else 0x3F80
    return pack_registers(*tile(one, one, 0x3F800000))


# Keep port transactions and spec-predicted state in one ordered stream.
class Schedule:
    # Open with unknown registers and a sampled reset driven by the test.
    def __init__(self, output, seed):
        self.output = output
        self.rng = Random(seed)
        self.cycle = 0
        self.start_cycle = None
        self.last_accept = None
        self.result = None
        self.registers = [None] * 10
        self.pending_read = None
        self.previous_format = None
        self.in_reset = False
        self.coverage = Counter()
        self.detail = False
        self.edge(reset=True, start=True)
        self.edge(reset=True)

    # Record explicit bins independent of simulator waveform transitions.
    def hit(self, group, *key):
        joined = "/".join(map(str, key))
        self.coverage[f"{group}/{joined}" if joined else group] += 1

    # Classify the input conditions that exercise the special-value priority.
    def observe_special(self, c, av, bv, fmt, out):
        c_value = decode(c, 2)
        invalid = c_value.kind == "nan"
        products = []
        if invalid:
            self.hit("special_priority", fmt, "nan", "c")
        for a_code, b_code in zip(av, bv):
            a, b = decode(a_code, fmt), decode(b_code, fmt)
            for role, operand in (("a", a), ("b", b)):
                if operand.kind == "nan":
                    self.hit("special_priority", fmt, "nan", role)
                    invalid = True
            kinds = {a.kind, b.kind}
            if kinds == {"inf", "zero"}:
                orientation = "a" if a.kind == "inf" else "b"
                inf, zero = (a, b) if orientation == "a" else (b, a)
                self.hit("special_priority", fmt, "inf_zero", orientation, int(inf.negative), int(zero.negative))
                invalid = True
            elif "inf" in kinds and "nan" not in kinds:
                products.append((a.negative, b.negative))
        product_signs = [a ^ b for a, b in products]
        infinity_signs = product_signs + ([c_value.negative] if c_value.kind == "inf" else [])
        if invalid:
            if infinity_signs:
                self.hit("special_priority", fmt, "invalid_over_inf")
        elif len(set(infinity_signs)) == 2:
            if len(set(product_signs)) == 2:
                self.hit("special_priority", fmt, "opposite_products")
            if c_value.kind == "inf" and any(sign != c_value.negative for sign in product_signs):
                self.hit("special_priority", fmt, "opposite_c")
        else:
            if len(infinity_signs) > 1:
                self.hit("special_priority", fmt, "same_sign", int(infinity_signs[0]))
            for a, b in products:
                self.hit("special_priority", fmt, "product_xor", int(a), int(b))
        self.hit("special_priority", fmt, out)

    # Classify numeric witnesses from the independent FDA computation.
    def observe(self, c, av, bv, fmt, result, alignment):
        out = value_class(result, 2)
        self.hit("out_class", fmt, out)
        for role, values, width in (("a", av, fmt), ("b", bv, fmt), ("c", [c], 2)):
            for value in set(values):
                category = value_class(value, width)
                self.hit("operand_class", fmt, role, category)
                self.hit("arithmetic", fmt, role, category, out)
        if alignment is None:
            self.observe_special(c, av, bv, fmt, out)
            return
        for index, (gap, lost) in enumerate(zip(alignment.gaps, alignment.lost)):
            if gap is not None:
                self.hit("alignment", fmt, "c" if index == 0 else "product", gap, int(lost))
            else:
                continue
            if lost and alignment.total:
                if index == 0:
                    negative = bool(c & SIGN)
                else:
                    negative = bool((av[index - 1] ^ bv[index - 1]) & 0x8000)
                self.hit("sticky_sign", fmt, int(negative != (alignment.total < 0)))
            if gap == 0:
                self.hit("exponent_source", fmt, "c" if index == 0 else "product")
        exponent, total, sticky = alignment[:3]
        self.hit("sum_class", fmt, (total > 0) - (total < 0), int(sticky))
        if total == 0:
            self.hit("zero_sign", fmt, int(bool(result & SIGN)))
            return
        magnitude = abs(total)
        scale = exponent - 24
        unbiased = magnitude.bit_length() - 1 + scale
        shift = max(unbiased - 23, -149) - scale
        if shift > 0:
            low = magnitude & ((1 << shift) - 1)
            guard = low >> (shift - 1)
            tail = bool(low & ((1 << (shift - 1)) - 1)) or sticky
            self.hit("rounding", fmt, "subnormal" if unbiased < -126 else "normal",
                     guard, int(tail), (magnitude >> shift) & 1)
        if out.endswith("inf"):
            self.hit("overflow", fmt, int(total < 0))
        if unbiased < -126:
            self.hit("subnormal_round", fmt, out)

    # Emit a cycle after applying asynchronous reset but before edge updates.
    def edge(self, *, reset=False, start=False, fmt=FP16, write=None, read=None):
        age = None if self.start_cycle is None else self.cycle - self.start_cycle
        cycle_label = self.cycle - self.last_accept if self.last_accept is not None else -1
        # E36 contains the completed D even if idle reset suppresses done.
        if age == 36:
            self.registers[6:] = self.result
            self.start_cycle = None
        if reset:
            if not self.in_reset:
                self.hit("reset_phase", "busy" if age in range(1, 36) else "idle")
            if age in range(1, 36):
                self.hit("reset_offset", age)
                self.registers = [None] * 10
            self.start_cycle = None
            self.last_accept = None
            self.result = None
            age = None
            assert write is None
            self.hit("reset_write_guard")
        busy = age in range(1, 36)
        done = age == 36
        if done:
            self.hit("latency", age)
        if busy:
            self.hit("busy_cycle", age)
        if busy and start:
            self.hit("busy_start", age)
        accepted = start and not reset and not busy
        if done and accepted:
            self.hit("done_start")
        if not reset and not busy and not start and not done:
            self.hit("idle")
        if accepted and self.in_reset:
            self.hit("reset_release_start")

        address, data = write if write is not None else (0, 0)
        check_read = self.pending_read is not None and not reset
        request = read is not None and not busy and not reset
        if self.pending_read is not None and reset:
            self.hit("read_suppression", "response_reset")
        if request:
            self.hit("read_latency", 1)
            self.hit("read_address", read)
            if done:
                self.hit("done_read", read)
            if write is not None and 6 <= address < 10:
                self.hit("collision", "same" if address == read + 6 else "different")
        else:
            reason = "no_request" if read is None else "request_reset" if reset else "busy"
            self.hit("read_suppression", reason)

        # Return previous content on a same-edge read/write collision.
        if accepted:
            cycle_label = 0
        self.output.write(
            f"{int(not reset)} {int(start)} {fmt} {int(write is not None)} {address:x} {data:0256x} "
            f"{int(read is not None)} {read or 0:x} {int(busy)} {int(done)} "
            f"{int(check_read)} {(self.pending_read or 0):0256x} {cycle_label}\n"
        )
        self.pending_read = self.registers[read + 6] if request else None
        if write is not None:
            self.hit("address", address)
            if address >= 10:
                self.hit("ignored_address", address)
            if busy:
                self.hit("busy_write", age, address)
            else:
                phase = "done_start" if done and accepted else "done" if done else "start" if accepted else "idle"
                if address < 10:
                    self.hit("write_phase", phase, address)
                    if accepted:
                        self.hit("write_start", address)
                    self.registers[address] = data
        if accepted:
            if None in self.registers:
                raise ValueError(f"Uninitialized operands at edge {self.cycle}")
            if self.previous_format is not None:
                self.hit("format_transition", self.previous_format, fmt)
            self.previous_format = fmt
            self.start_cycle = self.cycle
            self.last_accept = self.cycle
            self.result = mma(self.registers, fmt, self.observe if self.detail else None)
        self.in_reset = reset
        self.cycle += 1

    # Load all ten words before an independent operation or after an abort.
    def load(self, words):
        for address, data in enumerate(words):
            self.edge(write=(address, data))
        self.hit("reload")

    # Issue one start and wait through the complete busy window.
    def execute(self, fmt, **initial):
        self.edge(start=True, fmt=fmt, **initial)
        for _ in range(35):
            self.edge()
        self.read_all()

    # Check final C words with one pipelined request per edge.
    def read_all(self):
        for address in range(4):
            self.edge(read=address)
        self.edge()

    # Run an independently loaded tile with numeric coverage enabled as requested.
    def operation(self, fmt, matrices):
        self.load(pack_registers(*matrices))
        self.execute(fmt)


# Classify encoding boundaries without using NumPy or the host rounding mode.
def value_class(code, fmt):
    decoded = decode(code, fmt)
    if decoded.kind == "nan":
        return "nan"
    sign = "-" if decoded.negative else "+"
    fraction_bits = decoded.fraction_bits
    if decoded.kind == "subnormal":
        if decoded.significand == 1:
            return sign + "min_subnormal"
        if decoded.significand == (1 << fraction_bits) - 1:
            return sign + "max_subnormal"
    if decoded.kind == "normal":
        if decoded.exponent == (1 - (15 if fmt == FP16 else 127)) and decoded.significand == 1 << fraction_bits:
            return sign + "min_normal"
        if decoded.exponent == (15 if fmt == FP16 else 127) and decoded.significand == (2 << fraction_bits) - 1:
            return sign + "max_normal"
    return sign + decoded.kind


# Generate the exact Appendix A tile inputs, including both A.7 variants.
def appendix(s):
    s.detail = True
    s.operation(FP16, tile(0x3C00, 0x4000, 0x41200000))
    s.hit("appendix", "A.1")
    s.execute(FP16)
    s.hit("appendix", "A.2")
    s.hit("accumulate")
    s.hit("reuse_ab")
    rows = (
        ("A.3", 0x4B800000, {0: 0x3C00, 1: 0x3C00}, 0x3C00),
        ("A.4", 0x4B800000, {0: 0x3C00, 8: 0x3C00}, 0x3C00),
        ("A.5", 0x4C000000, dict.fromkeys(range(8), 0x3C00), 0x3C00),
        ("A.6", 0x4B800000, dict.fromkeys(range(3), 0x3C00), 0x3C00),
        ("A.7+", 0x4B800000, {0: 0x3C00, 1: 0x3800}, 0x3C00),
        ("A.7-", 0x4B800000, {0: 0x3C00, 1: 0xB800}, 0x3C00),
        ("A.8", 0, {0: 0x7C00}, 0),
        ("A.9", 0, {0: 0x7C00}, 0x3C00),
    )
    for case, acc, products, b_code in rows:
        a, b, c = tile()
        c[0][0] = acc
        for k, code in products.items():
            a[0][k], b[k][0] = code, b_code
        s.operation(FP16, (a, b, c))
        s.hit("appendix", case)
    s.hit("chain")
    s.hit("isolated_fda", 0)


# Route each K through a distinct output column or row and inspect all lanes.
def layout(s):
    for fmt in (FP16, BF16):
        one = 0x3C00 if fmt == FP16 else 0x3F80
        for k in range(16):
            a, b, c = tile()
            for row in range(16):
                a[row][k] = one + row
            for column in range(8):
                b[k][column] = one + column
            for row in range(16):
                for column in range(8):
                    c[row][column] = 0x3F000000 + (row * 8 + column) * 256
                    s.hit("half_position", fmt, row, column, k // 8, k % 8)
            s.operation(fmt, (a, b, c))
        for reg in range(10):
            for lane in range(32):
                for half in range(2 if reg < 6 else 1):
                    s.hit("layout", fmt, reg, lane, half)
    for data in (0, (1 << 1024) - 1, int("aa" * 128, 16), *(1 << bit for bit in range(1024))):
        addr = 6 + s.cycle % 4
        s.edge(write=(addr, data))
        s.edge(read=addr - 6)
        s.edge()


# Build independent scalar witnesses with target terms in either K half.
def witness(s, fmt, acc, products, half=0, c_fill=0, zero_a=0):
    a, b, c = tile(zero_a, 0, c_fill)
    c[0][0] = acc
    for idx, (left, right) in enumerate(products, 8 * half):
        a[0][idx], b[idx][0] = left, right
    s.operation(fmt, (a, b, c))
    s.hit("isolated_fda", half)


# Exercise format classes in every role, precedence, and signed zero.
def classes(s):
    s.detail = True
    for fmt in (FP16, BF16):
        one, sub, inf = (0x3C00, 0x03FF, 0x7C00) if fmt == FP16 else (0x3F80, 0x007F, 0x7F80)
        for sign in (0, 0x8000):
            for code in (0, 1, sub, sub + 1, one, inf - 1, inf, inf + 1, inf | ((sub + 1) >> 1)):
                for half in (0, 1):
                    witness(s, fmt, 0, [(code | sign, one)], half)
                    witness(s, fmt, 0, [(one, code | sign)], half)
            for zero in (0, 0x8000):
                witness(s, fmt, 0, [(inf | sign, zero), (one, inf)], 0)
                witness(s, fmt, 0, [(zero, inf | sign), (one, inf)], 1)
            witness(s, fmt, 0, [(inf | sign, one)] * 2)
        for sign in (0, SIGN):
            for code in (0, 1, 0x7FFFFF, 0x800000, 0x3F800000, 0x7F7FFFFF, 0x7F800000, 0x7F800001, 0x7FC00000):
                witness(s, fmt, code | sign, [])
        # Every product in both halves is -0 and every C element is -0.
        s.operation(fmt, tile(a=0x8000, c=SIGN))
        assert s.registers[6:] == [int("80000000" * 32, 16)] * 4
        for column in range(8):
            s.hit("negative_zero_column", fmt, column)
        witness(s, fmt, 0, [(inf, one), (inf | 0x8000, one)])
        witness(s, fmt, SIGN | 0x7F800000, [(inf, one)])
        witness(s, fmt, 0x7F800000, [(inf, one), (inf | 0x8000, 0)])
        # Suppress a selected finite term with a signed zero so C determines D.
        outputs = (0, SIGN, 1, SIGN | 1, 0x3F800000, 0xBF800000, 0x7F800000, 0xFF800000, 0x7FC00000)
        for sign in (0, 0x8000):
            for code in (0, 1, sub, sub + 1, one, inf - 1):
                neutral = 0 if sign else 0x8000
                for acc in outputs:
                    witness(s, fmt, acc, [(code | sign, neutral)], 1, zero_a=0x8000)
                    witness(s, fmt, acc, [(neutral, code | sign)], 1, zero_a=0x8000)
            for partner in (one, one | 0x8000):
                witness(s, fmt, 0, [(inf | sign, partner)], 1)
                witness(s, fmt, 0, [(partner, inf | sign)], 1)



# Sweep alignment gaps and significand boundaries and include explicit ties.
def alignment(s):
    s.detail = True
    for fmt, bias, bits in ((FP16, 15, 10), (BF16, 127, 7)):
        one = bias << bits
        for half in (0, 1):
            for gap in range(27):
                ref = (127 + gap) << 23
                for frac in (0, 1, (1 << bits) - 1):
                    witness(s, fmt, ref, [(one | frac, one | frac)], half)
                    witness(s, fmt, ref | 1, [(one | frac | 0x8000, one)], half)
                    small = ((127 - gap) << 23) | frac
                    witness(s, fmt, small, [(one, one)], half)
            witness(s, fmt, 0x3F800000, [(one | 0x8000, one), ((bias - 12) << bits, (bias - 13) << bits)], half)
            witness(s, fmt, 0x3F800000, [(one | 0x8000, one), ((bias - 12) << bits, one)], half)
            # The two raw 2.25 products cancel. If either product raises E
            # through renormalization, the 2^-24 residual disappears.
            one_and_half = one | (1 << (bits - 1))
            tiny = (bias - 12) << bits
            witness(s, fmt, 0, [(one_and_half, one_and_half),
                                (one_and_half | 0x8000, one_and_half), (tiny, tiny)], half)
            assert s.registers[6] & 0xFFFFFFFF == 0x33800000
            s.hit("unrenormalized_product", fmt, half)
            # Eight near-four products and C exercise both sides of the
            # signed accumulator range beyond 30-bit representation.
            largest_significand = one | ((1 << bits) - 1)
            expected = 0x4207E002 if fmt == FP16 else 0x42070080
            for negative in (0, 1):
                product = (largest_significand | (negative << 15), largest_significand)
                sign = negative << 31
                witness(s, fmt, 0x3FFFFFFF | sign, [product] * 8, half)
                assert s.registers[6] & 0xFFFFFFFF == (expected | sign)
                s.hit("accumulator_width", fmt, half, negative)
            witness(s, fmt, 0x4BFFFFFF, [(one, one)], half)
            # A negative midpoint with a discarded half-unit exercises S < 0 and sticky.
            witness(s, fmt, 0xCB800000,
                    [(one | 0x8000, one), (((bias - 1) << bits) | 0x8000, one)], half)
            for acc in (0x4B800000, 0x4B800001):
                for whole_product in ([], [(one, one)]):
                    for discarded_product in ([], [((bias - 1) << bits, one)]):
                        witness(s, fmt, acc, whole_product + discarded_product, half)
    for sign in (0, 0x8000):
        for a, b in ((0x7F7F, 0x7F7F), (1, 1), (0x0080, 0x3380), (0x0080, 0x3400)):
            witness(s, BF16, 0, [(a | sign, b)], half=1)
        for acc in (0, 1, 2, 0x7FFFFF):
            for power in (23, 24, 25):
                witness(s, BF16, acc | (SIGN if sign else 0),
                        [(0x0080 | sign, (127 - power) << 7)], half=1)
        for acc in (1, 2):
            witness(s, BF16, acc | (SIGN if sign else 0),
                    [(0x0080 | sign, 0x3380), (0x0080 | sign, 0x3300)], half=1)
        witness(s, BF16, 0x7F7FFFFF | (SIGN if sign else 0),
                [((127 + 103) << 7 | sign, 0x3F80)], half=1)


# Use a one-hot partner matrix to observe 128 encodings independently per tile.
def exhaustive(s):
    for fmt in (FP16, BF16):
        one = 0x3C00 if fmt == FP16 else 0x3F80
        infinity = 0x7C00 if fmt == FP16 else 0x7F80
        for role in ("a", "b"):
            for base in range(0, 65536, 128):
                # Special encodings interact with zero. Isolate these in their
                # own row or column to avoid a different product masking them.
                if (base & 0x7FFF) + 127 >= infinity:
                    exhaustive_special_block(s, fmt, role, one, base)
                    continue
                a, b, c = tile()
                if role == "a":
                    for column in range(8):
                        b[column][column] = one
                    for row in range(16):
                        a[row][:8] = list(range(base + 8 * row, base + 8 * row + 8))
                else:
                    for row in range(16):
                        a[row][row] = one
                        b[row] = list(range(base + 8 * row, base + 8 * row + 8))
                s.operation(fmt, (a, b, c))
            s.hit("encoding", fmt, role, "complete")


# Isolate Inf and NaN codes in the packed exhaustive tiles.
def exhaustive_special_block(s, fmt, role, one, base):
    width = 16 if role == "a" else 8
    for offset in range(base, base + 128, width):
        a, b, c = tile()
        if role == "a":
            for row in range(16):
                a[row][0] = offset + row
            b[0] = [one] * 8
        else:
            for row in range(16):
                a[row][0] = one
            b[0] = list(range(offset, offset + 8))
        s.operation(fmt, (a, b, c))


# Exercise idle read ordering, write arbitration and reset sampling gates.
def idle(s):
    words = uniform(FP16)
    s.load(words)
    for address in range(16):
        s.edge(write=(address, (1 << 1024) - 1 if address >= 10 else words[address]))
    for address in range(4):
        s.edge(read=address, write=(address + 6, address + 1))
        s.edge(read=address)
    s.edge(read=0, write=(7, 0))
    s.edge(reset=True, start=True, read=1)
    s.edge(reset=True, read=2)
    s.read_all()
    s.hit("reset_retention")
    s.execute(FP16)


# Test each busy offset independently against each physical write address.
def busy_stress(s):
    s.load(uniform(FP16))
    for address in range(16):
        for offset in range(1, 36):
            s.edge(start=True)
            for age in range(1, 36):
                s.edge(start=age == offset, write=(address, 0) if age == offset else None,
                       read=address % 4 if age == offset else None)
            s.read_all()
    for _ in range(36):
        s.edge()
    s.execute(FP16)
    s.hit("reuse_ab")


# Verify completion-edge writes through a subsequent read or MMA.
def arbitration(s):
    for phase in ("done", "start", "done_start"):
        for address in range(16):
            a, b, c = tile(0x3C00, 0x3C00, 0x3F800000)
            for row in a:
                row[8:] = [0x4000] * 8
            for row in b[8:]:
                row[:] = [0x4400] * 8
            words = pack_registers(a, b, c)
            s.load(words)
            data = 0 if address < 10 else (1 << 1024) - 1
            if phase == "start":
                s.execute(BF16, write=(address, data), read=address % 4)
                if address >= 10:
                    s.hit("ignored_idle_phase", phase, address)
                continue
            s.edge(start=True)
            for _ in range(35):
                s.edge(fmt=BF16)
            s.edge(start=phase == "done_start", fmt=BF16, write=(address, data),
                   read=address - 6 if 6 <= address < 10 else address % 4)
            if phase == "done_start":
                for _ in range(35):
                    s.edge()
            s.read_all()
            if phase == "done" and (address < 6 or address >= 10):
                # No intervening load may hide a dropped write or an alias.
                if address < 6:
                    actual_image = tuple(s.registers)
                    dropped_write = list(actual_image)
                    dropped_write[address] = words[address]
                    assert mma(actual_image, FP16) != mma(dropped_write, FP16)
                s.execute(FP16)
                if address < 6:
                    s.hit("done_ab_checked", address)
            if address >= 10:
                s.hit("ignored_idle_phase", phase, address)
    for address in range(6, 10):
        # An ordinary accepted start uses new C while the same-edge read
        # independently returns old C at E+1, when the new operation is busy.
        s.load(uniform(FP16))
        s.execute(FP16, write=(address, 0), read=address - 6)
        s.hit("start_read_write_collision", address)


# Hold start high across three accepts while switching the format input.
def held(s):
    s.load(uniform(FP16))
    for cycle in range(108):
        read = cycle // 36 - 1 if cycle in (36, 72) else None
        s.edge(start=True, fmt=(cycle // 36) % 2 if cycle % 36 == 0 else cycle % 2, read=read)
        if read is not None:
            s.hit("held_intermediate_read", read)
    s.read_all()
    s.hit("held_start")
    s.hit("accumulate")


# Sweep abort timing and ensure no old completion survives recovery.
def resets(s):
    offsets = list(range(1, 36)) + [s.rng.randint(1, 35) for _ in range(12)]
    for offset in offsets:
        s.load(uniform(FP16))
        s.edge(start=True)
        for _ in range(1, offset):
            s.edge()
        s.edge(reset=True, start=True, read=0)
        s.edge(reset=True)
        for _ in range(37 - offset):
            s.edge()
        s.load(uniform(BF16))
        s.execute(BF16)
        s.edge(reset=True, start=True)
        s.execute(BF16)
        s.hit("reset_retention")
    # RST-008 treats the first reset-low sample at E36 as idle reset.
    for fmt, one in ((FP16, 0x3C00), (BF16, 0x3F80)):
        a, b, c = tile(one, one, 0x3F800000)
        for row in range(16):
            a[row][8:] = [one + row + 1] * 8
        for row in b:
            row[:] = [one + column + 1 for column in range(8)]
        s.load(pack_registers(a, b, c))
        s.edge(start=True, fmt=fmt)
        for _ in range(35):
            s.edge()
        s.edge(reset=True, start=True, read=0)
        s.edge(reset=True)
        s.read_all()
        s.execute(fmt)
        s.hit("reset_done_boundary", fmt)


# Bias exponents to a shared neighborhood and explicitly draw corner values.
def weighted_tile(rng, fmt):
    bits, bias = (10, 15) if fmt == FP16 else (7, 127)
    center = bias + rng.randint(-10, 10)
    infinity = (2 * bias + 1) << bits
    corners = (0, 1, (1 << bits) - 1, 1 << bits, infinity - 1, infinity, infinity + 1)

    # Concentrate finite samples near the tile exponent center.
    def operand():
        sign = rng.getrandbits(1) << 15
        if rng.randrange(8) == 0:
            return sign | rng.choice(corners)
        exponent = center + rng.choice((-3, -1, 0, 0, 0, 1, 3))
        return sign | (exponent << bits) | rng.getrandbits(bits)

    a, b, c = tile()
    for row in a + b:
        for column in range(len(row)):
            row[column] = operand()
    for row in c:
        for column in range(len(row)):
            row[column] = rng.choice((0, 1, 0x3F800000, 0xBF800000, 0x7F7FFFFF))
    return a, b, c


# Exercise clustered multi-term arithmetic over reproducible numeric streams.
def random_arithmetic(s):
    s.detail = True
    for idx in range(96):
        fmt = idx % 2
        s.operation(fmt, weighted_tile(s.rng, fmt))


# Mix completed operations, persistent C, resets, reads and busy interference.
def soak(s):
    s.load(uniform(FP16))
    for idx in range(1024):
        fmt = s.rng.randrange(2)
        if idx % 16 == 0:
            s.load(pack_registers(*weighted_tile(s.rng, fmt)))
        for _ in range(s.rng.randrange(5)):
            s.edge(read=s.rng.randrange(4))
        if idx % 97 == 0:
            s.edge(start=True, fmt=fmt)
            for _ in range(s.rng.randrange(35)):
                s.edge()
            s.edge(reset=True, start=True)
            s.load(uniform(fmt))
        if idx % 61 == 0:
            s.edge(reset=True)
            s.hit("reset_retention")
        if s.rng.randrange(8) == 0:
            addr = s.rng.randrange(10)
            data = uniform(fmt)[addr] if s.registers[addr] == 0 else 0
            s.edge(write=(addr, data), read=s.rng.randrange(4))
            s.hit("soak_idle_write")
        s.edge(start=True, fmt=fmt)
        for _ in range(35):
            action = s.rng.randrange(8)
            s.edge(start=action == 0, fmt=s.rng.randrange(2),
                   write=(s.rng.randrange(16), 0) if action == 1 else None,
                   read=s.rng.randrange(4) if action == 2 else None)
        s.read_all()
    s.hit("accumulate")


CASES = dict(zip(TESTS, (appendix, layout, classes, alignment, exhaustive, idle, busy_stress,
                         arbitration, held, resets, random_arithmetic, soak)))


# Generate one isolated test/seed stream and its expected coverage manifest.
def generate(test, seed, directory):
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / "cycles.txt").open("w", encoding="ascii", newline="\n") as output:
        schedule = Schedule(output, seed)
        CASES[test](schedule)
        schedule.edge()
    (directory / "stimulus_coverage.json").write_text(
        json.dumps(schedule.coverage, sort_keys=True, indent=2) + "\n", encoding="utf-8"
    )


# Support vector generation from Make and replay scripts.
def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--test", choices=TESTS, required=True)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    generate(args.test, args.seed, args.out)


if __name__ == "__main__":
    main()
