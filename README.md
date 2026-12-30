# mini-tensor-core

Warp-level FP16/BF16 matrix multiply-accumulate (MMA) unit in synthesizable SystemVerilog, with a bit-exact verification environment. The behavior is defined by the frozen specification MMA-SPEC 1.1.

## Operation

`D = A x B + C`

| Operand | Shape | Format |
|---|---|---|
| A | 16 x 16 | FP16 or BF16 |
| B | 16 x 8 | FP16 or BF16 |
| C, D | 16 x 8 | FP32 |

- The host loads ten 1024-bit warp registers, pulses `start`, waits for `done` and reads D.
- 8 dot-product units with 8 multipliers each; every dot-add `c + sum of 8 products` is rounded once, to nearest even.
- Subnormals, signed zeros, infinities and NaN are handled; nothing is flushed to zero.
- D overwrites C, so repeated starts accumulate over a longer K dimension.
- `done` comes 36 cycles after an accepted `start`.

## Interface (`mma_top`)

| Port | Dir | Width | Description |
|---|---|---|---|
| `clk`, `rst_n` | in | 1 | Clock; asynchronous active-low reset |
| `wr_en`, `wr_addr`, `wr_data` | in | 1, 4, 1024 | Register write: 0-3 A, 4-5 B, 6-9 C; ignored while busy |
| `start`, `cfg_bf16` | in | 1 | Start request; 0: FP16, 1: BF16 |
| `busy`, `done` | out | 1 | Operation in progress; completion pulse |
| `rd_en`, `rd_addr`, `rd_data` | in, in, out | 1, 2, 1024 | Read C/D registers, one cycle latency |

## RTL

| File | Content |
|---|---|
| `mma_top.sv` | Top level and dot-product unit array |
| `mma_ctrl.sv` | Sequencer, `busy` / `done` timing |
| `mma_regfile.sv` | A, B and C/D warp registers, fragment layout |
| `mma_fda.sv` | Fused dot-add unit: multiply, align, add |
| `mma_decode.sv` | FP16 / BF16 operand decode |
| `mma_round.sv` | Normalization and FP32 rounding |
| `mma_pkg.sv` | Shared widths and types |

## Verification

A Python golden model produces the stimulus and expected values. A SystemVerilog testbench and black-box assertions check the top-level ports.

| Item | Result |
|---|---|
| Regression (12 tests, 39 runs) | All pass |
| Mandatory functional coverage | 6844 / 6844 |
| RTL code coverage | 99.95 % |

The per-test, assertion and coverage details are in the DV sign-off summary.

## Running

Tools: Questa Altera Starter FSE 2025.2, Verilator 5.054, GNU Make, and Python with pytest and NumPy (MSYS2 UCRT64 on Windows).

Run from the repository root:

```sh
make -C rtl lint     # Verilator -Wall
make -C rtl questa   # Questa compile
make -C dv golden    # golden model tests and vector witnesses
make -C dv regress   # full regression
make -C dv ci        # everything, including self-test, coverage and report
```
