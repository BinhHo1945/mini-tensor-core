# FP16/BF16 Tensor MMA Unit (`mma_top`)

| Field | Value |
|---|---|
| Document ID | MMA-SPEC |
| Version | 1.1 |
| Date | 2026-12-29 |
| Status | FROZEN |
| Audience | RTL design engineer, design verification (DV) engineer |

| Version | Date | Change |
|---|---|---|
| 1.0 | 2026-12-29 | Initial frozen specification. |
| 1.1 | 2026-12-29 | A reset in the completion cycle is a reset while idle (RST-002, RST-008, TIM-002). |

Any change requires a version bump and a new history row.

## 1. Introduction

### 1.1 Purpose
This document specifies a warp-level matrix multiply-accumulate (MMA) unit. It computes `D = A x B + C` with A of size 16 x 16, B of size 16 x 8, and C and D of size 16 x 8. A and B are FP16 or BF16. C and D are FP32.

### 1.2 Scope
Synthesizable SystemVerilog RTL and simulation only. Synthesis, timing analysis, FPGA, PPA and backend work are not in scope.

### 1.3 Conventions
- "shall", "shall not", "should" and "may" are used as defined in RFC 2119.
- Bit 0 is the least significant bit.
- `floor(x)` rounds toward minus infinity. `/` in an index formula is integer division.
- Requirement codes are stable. A removed requirement is marked "removed" and its code is not reused.
- This document is the only source of truth for arbitration.

### 1.4 Definitions

| Term | Meaning |
|---|---|
| Warp | 32 lanes, numbered 0 to 31 |
| Warp register | 1024 bits, 32 bits per lane |
| DPU | Dot-product unit with 8 multipliers |
| FDA | Fused dot-add: `c + sum of 8 products`, rounded once |
| Accepted start | `start = 1` sampled while `busy = 0` and `rst_n = 1` |

### 1.5 External reference
NVIDIA PTX ISA, instruction `mma.sync`, shape `m16n8k16`. It is the origin of the fragment layout. The numerics of this unit are defined only by section 5.

## 2. Overview

- One operation: a `m16n8k16` FP16 or BF16 matrix multiply-accumulate with FP32 accumulate.
- Operands are held in an internal register file of warp registers, loaded and read by the host.
- 8 DPUs, 64 multipliers, fixed. There are no parameters.
- D overwrites C, so repeated starts accumulate over a longer K dimension.
- No backpressure. The host writes the registers, issues `start`, waits for `done` and reads D.

## 3. Interface

Single clock domain. All sequential logic uses the rising edge of `clk`.

### 3.1 Ports

| Port | Dir | Width | Reset value | Description |
|---|---|---|---|---|
| `clk` | in | 1 | - | Clock |
| `rst_n` | in | 1 | - | Active-low reset. Asynchronous assert, de-assert synchronous to `clk` |
| `wr_en` | in | 1 | - | Write one warp register |
| `wr_addr` | in | 4 | - | 0-3: A0-A3. 4-5: B0-B1. 6-9: C0-C3. 10-15: ignored |
| `wr_data` | in | 1024 | - | Lane `l` is `[32l+31 : 32l]` |
| `start` | in | 1 | - | Start request |
| `cfg_bf16` | in | 1 | - | Format of A and B. 0: FP16. 1: BF16 |
| `busy` | out | 1 | 0 | Operation in progress |
| `done` | out | 1 | 0 | Completion pulse |
| `rd_en` | in | 1 | - | Read request for a C/D register |
| `rd_addr` | in | 2 | - | 0-3: C0-C3 |
| `rd_data` | out | 1024 | undefined | Register content |

### 3.2 Fragment layout

For lane `l`, let `g = l / 4` and `t = l mod 4`. In A and B registers, each lane holds two 16-bit elements: `h = 0` is bits `[15:0]` and `h = 1` is bits `[31:16]`. In C registers, each lane holds one FP32 element.

| Register | `wr_addr` | Element held by lane `l` |
|---|---|---|
| A0 | 0 | `A[g][2t+h]` |
| A1 | 1 | `A[g+8][2t+h]` |
| A2 | 2 | `A[g][2t+8+h]` |
| A3 | 3 | `A[g+8][2t+8+h]` |
| B0 | 4 | `B[2t+h][g]` |
| B1 | 5 | `B[2t+8+h][g]` |
| C0 | 6 | `C[g][2t]` |
| C1 | 7 | `C[g][2t+1]` |
| C2 | 8 | `C[g+8][2t]` |
| C3 | 9 | `C[g+8][2t+1]` |

