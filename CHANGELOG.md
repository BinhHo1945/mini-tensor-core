# Changelog

## [0.1.8] - 2026-12-29

### Changed

- README reports MMA-SPEC 1.1 and the current verification results.

## [0.1.7] - 2026-12-29

### Added

- SPEC 1.1 completion-reset checks for suppressed done, retained D, and accumulation without register reload.
- Mandatory special-priority, signed-zero, and signed-sum coverage with bidirectional plan traceability.

### Fixed

- Exercise the negative-zero tile across all output columns in both input formats.

## [0.1.6] - 2026-12-29

### Added

- Frozen MMA specification (MMA-SPEC 1.0).

### Changed

- README describes the operation, interface, verification results and run commands.

### Removed

- Links and file paths from the documents.

## [0.1.5] - 2026-12-29

### Fixed

- Omit filesystem and DUT hierarchy paths from the generated DV summary.

## [0.1.4] - 2026-12-29

### Added

- Regression-wide RTL code coverage from uniquely named Questa UCDB files and a DUT-scoped summary.
- Directed checks for accumulator width, unnormalized products, held-start intermediate reads, ignored writes during arbitration, and reset at the completion boundary.

### Fixed

- Verify done-only A/B writes with a follow-up MMA and distinguish old read data from new C used at an ordinary start edge.

## [0.1.3] - 2026-12-29

### Added

- Pin-level verification suite with seeded vectors, scoreboard, black-box assertions, and checker fault injection.
- Questa regression, traceability checks, coverage counters, and generated sign-off report.

### Fixed

- Questa library and initialization file paths when launched from Windows Python.

## [0.1.2] - 2026-12-29

### Added

- Synthesizable RTL of `mma_top` (MMA-SPEC 1.0): warp register file, sequencer, eight fused dot-add units for FP16 and BF16 operands with FP32 accumulation, and FP32 rounding with special values and subnormals.
- RTL file list and Makefile targets for Verilator lint and Questa compile.

## [0.1.1] - 2026-12-29

### Added

- Exact FP16 and BF16 MMA reference model with Appendix A, encoding, lane mapping, and rational arithmetic tests.

## [0.1.0] - 2026-12-29

### Added

- Verification plan for MMA-SPEC 1.0 with requirement traceability, cycle sampling, and sign-off criteria.
- Ignore rules for local instructions and verification artifacts.
