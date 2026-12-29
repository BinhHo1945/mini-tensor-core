# mini-tensor-core

Warp-level FP16/BF16 matrix multiply-accumulate unit (`mma_top`): `D = A x B + C` with A 16 x 16, B 16 x 8, and FP32 C and D 16 x 8. The behavior is defined by [docs/SPEC.md](docs/SPEC.md).

## RTL

| File (`rtl/`) | Content |
|---|---|
| `mma_top.sv` | Top level and DPU array |
| `mma_ctrl.sv` | Sequencer, `busy` / `done` timing |
| `mma_regfile.sv` | A, B and C/D warp registers, fragment layout |
| `mma_fda.sv` | Fused dot-add unit: multiply, align, add |
| `mma_decode.sv` | FP16 / BF16 operand decode |
| `mma_round.sv` | Normalization and FP32 rounding |
| `mma_pkg.sv` | Shared widths and types |

An operation takes 36 cycles from an accepted `start` to `done`.

## Checks

Run from the repository root:

```sh
make -C rtl lint     # Verilator -Wall
make -C rtl questa   # Questa compile
```