| Code | Requirement |
|---|---|
| IF-001 | The matrices A, B and C shall be taken from the registers as in the table above. |
| IF-002 | `rd_addr = j` shall read register Cj. After an operation, Cj holds D with the same layout. |
| IF-003 | A write with `wr_addr` from 10 to 15 shall have no effect. |

## 4. Functional description

| Code | Requirement |
|---|---|
| FUNC-001 | For every `m` in 0..15 and `n` in 0..7: `X = FDA(C[m][n], A[m][0..7], B[0..7][n])`. |
| FUNC-002 | `D[m][n] = FDA(X, A[m][8..15], B[8..15][n])`. |
| FUNC-003 | After `done`, `C[m][n]` shall hold `D[m][n]` for all `m`, `n`. |
| FUNC-004 | An operation shall not change registers A0-A3 and B0-B1. |
| FUNC-005 | `FDA(c, a[0..7], b[0..7])` is `c + sum over i of a[i] * b[i]`, computed as in section 5. |

### 4.1 Microarchitecture

This section is informative. Internal signals are not an interface and are not verified directly.

- Register file: A 4 x 1024, B 2 x 1024, C/D 4 x 1024 bits.
- 8 DPUs. Each DPU has 8 multipliers, an exponent-maximum search, aligners, an adder and a normalize/round stage.
- 4 pipeline stages: multiply and find `E`; align; add; normalize, round and write.
- One row `m` (8 columns) and one half of K are issued per cycle. All 16 rows of the first half are issued before the second half, so `X` is written before it is read.

## 5. Numerics

### 5.1 Formats

| Format | Sign | Exponent | Fraction | Bias |
|---|---|---|---|---|
| FP16 | bit 15 | bits 14:10 | bits 9:0 | 15 |
| BF16 | bit 15 | bits 14:7 | bits 6:0 | 127 |
| FP32 | bit 31 | bits 30:23 | bits 22:0 | 127 |

An exponent field of all ones is Inf (zero fraction) or NaN (non-zero fraction).

| Code | Requirement |
|---|---|
| NUM-001 | A normal number has significand `1.fraction` and exponent `e = exp - bias`. |
| NUM-002 | A subnormal number has significand `0.fraction` and exponent `e = 1 - bias`. Subnormals shall not be flushed to zero, on inputs or results. |

### 5.2 Special values

The FDA shall apply the first matching row, before any arithmetic.

| Code | Condition | FDA result |
|---|---|---|
| NUM-003 | Any of `c`, `a[i]`, `b[i]` is NaN, or any product is `Inf x 0` | `0x7FC00000` |
| NUM-004 | Among the products and `c` there are both `+Inf` and `-Inf` | `0x7FC00000` |
| NUM-005 | Any product or `c` is infinite | Inf with that sign |

The sign of a product is the XOR of the operand signs.

### 5.3 Finite values

A term is `c` or one of the 8 products. Each term has a significand and an exponent:
- `c`: significand `Mc` in [0, 2), exponent `e_c`.
- Product `i`: significand `P = Ma * Mb` in [0, 4), exact, exponent `e_p = e_a + e_b`. It is not renormalized.

| Code | Requirement |
|---|---|
| NUM-006 | `E` shall be the largest exponent among the non-zero terms. Zero terms shall not affect `E`. |
| NUM-007 | Each term shall be converted to the integer `T = sign * floor(abs(value) * 2^(24 - E))`. The magnitude is truncated before the sign is applied. |
| NUM-008 | `sticky` shall be 1 if any term lost a non-zero part in NUM-007, else 0. It does not depend on the signs of those terms. |
| NUM-009 | `S = sum of T`, exact. |
| NUM-010 | If `S != 0`, the result is `(abs(S) + eps * sticky) * 2^(E - 24)`, with the sign of `S`, rounded to FP32 with round-to-nearest, ties to even. `eps` is positive and smaller than any rounding resolution. |
| NUM-011 | If the rounded magnitude is 2^128 or more, the result is Inf with the sign of `S`. |
| NUM-012 | A result below 2^-126 shall be rounded on the FP32 subnormal grid. If it rounds to zero, it is a zero with the sign of `S`. |
| NUM-013 | If every term is a zero with negative sign, the result is `-0`. |
| NUM-014 | In every other case with `S = 0` (including when `sticky = 1`), the result is `+0`. |

Notes (informative):
- `sticky` is added to the magnitude of `S` even when the truncated term has the opposite sign. The result can therefore differ from a correctly rounded exact sum (example A.7).
- The result of an FDA does not depend on the order of its 8 products. It does depend on which products are in the same half of K.
- `abs(T) < 2^26`, so `S` fits in 31 signed bits.
- There are no exception flags.

## 6. Timing

