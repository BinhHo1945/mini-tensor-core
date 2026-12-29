# MMA DV sign-off

Mandatory functional coverage is 6725/6725.

Generated stimulus has witnesses for 6725/6725 mandatory bins. These witnesses require passing DUT checks.

## Regression

| Test | Seed | Result |
|---|---:|---|
| T01 | 1 | PASS |
| T02 | 1 | PASS |
| T03 | 1 | PASS |
| T04 | 1 | PASS |
| T05 | 1 | PASS |
| T06 | 1 | PASS |
| T07 | 1 | PASS |
| T08 | 1 | PASS |
| T09 | 1 | PASS |
| T10 | 1 | PASS |
| T10 | 2 | PASS |
| T10 | 3 | PASS |
| T10 | 4 | PASS |
| T10 | 5 | PASS |
| T10 | 6 | PASS |
| T10 | 7 | PASS |
| T10 | 8 | PASS |
| T10 | 9 | PASS |
| T10 | 10 | PASS |
| T11 | 1 | PASS |
| T11 | 2 | PASS |
| T11 | 3 | PASS |
| T11 | 4 | PASS |
| T11 | 5 | PASS |
| T11 | 6 | PASS |
| T11 | 7 | PASS |
| T11 | 8 | PASS |
| T11 | 9 | PASS |
| T11 | 10 | PASS |
| T12 | 1 | PASS |
| T12 | 2 | PASS |
| T12 | 3 | PASS |
| T12 | 4 | PASS |
| T12 | 5 | PASS |
| T12 | 6 | PASS |
| T12 | 7 | PASS |
| T12 | 8 | PASS |
| T12 | 9 | PASS |
| T12 | 10 | PASS |

## Assertions

| ID | Antecedents | Passes | Failures | Canceled | Status |
|---|---:|---:|---:|---:|---|
| A01 | 17515 | 16935 | 0 | 580 | Exercised |
| A02 | 16935 | 16935 | 0 | 0 | Exercised |
| A03 | 16935 | 16935 | 0 | 0 | Exercised |
| A04 | 1809 | 1809 | 0 | 0 | Exercised |
| A05 | 806127 | 806127 | 0 | 0 | Exercised |
| A06 | 12 | 12 | 0 | 0 | Exercised |
| A07 | 49485 | 49485 | 0 | 0 | Exercised |
| A08 | 94060 | 94060 | 0 | 0 | Exercised |
| A09 | 89077 | 89077 | 0 | 0 | Exercised |
| A10 | 2383 | 2383 | 0 | 0 | Exercised |
| A11 | 4 | 4 | 0 | 0 | Exercised |
| A12 | 2379 | 2379 | 0 | 0 | Exercised |
| A13 | 1809 | 1809 | 0 | 0 | Exercised |
| A14 | 20400 | 20400 | 0 | 0 | Exercised |
| A15 | 640 | 640 | 0 | 0 | Exercised |
| A16 | 1809 | 1809 | 0 | 0 | Exercised |
| A17 | 806127 | 806127 | 0 | 0 | Exercised |

## Functional coverage

| Group | Covered | Required |
|---|---:|---:|
| accumulate | 1 | 1 |
| address | 16 | 16 |
| alignment | 186 | 186 |
| appendix | 10 | 10 |
| arithmetic | 494 | 494 |
| busy_cycle | 35 | 35 |
| busy_start | 35 | 35 |
| busy_write | 560 | 560 |
| chain | 1 | 1 |
| collision | 2 | 2 |
| done_read | 4 | 4 |
| done_start | 1 | 1 |
| encoding | 4 | 4 |
| exponent_source | 4 | 4 |
| format_transition | 4 | 4 |
| half_position | 4096 | 4096 |
| held_start | 1 | 1 |
| idle | 1 | 1 |
| ignored_address | 6 | 6 |
| isolated_fda | 2 | 2 |
| latency | 1 | 1 |
| layout | 1024 | 1024 |
| operand_class | 78 | 78 |
| out_class | 18 | 18 |
| overflow | 2 | 2 |
| read_address | 4 | 4 |
| read_latency | 1 | 1 |
| read_suppression | 4 | 4 |
| reload | 1 | 1 |
| reset_offset | 35 | 35 |
| reset_phase | 2 | 2 |
| reset_release_start | 1 | 1 |
| reset_retention | 1 | 1 |
| reset_write_guard | 1 | 1 |
| reuse_ab | 1 | 1 |
| rounding | 24 | 24 |
| sticky_sign | 4 | 4 |
| subnormal_round | 6 | 6 |
| sum_class | 4 | 4 |
| write_phase | 40 | 40 |
| write_start | 10 | 10 |

Every uncovered entry lacks a passing observation. Exclusions are in the verification plan.

<details><summary>Uncovered mandatory bins</summary>


</details>

## RTL code coverage and known limitations

- See simulator and Verilator coverage logs when available.
- Internal arithmetic bins describe golden predictions. RTL checks use visible results.
- See the plan for structural sign-off limitations and the reset/completion boundary.

## Bugs

No local bug reports.