### 6.1 Cycle numbering and sampling

- A signal "in cycle c" is its value at the rising edge that ends cycle c. All ports use this convention.
- **At each rising edge, sample all ports before any register updates caused by that edge. A request sampled at edge E produces a response sampled at edge E+L.**
- "Sampled at edge E" is the value just before edge E. It does not include updates caused by edge E.
- Cycle 0 is the cycle of an accepted start. It ends at edge `E0`. `Ec` is the c-th edge after `E0`.
- The testbench and SVA shall sample the value before the edge (mid-cycle negedge, or preponed values).
- Cycle numbers are defined by this section. They shall not be inferred from waveforms.

L is 36 for `done` after an accepted start and 1 for read data.

### 6.2 One operation

| Cycle | Action (informative) | `busy` | `done` |
|---|---|---|---|
| 0 | Start accepted, `cfg_bf16` captured | 0 | 0 |
| 1-16 | Issue rows 0-15, k = 0..7 | 1 | 0 |
| 17-32 | Issue rows 0-15, k = 8..15 | 1 | 0 |
| 33-35 | Drain the pipeline, write the last rows | 1 | 0 |
| 36 | Complete | 0 | 1 |
| 37 | Idle, if no new start | 0 | 0 |

| Code | Requirement |
|---|---|
| TIM-001 | `busy` shall be 1 in cycles 1..35 and 0 in cycle 36. |
| TIM-002 | `done` shall be 1 in cycle 36 and only in that cycle of the operation. If `rst_n = 0` in cycle 36, RST-001 applies and `done` shall be 0. |
| TIM-003 | `cfg_bf16` shall be sampled only at the edge of an accepted start. |
| TIM-004 | `start` while `busy = 1` shall be ignored. |
| TIM-005 | A `start` sampled in a `done` cycle shall be accepted. That cycle is cycle 0 of the new operation. |
| TIM-006 | A `start` held high shall be accepted in every cycle with `busy = 0`. |
| TIM-007 | A write sampled while `busy = 1` shall be ignored. |
| TIM-008 | A write sampled while `busy = 0` shall take effect, including in the `done` cycle and in the cycle of an accepted start. The operation started in that cycle shall use the new data. |
| TIM-009 | For `rd_en` sampled at edge E with `busy = 0`, `rd_data` shall be valid when sampled at edge E+1. |
| TIM-010 | A read and a write of the same register at the same edge: the read shall return the previous content. |
| TIM-011 | `rd_data` is undefined for a read sampled while `busy = 1`, and in any cycle that does not follow a read. |

### 6.3 Example with absolute times

10 ns clock, `E0` at 100 ns.

| Edge | Time | Sampled values | Register update caused by this edge |
|---|---|---|---|
| E0 | 100 ns | `start=1`, `busy=0`, `done=0` | `busy` rises |
| E1 | 110 ns | `busy=1` | - |
| E35 | 450 ns | `busy=1`, `done=0` | `busy` falls, `done` rises |
| E36 | 460 ns | `busy=0`, `done=1` | `done` falls |
| E37 | 470 ns | `done=0` | - |

For SVA: an accepted start implies `##36 done` when `rst_n = 1` in cycles 1 to 36.

### 6.4 Start in the `done` cycle

| Cycle | `start` | `busy` | `done` |
|---|---|---|---|
| C | 1 | 0 | 1 |
| C+1 | - | 1 | 0 |
| C+36 | - | 0 | 1 |

### 6.5 Reads

| Cycle | `rd_en` | `rd_addr` | `rd_data` |
|---|---|---|---|
| c | 1 | X | - |
| c+1 | 1 | Z | Register X |
| c+2 | 0 | - | Register Z |

A read in the `done` cycle returns the final result.

## 7. Errors and reset

There is no invalid configuration and no error output. Ignored requests are defined by IF-003, TIM-004 and TIM-007.

| Code | Requirement |
|---|---|
| RST-001 | While `rst_n = 0`, `busy` and `done` shall be 0 and `start` shall be ignored. |
| RST-002 | An operation is in progress in cycles 1 to 35. A reset in any of these cycles shall abort it. No `done` shall be issued for it. |
| RST-003 | After an abort, the content of all registers is undefined. The host shall reload them. |
| RST-004 | A reset while idle shall keep the register content. |
| RST-005 | The first rising edge with `rst_n = 1` may accept a start. |
| RST-006 | The host shall not assert `wr_en` while `rst_n = 0`. |
| RST-007 | `rd_data` is undefined if `rst_n = 0` at the request edge or at the response edge. Verification shall not check it. |
| RST-008 | A reset with `rst_n = 1` in cycle 35 and `rst_n = 0` first in cycle 36 is a reset while idle. `done` shall be 0, and every register shall keep its content, with C holding D. |

| Cycle | `rst_n` | `busy` | `done` | Note |
|---|---|---|---|---|
| a-1 | 1 | 1 | 0 | Running |
| a | 0 | 0 | 0 | Aborted at once (asynchronous) |
| a+1 | 1 | 0 | 0 | A start may be accepted |

Registers that were never written hold unknown data. The host shall write all ten registers before the first operation.

## 8. Controllability and observability

| Code | Feature | Method through the top-level ports |
|---|---|---|
| OBS-001 | One FDA | Set the other elements to zero, read one D element |
| OBS-002 | Multiply, align, sticky, round | Choose `C`, `A`, `B` of one element, read D |
| OBS-003 | Two-half chaining | Place products in k = 0..7 or 8..15, compare D |
| OBS-004 | Fragment layout | Give distinct values to the elements, read D |
| OBS-005 | Accumulation | Start again without rewriting C |
| OBS-006 | Latency | Measure the `done` cycle |

## 9. Implementation constraints

| Code | Requirement |
|---|---|
| CON-001 | The RTL shall be synthesizable and free of unintended latches. |
| CON-002 | The RTL shall compile on Verilator and on Questa Altera Starter FSE, and shall pass `-Wall` lint. |
| CON-003 | The RTL shall not use `real`, `shortreal` or simulator floating-point system functions. |
| CON-004 | Verification shall not depend on UVM, `randomize`, `covergroup`, `program` blocks or DPI. |
| CON-005 | The register file and datapath registers need no reset. |

## 10. Acceptance criteria and deliverables

| Deliverable | Acceptance |
|---|---|
| RTL | Top module matches section 3; lint and compile clean; basic RTL tests pass |
| DV | Bit-accurate golden model using exact integer or rational arithmetic; testbench and SVA cover every requirement code; regression passes |

A comparison with native floating-point arithmetic is a sanity check only. It is not a pass/fail criterion.

## 11. Out of scope

INT8 and INT32, FP16 or BF16 output, other tile shapes, other formats, backpressure, exception flags, instruction queue, soft abort.

## Appendix A: Worked examples

Elements that are not listed are `+0`. `cfg_bf16 = 0`. Latency is that of section 6.

| # | Inputs | Result |
|---|---|---|
| A.1 | All A = 1.0 (`0x3C00`), all B = 2.0 (`0x4000`), all C = 10.0 (`0x41200000`) | All D = 42.0 (`0x42280000`) |
| A.2 | Start again after A.1 without writes | All D = 74.0 (`0x42940000`) |
| A.3 | `C[0][0] = 2^24` (`0x4B800000`); `A[0][k] = B[k][0] = 1.0` for k = 0, 1 | `D[0][0] = 0x4B800001` |
| A.4 | As A.3 with k = 0, 8 | `D[0][0] = 0x4B800000` |
| A.5 | `C[0][0] = 2^25` (`0x4C000000`); `A[0][k] = B[k][0] = 1.0` for k = 0..7 | `D[0][0] = 0x4C000000` (the exact sum is 33554440) |
| A.6 | `C[0][0] = 2^24`; `A[0][k] = B[k][0] = 1.0` for k = 0, 1, 2 | `D[0][0] = 0x4B800002` |
| A.7 | `C[0][0] = 2^24`; `A[0][0] = B[0][0] = 1.0`; `A[0][1] = +0.5` (`0x3800`) or `-0.5` (`0xB800`), `B[1][0] = 1.0` | `D[0][0] = 0x4B800001` for both signs |
| A.8 | `A[0][0] = +Inf` (`0x7C00`), `B[0][0] = 0` | `D[0][0] = 0x7FC00000` |
| A.9 | `A[0][0] = +Inf`, `B[0][0] = 1.0` | `D[0][0] = 0x7F800000` |

Walk-through of A.7 with `+0.5`: `E = 24` (from `c`). `T_c = 2^24`, `T_0 = 1`, `T_1 = floor(0.5) = 0` and `sticky = 1`. `S = 2^24 + 1`. The value `16777217 + eps` rounds to 16777218. The second half adds only zeros.

## Appendix B: Requirement summary

| Group | Codes |
|---|---|
| Interface | IF-001 to IF-003 |
| Function | FUNC-001 to FUNC-005 |
| Numerics | NUM-001 to NUM-014 |
| Timing | TIM-001 to TIM-011 |
| Reset | RST-001 to RST-008 |
| Observability | OBS-001 to OBS-006 |
| Constraints | CON-001 to CON-005 |

The port table, the fragment layout table and the format table are also normative.