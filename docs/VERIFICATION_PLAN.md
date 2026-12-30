# Verification Plan for `mma_top`

| Field | Value |
|---|---|
| Revision | 1.2 |
| Date | 2026-12-29 |
| Specification | MMA-SPEC 1.1, frozen |
| Configuration | One unparameterized `mma_top` |

The keywords **shall**, **shall not**, **should**, and **may** have the meanings defined in RFC 2119.

| Revision | Date | Change |
|---|---|---|
| 1.0 | 2026-12-29 | Initial plan for MMA-SPEC 1.0. |
| 1.1 | 2026-12-29 | Add completion-edge write discriminators, numeric width boundaries, and regression-wide RTL coverage. |
| 1.2 | 2026-12-29 | Verify completion-cycle reset retention and enforce numeric coverage traceability. |

## 1. Introduction

| Topic | Direction |
|---|---|
| Goals | Verification shall check bit-exact MMA results, fragment layout, register effects, arbitration, sampled timing, and reset recovery. |
| Scope | Verification shall exercise the 16 × 8 × 16 tile, both input formats, and FP32 C/D through the top-level ports. |
| Normative reference | MMA-SPEC sections 3 through 10 and Appendix A define expected behavior. Use the PTX reference in section 1.5 for fragment context only. |
| Template | Use the SystemVerilog template from the project hardware documentation. Apply the local exceptions for `tb_top`, seeded random-lite stimulus, and black-box SVA. |
| Planning references | Use testpoints, separately identified coverage items, and sign-off criteria. OpenTitan Testplanner, UART DV plan, AES DV plan |
| Exclusions | Other shapes and formats, exception flags, backpressure, queueing, and soft abort are outside the interface. Section 4.1 is informative. |

## 2. DUT and verification environment

| Component | Required deliverable |
|---|---|
| DUT | The suite shall instantiate one `mma_top` with the port names, directions, and widths in section 3.1. Compile RTL only through `rtl/rtl.f`. |
| Testbench | `dv/tb_top.sv` shall contain a flat pin driver, one negedge monitor, bounded helpers, numbered `+TEST` cases, and a scoreboard. It shall load golden input and expected data from files. |
| Golden model | An independent Python model shall emit exact input images and all four expected C/D register words per operation. It shall retain provenance for replay and coverage. |
| Scoreboard | Compare `busy` and `done` on every sampled cycle. Queue expected reads by response edge. Use pre-write data for a collision. Check all 32 lanes of every valid word. Publish D at E36 even if reset suppresses done. Never use an observed DUT result to compute the expected next result. |
| Assertion checker | One module shall receive the DUT port signals. It may maintain history derived from those signals. Instantiate it again on testbench-generated corrupted copies for checker self-test. |
| Coverage | The suite shall collect SV protocol counters and Python-predicted datapath bins. Merge the counts with run status and distinguish applied stimulus from passing observations. |
| Reset | Assert reset asynchronously. Align release with a rising clock edge without a driver/sampler race. To test RST-005, drive start while reset is low and keep it high at the first edge that samples release. |
| Limits | Use plain SystemVerilog, Python, pytest, and manual coverage. License restrictions exclude UVM, randomized classes, functional coverage constructs, program blocks, and DPI. Formal, gate-level, power-aware, FPGA, synthesis, and STA are outside this environment. |

### Environment findings

| Item | Evidence or required qualification |
|---|---|
| Questa | `vsim -version` identifies Questa Altera Starter FPGA Edition 2025.2. Compile and execute SVA on this edition. |
| Python | MSYS2 UCRT64 Python imports pytest 9.2.0 and NumPy 2.5.5. |
| Make and Verilator | GNU Make 4.4.1 runs the regression. Verilator 5.054 passed `-Wall` lint and a coverage instrumentation compile through the RTL file list. |
| RTL file list | The full Questa build and regression used `rtl/rtl.f`. |
| SVA features | Explicit module instances, sequences, delays, and action blocks worked in Questa 2025.2. All 18 assertion faults and four scoreboard faults were detected in selfcheck. |
| DV lint | Questa 2025.2 `vlog -sv -lint` compiled the RTL, testbench, and SVA with zero errors and zero warnings. |
| Coverage tools | Questa 2025.2 accepts `+cover=bcesft` and `-coverage`. Instrument the RTL file list, save one UCDB per regression run, and merge the expected passing runs. Scope the reported metrics to `/tb_top/dut` and its descendants. |
| Workspace | Run GNU Make from the MSYS2 UCRT64 environment with its Python and the installed Questa tools on PATH. Keep generated vectors, logs, work libraries, and waveforms under `sim_out/`. |

## 3. Traceability matrix

SVA entries marked “scoreboard” require data arithmetic or indirect observation. SVA entries marked “scope” document requirements outside the observable DUT interface. Timing SVA shall use port history to enforce timing independently of the vectors.

| Requirement | Rule or scenario | Tests | SVA or limitation | Coverage |
|---|---|---|---|---|
| IF-001 | Spatial mapping of A0–A3, B0–B1, and C0–C3 across every lane and halfword | T02 | Scoreboard | layout |
| IF-002 | Each read address selects the corresponding C/D word | T02, T06 | A09, A10 | read_address |
| IF-003 | Every write address 10–15 is ignored, including on start, done, and done with restart | T06, T07, T08 | A11, scoreboard for A/B | ignored_address, ignored_idle_phase |
| FUNC-001 | First FDA for every tile position | T01, T02, T03, T11 | Scoreboard via a neutral second half | half_position |
| FUNC-002 | Second FDA uses the first rounded result | T01, T02, T03, T11 | Scoreboard | half_position, chain |
| FUNC-003 | Commit all D words by completion | T01, T02, T06, T12 | A09 and scoreboard | done_read, layout |
| FUNC-004 | A and B persist after MMA | T01, T07, T10, T12 | Scoreboard via reuse | reuse_ab |
| FUNC-005 | Eight products and C in each FDA | T01, T03, T04, T05, T11 | Scoreboard | half_position, arithmetic |
| NUM-001 | Decode normal significands, exponents, and signs | T02, T03, T05 | Scoreboard | operand_class |
| NUM-002 | Preserve input and result subnormals | T03, T04, T05 | Scoreboard | operand_class, out_class |
| NUM-003 | Priority of NaN and Inf × ±0 in both operand orders | T01, T03, T05 | Scoreboard | special_priority |
| NUM-004 | Opposite infinities across products or C | T03 | Scoreboard | special_priority |
| NUM-005 | Single sign of infinity and product sign XOR | T01, T03 | Scoreboard | special_priority |
| NUM-006 | Max exponent of nonzero terms, unnormalized product significand | T03, T04 | Scoreboard | exponent_source, alignment, unrenormalized_product |
| NUM-007 | Truncate magnitude before applying sign | T01, T04 | Scoreboard | alignment |
| NUM-008 | OR discarded magnitudes without regard to sign | T01, T04 | Scoreboard | alignment, sticky_sign |
| NUM-009 | Exact signed sum, cancellation and same-sign extremes | T03, T04, T11 | Scoreboard | sum_class, accumulator_width |
| NUM-010 | RNE with guard, sticky, and retained LSB | T01, T04 | Scoreboard | rounding, sticky_sign |
| NUM-011 | Rounded magnitude overflow with either sign | T03, T04 | Scoreboard | overflow |
| NUM-012 | Subnormal rounding, signed underflow to zero, transition to normal | T03, T04 | Scoreboard | subnormal_round |
| NUM-013 | All nine terms are negative zeros in each output column | T03 | Scoreboard | zero_sign, negative_zero_column |
| NUM-014 | Mixed zero signs or exact alignment cancellation with either sticky state | T03, T04 | Scoreboard | zero_sign, sum_class |
| TIM-001 | Cycle 0 idle and cycles 1–35 busy, split 1–16, 17–32, 33–35 | T01, T07, T08, T09 | A01, A05, A17 | busy_cycle |
| TIM-002 | Done at 36 with reset inactive. Done stays low in reset, cycles 1–35, and cycle 37. | T01, T07, T08, T09, T10 | A01, A02, A03, A05, A17, A18 | latency, idle, reset_done_boundary |
| TIM-003 | Capture format only at acceptance | T08, T09, T11, T12 | Scoreboard via distinct FP16/BF16 interpretations | format_transition |
| TIM-004 | Busy-time starts are ignored | T07, T09, T12 | A01, A05, A07 | busy_start |
| TIM-005 | Start at old cycle 36, then new cycles 1 and 36 | T08, T09 | A01, A06 | done_start |
| TIM-006 | Level-sensitive held start accepts at each idle opportunity | T09 | A01, A06 | held_start, held_intermediate_read |
| TIM-007 | Busy-time writes ignored for all addresses and busy offsets | T07, T12 | A01, A08, scoreboard | busy_write |
| TIM-008 | Idle writes, writes on done, and writes concurrent with accepted start | T06, T08, T12 | A12 and scoreboard | write_phase, write_start, done_ab_checked, soak_idle_write |
| TIM-009 | Read at edge E, known and correct data at E+1, including done | T06, T08, T12 | A09, A10 | read_latency, done_read |
| TIM-010 | Same C address read/write returns old value, next read returns new value. An ordinary same-edge start also uses the new C. | T06, T08 | A10, A12 and scoreboard | collision, start_read_write_collision |
| TIM-011 | Busy reads and cycles without a preceding eligible request have undefined data | T06, T07, T12 | A01 and A08 for control, data checks gated | read_suppression |
| RST-001 | Asynchronous assertion clears status and ignores start during reset | T06, T10 | A04, A13, A17 | reset_phase, reset_done_boundary |
| RST-002 | Abort at any busy offset, suppress old completion, recover | T10, T12 | A04, A05, A14 | reset_offset |
| RST-003 | Reload all registers after abort before reissuing start | T10, T12 | Testbench host check | reload |
| RST-004 | Idle reset retains C and indirectly retains A/B | T06, T10, T12 | A10 and scoreboard | reset_retention |
| RST-005 | First edge with reset sampled inactive accepts start | T10, T12 | A01, A15 | reset_release_start |
| RST-006 | Host write enable low during reset | T01–T12 | A16, host contract | reset_write_guard |
| RST-007 | Read data excluded when either request or response edge is in reset | T06, T10 | A09, A10 disable data obligation | read_suppression |
| RST-008 | First reset-low sample at E36 suppresses done and retains D and operands | T10 | A05, A13, A18 and scoreboard | reset_done_boundary |
| OBS-001 | Neutralize the other half and isolate one target FDA | T01, T03, T04 | Scoreboard | isolated_fda |
| OBS-002 | Control products and C to distinguish alignment and rounding | T01, T04 | Scoreboard | alignment, rounding |
| OBS-003 | Move products within or between halves to expose the intermediate rounding boundary | T01, T02, T04 | Scoreboard | chain |
| OBS-004 | Distinct lane signatures and isolated element impulses | T02 | Scoreboard | layout |
| OBS-005 | Repeat without C write | T01, T08, T09, T12 | A06 and scoreboard | accumulate |
| OBS-006 | Measure completion from accepted start | T01, T07, T08, T09, T10, T12 | A01, A05 | latency |
| CON-001 | Synthesizability and absence of unintended latches | T02, T07, T10 plus RTL lint | Scope. Simulation cannot prove synthesizability or the absence of internal latches. | Tool result |
| CON-002 | Questa and Verilator compilation and RTL lint | T01–T12 build prerequisite | Scope. Tool qualification. | Tool result |
| CON-003 | No RTL real types or floating system functions | T01–T05 provide behavioral evidence | Scope. Structural verification requires RTL-side review. | RTL-side evidence |
| CON-004 | Portable DV language subset | T01–T12 build prerequisite | Scope. Audit DV sources and compile with Starter. | Tool result |
| CON-005 | Registers need no reset | T06, T10 | A10 for visible idle retention. Internal reset implementation is outside the interface. | reset_retention |

### Normative tables and examples

| Spec location | Rows and boundaries to cover | Test | SVA or checker | Coverage |
|---|---|---|---|---|
| 3.1 ports | Clock, reset, write enable/address/data, start, config, busy/done, read enable/address/data | T02, T06, T07, T08, T10 | A01, A04, A09–A16 and scoreboard | layout, address, latency, reset_phase |
| 3.2 fragments | A0/A1/A2/A3, B0/B1, C0/C1/C2/C3 for lanes 0–31 and both A/B halfwords | T02 | Scoreboard | layout |
| 5.1 formats | All three formats, both signs, normal/subnormal, signed zeros, infinities, NaN encodings | T03, T05 | Scoreboard | operand_class |
| 6.2 cycle 0 | Idle acceptance and capture | T01, T08 | A01 and scoreboard | latency, format_transition |
| 6.2 cycles 1–16 | Busy, done low | T01, T07 | A01 | busy_cycle |
| 6.2 cycles 17–32 | Busy, done low | T01, T07 | A01 | busy_cycle |
| 6.2 cycles 33–35 | Busy, done low | T01, T07 | A01 | busy_cycle |
| 6.2 cycle 36 | Busy low. Done high with reset inactive and low under reset. | T01, T08, T10 | A01, A02, A18 | latency, reset_done_boundary |
| 6.2 cycle 37 | Idle when there is no replacement start | T01, T07 | A03, A05 | idle |
| 6.3 example | E0, E1, E35, E36, E37 sampled values | T01 | A01, A02, A03 | latency, busy_cycle |
| 6.4 restart | C receives start with done high, C+1 busy, C+36 done | T08, T09 | A06 | done_start |
| 6.5 reads | Request X at c, request Z and response X at c+1, response Z at c+2, done read | T06, T08 | A09, A10 | read_latency, read_address, done_read |
| 7 abort | a−1 running, a reset and idle, a+1 release while idle | T10 | A04, A13–A16 | reset_offset |
| 7 startup and errors | All ten registers initialized before first start, no invalid format, all ignored requests | T02, T06, T07, T10 | A07, A08, A11, A16 and host validity scoreboard | reload, ignored_address, busy_start, busy_write |
| A.1 and A.2 | All 128 outputs are 42, then 74 with no writes | T01 | Scoreboard | appendix, accumulate |
| A.3 and A.4 | Two unit products together or split across halves | T01 | Scoreboard | appendix, chain |
| A.5 | Eight unit products discarded independently | T01 | Scoreboard | appendix, alignment |
| A.6 | Tie with odd retained LSB | T01 | Scoreboard | appendix, rounding |
| A.7 | Both signs of discarded half-unit | T01 | Scoreboard | appendix, sticky_sign |
| A.8 and A.9 | Inf times zero and Inf times one | T01 | Scoreboard | appendix, special_priority |

## 4. Test plan

Each test shall reset the DUT and run independently. Numeric tests shall compare all four output words even when a single element carries the directed case. Each random test shall run ten seeds by default.

| ID | Name | Objective | Stimulus | Checks | Requirements | Seeds |
|---|---|---|---|---|---|---|
| T01 | Worked examples | Reproduce the frozen reference values and basic latency | A.1–A.9 including both A.7 signs. Execute A.2 immediately after A.1 without writes. | All D words and exact timing. | FUNC-001–005, NUM-003, NUM-005, NUM-007–010, TIM-001–002, OBS-001–003, OBS-005–006 | 1 |
| T02 | Fragment and address layout | Detect each lane, register, halfword, and output-position swap | In both formats, sweep A impulses with known B routing and B impulses with known A routing. Sweep C word/lane signatures with zero products. Include all-zero, all-one, alternating, and walking-one C write/read patterns. | Location and value of every signature. Observe both halves and every output position. | IF-001–002, FUNC-001–003, NUM-001, OBS-004, CON-001 | 1 |
| T03 | Classes and priorities | Check all format classes and special-value priority | Rotate signed boundary values through A, B, C, both halves and product slots. Include quiet/signaling NaNs, signed infinities, signed zeros, opposite and same-sign infinities, subnormals, and BF16 overflow. Use negative-zero C and negative-zero products in both halves for every column. | Canonical NaN, product sign XOR, first matching special rule, signed boundaries, and bit-exact negative zero across the full tile in both formats. | FUNC-005, NUM-001–014, OBS-001 | 1 |
| T04 | Alignment and rounding | Drive discriminating witnesses for finite arithmetic | Sweep alignment distances per term kind and both formats. Include magnitude truncation, exponent selection, guard/round/sticky combinations, exact ties, rounding carry, signed overflow, subnormal grid and cancellation. Place witnesses in either half when final D preserves the distinction. | Golden rounding path and final D. Record stimulus provenance for equal-output cases. | NUM-002, NUM-006–014, OBS-001–003 | 1 |
| T05 | Exhaustive 16-bit operands | Exercise every encoding as A and as B for each format | Enumerate all 65,536 values per format and role. Pair with positive one and isolate each tested term per output. Use row/column packing while retaining independent checked output positions. | Complete encoding bitmaps and full result words. | NUM-001–005, FUNC-005 | 1 |
| T06 | Idle register and read protocol | Check read selection, ordering and retention | Walk all addresses and C/AB write targets. Issue adjacent reads, same/different C address concurrent writes, eligible and ineligible reset-overlap reads, and ignored writes 10–15. Reuse A/B after idle reset. | Old-data semantics, E+1 data, no side effects, reset gating and retention. | IF-002–003, FUNC-004, TIM-008–011, RST-001, RST-004, RST-006–007, CON-005 | 1 |
| T07 | Busy interference | Reject busy starts and writes at every busy offset | Sweep write addresses at cycles 1–35, including C and ignored addresses. Inject busy starts and reads. Keep a quiet tail beyond the last possible erroneous completion. Reuse original operands. | Current result and subsequent result unchanged, exact status, no phantom completion. | IF-003, FUNC-004, TIM-001–002, TIM-004, TIM-007, TIM-011, OBS-006, CON-001 | 1 |
| T08 | Completion-edge arbitration | Check simultaneous done, start, read and write | Sweep all write addresses in done-only, start-only, and done-plus-start phases. Read completed C concurrently with a C write. Start a second MMA without reloading after each done-only A/B write. | Check all four result words. Verify a dropped A/B write would change the result. Check old read data, accepted write effects, ignored-address no-effect, and chained latency. | IF-002–003, FUNC-003–004, TIM-003, TIM-005, TIM-008–010, OBS-005–006 | 1 |
| T09 | Held start and format capture | Verify level sensitivity and configuration capture | Hold start across at least three accepts. Flip format while busy. Read one C register on each of the first two done-and-restart edges. Release start while busy and verify an idle tail. | Check intermediate reads, final C, captured formats, and all accept and done timings. | TIM-001–006, TIM-009, OBS-005–006 | 1 |
| T10 | Reset phases and recovery | Verify abort, asynchronous status, retention, and restart | Sweep abort offsets 1–35. For each format, assert reset after E35 and before E36. Read all four C words after release. Start again without writes. Reload all registers after busy aborts. | Check asynchronous status, stale done suppression, all lanes of retained D, and accumulation using retained A/B/C. Check first-edge acceptance after idle reset. | FUNC-003–004, TIM-002, RST-001–008, OBS-005–006, CON-001, CON-005 | 10 |
| T11 | Weighted random arithmetic | Exercise mixed signs and significant multi-term sums | Vary exponent centers by format. Weight nearby exponents, boundary codes, sparse matrices and special classes. Generate vectors deterministically per seed. Use seeded SV choices for selection and scheduling. | Exact D, cross coverage, format capture, exponent clusters. | FUNC-001–002, FUNC-005, NUM-001–014, TIM-003 | 10 |
| T12 | Mixed-operation soak | Exercise prolonged port interactions and accumulation | Per seed, run at least 1,024 completed operations with random idle gaps, writes, reads, busy interference, format changes, and idle/abort resets. Chain multiple starts without rewriting C. Use precomputed numeric paths with seeded protocol scheduling. | Continuous status checking, valid read order, all completed results and post-reset recovery. | IF-002–003, FUNC-003–004, TIM-001–011, RST-001–007, OBS-005 | 10 |

## 5. Assertion plan

Each property shall have an A-number label, a failure message, and an antecedent count. The corruption instance shall count expected failures in action blocks. Use reset disable only for obligations that reset may cancel. Reference state shall come from sampled DUT ports.

| ID | Property | Requirements |
|---|---|---|
| A01 | Accepted start implies `##1 (busy && !done)[*35] ##1 (!busy && done)`, with abort disabled by reset. | TIM-001–002, TIM-004–006, TIM-011, RST-005 |
| A02 | Done implies idle and a qualifying accepted start 36 edges earlier with no intervening reset. | TIM-001–002 |
| A03 | Done implies done low on the next sampled edge. | TIM-002 |
| A04 | At each rising edge during reset, busy and done are known zero, even with start asserted. | RST-001–002 |
| A05 | Compare status against a port-derived accepted-start age counter. With no live operation, prohibit busy and done, including after abort and at cycle 37 without restart. | TIM-001–002, TIM-004, RST-002 |
| A06 | Done and start at edge C require busy at C+1 and completion at C+36, subject to reset. Count held-start opportunities separately. | TIM-005–006, OBS-005 |
| A07 | A busy-time start leaves the existing completion schedule intact. | TIM-004 |
| A08 | A busy-time write or read leaves the existing completion schedule intact. Scoreboard shall check ignored write data through final C and operand reuse. | TIM-007, TIM-011 |
| A09 | A read of initialized C while idle requires known data at E+1 when both edges are outside reset. Busy and reset reads shall create no assertion obligation. | IF-002, FUNC-003, TIM-009, TIM-011, RST-007 |
| A10 | For a valid read from a C word known from port writes, check its E+1 value using the port-observed write history. Use previous content on collision. Preserve the history across idle reset and invalidate affected values across MMA or abort. | IF-002, TIM-009–010, RST-004, RST-007, CON-005 |
| A11 | An ignored-address write shall leave port-known C values invariant for subsequent eligible reads. Numeric comparisons shall check A/B reuse. | IF-003 |
| A12 | An accepted C write shall be visible on a later eligible read when no MMA or replacement write intervenes. Simultaneous MMA data use is checked by the golden scoreboard. | TIM-008–010 |
| A13 | After asynchronous assertion of reset, busy and done shall be known zero at a reset-low falling edge before another rising edge. | RST-001–002 |
| A14 | Once an operation is aborted, no done may occur before the due edge of a newly accepted operation. | RST-002 |
| A15 | On the first released edge with start and idle, busy shall be asserted on the next edge unless reset is asserted again. | RST-005 |
| A16 | The host shall keep write enable low at sampled reset edges. | RST-006 |
| A17 | After initialization by reset, busy and done shall contain no X/Z on sampled edges. | TIM-001–002, RST-001 |
| A18 | When reset first becomes active for the E36 sample, busy and done shall both be zero. Qualify E36 from the accepted-start edge. | TIM-002, RST-008 |

## 6. Coverage plan

Sign-off shall require 100% of applicable mandatory bins. The merger shall report expected bins independently of observed bins. For each hole, report the group, bin key, tests that target it, and evidence or reason for exclusion. Counts tied to failed checks shall remain available for diagnosis.

| Group | Required bins and crosses | Source |
|---|---|---|
| `layout`, `half_position` | Format × A/B register × lane × halfword, C/D register × lane, each tile row × column × K half, each product slot. | Python vector manifest and checked comparisons |
| `operand_class`, `out_class` | Format × role A/B/C × signed zero, signed smallest/largest subnormal, signed smallest/largest normal, ordinary normal, signed Inf, NaN. D bins shall include signed finite normal/subnormal, signed zero, signed Inf, canonical NaN. | Python |
| `encoding` | Complete enumeration of 65,536 codes for each format and A/B role. Credit each format and role only after all tiles pass. | Python enumeration and scoreboard |
| `arithmetic`, `special_priority` | Format × operand role/class × output class, subject to feasible combinations. Distinguish NaN priority, zero × Inf orientation and sign, conflicting product/product or product/C infinities, same-sign infinities, and signs from XOR. | Python |
| `exponent_source`, `alignment` | Format × term kind C/product × exponent gap × lost-part predicate. Cover gaps from 0 through the first gap that removes each selected nonzero significand entirely. Include gap 25 for C and gap 26 for products with significand at least 2. Distinguish sticky supplied by the shifted term from sticky supplied by another term. | Python |
| `rounding`, `sticky_sign` | Format × output grid × guard/sticky/retained-LSB, with exact ties distinguished from above and below. Cover rounding carry and discarded terms matching and opposing the sign of S. | Python |
| `sum_class`, `zero_sign`, `negative_zero_column` | Both formats. Cross negative, zero, and positive S with sticky clear and set. Check both zero signs. Check negative zero for every column with all nine terms negative zero. | Python and T03 scoreboard |
| `overflow`, `subnormal_round` | Both overflow signs, max finite versus Inf boundary, signed subnormal output, half-ULP underflow, signed rounded zero, largest subnormal rounding into the smallest normal. | Python |
| `appendix`, `isolated_fda`, `chain`, `accumulate`, `reuse_ab` | Each example and A.7 sign, either half isolated, split versus grouped products, repeated start without C writes, repeated start without A/B writes. | Python and SV |
| `busy_cycle`, `latency`, `idle`, `busy_start`, `busy_write` | Each busy offset 1–35, latency 36, idle without start, busy start at each offset, busy write at each offset × all 16 addresses. | SV |
| `done_start`, `held_start`, `format_transition` | Restart at done, at least three consecutive held-start accepts, and all ordered pairs of accepted formats. | SV |
| `address`, `ignored_address`, `write_phase`, `write_start` | Ten valid addresses and all six ignored addresses, idle/done/start/done-plus-start phases × address for valid writes. | SV |
| `read_address`, `read_latency`, `done_read`, `collision`, `read_suppression` | Each C address, one-cycle latency, done-cycle request, adjacent requests, same/different-register collisions, no request, busy request, reset at request, reset at response. | SV |
| `reset_phase`, `reset_offset`, `reload`, `reset_retention`, `reset_release_start`, `reset_write_guard` | Initial/reset-between, all busy offsets, asynchronous clear before next rise, release-first-edge start, full reload after abort, all ten registers retained across idle reset, no host writes during reset. | SV and post-reset checks |
| `done_ab_checked`, `ignored_idle_phase` | Each of six A/B addresses observed by a follow-up MMA after a done-only write. All six ignored addresses observed in start-only, done-only, and done-plus-start phases. | T08 scoreboard |
| `held_intermediate_read`, `reset_done_boundary`, `soak_idle_write` | Read at each intermediate completion under held start. Check reset at E36, retained D, and accumulation without writes for both formats. Check mixed accepted reads and writes in soak. | T09, T10, and T12 scoreboard and status assertions |
| `unrenormalized_product` | Both formats and both K halves. Opposite products of magnitude 2.25 cancel. The checked 2^-24 residual would disappear if either product raised E through normalization. | T04 scoreboard |
| `accumulator_width`, `start_read_write_collision` | Both signs of an aligned sum wider than 30 signed bits, for both formats and halves. Read old C and compute with new C at an ordinary same-register read, write, and start for each C address. | T04 and T08 scoreboard |

| Exclusion or qualification | Reason |
|---|---|
| Finite or Inf output from any FDA containing a NaN | NUM-003 requires canonical NaN. The next half also propagates it. |
| Finite output with Inf C or an infinite product in that FDA | NUM-003–005 limit the result to Inf or NaN. Cross coverage shall distinguish isolated operand Inf from an Inf × zero invalid product. |
| Sticky-free disappearance of a nonzero aligned term | If its entire positive magnitude is below one integer unit, truncation loses a nonzero part. A no-loss global sticky bin at the same gap requires a different nonzero significand that survives exactly. |
| Term-local truncation loss at gap 0 for these formats | The largest fractional bit count is 23 for C and 20 for an FP16 product. Scaling by 2^24 preserves all bits at gap 0. Apply the same bit-count rule to other impossible term-local bins. |
| FP16 product-driven FP32 overflow or below-grid FP32 underflow | The magnitude of each FP16 product is below 2^32. Each nonzero product lies on a grid of at least 2^-48 before alignment. With FP16 operands and FP32 C, a subnormal C can pass through if large terms are absent, but the products cannot create a result below the FP32 subnormal grid. Use BF16 for signed overflow and subnormal rounding witnesses. |
| Undefined `rd_data` and unknown register contents | Sections 6.2 and 7 provide no expected value. Exercise the requests and count suppression without comparing data. |
| Intermediate operation and direct A/B state | No port exposes X, A/B, aligner state, sum, or sticky. Use discriminating result vectors. Keep equal-output stimulus bins labeled predicted. |

`S=0, sticky=1` is reachable. Use C=1, a product of −1, and a nonzero product of 2^-25 in one half. Set all other products to zero. E=0, the first two T terms cancel, and the small term is entirely discarded. FP16 can generate 2^-25 from 2^-12 × 2^-13. BF16 can generate the same value.

## 7. Reference model and cross-validation

| Area | Required check |
|---|---|
| Decode | Represent each finite significand with integer bits and a power of two. Retain raw signs for zeros and distinguish Inf from NaN. Cross-check all FP16 encodings against NumPy. Check BF16 with exact embedding into the high 16 bits of FP32 and a NumPy view. |
| Special cases | Evaluate NUM-003 through NUM-005 in priority order. Compare hexadecimal outputs. |
| Finite FDA | Use the exponent field-derived exponents for nonzero terms. Keep product significands unnormalized. Truncate each magnitude individually, OR discarded bits, and sum signed integers exactly. |
| FP32 conversion | Treat epsilon symbolically. It breaks an exact rounding midpoint upward in magnitude when sticky is set. Select the normal or subnormal grid and apply RNE, including carry and overflow. Handle the zero rules separately. |
| Tile | Round the first FDA to FP32, decode it as C for the second FDA, and pack the complete output tile into the four C/D words. |
| Independent comparisons | Check every Appendix A result, independent hand-derived cases, pack/unpack bijections, permutation invariance within a single half, sign symmetry where zero rules permit it, and a rational FDA oracle. Native floating-point comparisons shall serve as sanity checks for exact cases only. |
| Vector contract | Store format, operation index, ten input words, and four expected output words or equivalent per-cycle transaction records. Store generator seed and coverage provenance. Validate file shape, widths, truncation, and consumption. |

## 8. Sampling and cycle mapping

The negedge immediately preceding rising edge E represents the cycle ending at E. Drive at the negedge and sample after a short delay within that half-cycle. Assign the cycle number from the scheduled rising edge. An accepted start defines its own E0 even when the same edge is E36 of the preceding operation. SVA shall observe preponed rising-edge values. Hold driven inputs through the next rising edge. Asynchronous reset probes shall use explicit offsets and shall not derive an operation cycle from a signal transition.

| §6.3 clock example | Driving/sampling negedge | Rising edge | Sampled expectation |
|---|---|---|---|
| Accept | 95 ns | E0 at 100 ns | `start=1, busy=0, done=0` |
| First busy | 105 ns | E1 at 110 ns | `busy=1, done=0` |
| Last busy | 445 ns | E35 at 450 ns | `busy=1, done=0` |
| Complete | 455 ns | E36 at 460 ns | `busy=0, done=1` |
| Idle | 465 ns | E37 at 470 ns | `busy=0, done=0` if no new start |

With a 2 ns monitor offset, the completion observation occurs at 457 ns and still represents E36 at 460 ns. The acceptance property uses an overlapped implication followed by `##36 done`. The uninterrupted busy sequence starts at E1 and ends at E35. A read driven at 455 ns is sampled at E36. Its response is checked at the next negedge that represents E37 and at `##1` in SVA.

For RST-008, drive reset low at 451 ns, one nanosecond after the E35 sample. The monitor at 457 ns and SVA at E36 shall both observe zero status. The scoreboard shall publish D before applying the idle reset rule. After release, reads shall compare against this D. The next accepted operation shall reuse A, B, and D without a host write.

## 9. Regression and sign-off

| Gate | Required behavior |
|---|---|
| Entry points | `dv/Makefile` shall provide `compile`, `run TEST= SEED=`, `regress SEEDS=`, `golden`, `cov`, `report`, `selfcheck`, `lint`, `ci`, and `clean`. `make ci` shall run golden, lint, selfcheck, full regression, traceability validation, and reporting. |
| Build | Run all simulator commands in `sim_out/`. Lint DV and compile full RTL plus DV on Questa. Lint RTL and check RTL compilation on Verilator through the file list. Qualify license-limited options and record the results. |
| Code coverage | CI shall collect one RTL UCDB for each test and seed in the functional regression. Merge only databases produced by that invocation. Report scope-filtered statement, branch, condition, expression, toggle, and FSM summary percentages. Keep annotated implementation files outside the DV review. |
| Regression | The first full-DUT regression shall include T01–T12. Run deterministic tests once and random tests at least ten times by default. Print and retain all seeds. Use per-test and global watchdogs. |
| Logging | Report test ID, seed, vector/position, spec cycle, expectation, observation, and spec section. Use `[INFO]`, `[PASS]`, and `[FAIL]`. Classify runs by exit status and the `ALL TESTS PASSED`, `TEST FINISHED WITH`, and `TIMEOUT` markers. |
| Replay | Support `+VERBOSE` and `+WAVE`. Automatically replay each failing seed with waves. Use the first run for regression accounting. |
| Checker self-test | Inject expected-result faults for each scoreboard check kind. Drive a second instance of the SVA checker with corrupted port copies and verify a deliberate failure for each A-number. Record antecedent, pass, and fail counts. Do not modify RTL. |
| Traceability | CI shall extract requirement codes from the frozen spec and validate matrix mappings against implemented tests and assertion labels. Compare the coverage plan groups and mandatory-bin groups in both directions. Qualify detection by removing a group from a temporary bin catalog and requiring trace failure. |
| Sign-off report | Generate `dv/results/summary.md` with per-test/seed status, assertion results and vacuity, overall and group coverage, exclusions and holes, code coverage availability, open/closed bugs, and known limitations. |
| Acceptance | Require passing golden tests, clean lint, passing self-test, a passing full regression, complete traceability, exercised assertion antecedents, and coverage closure. Unavailable structural evidence and code-coverage tool limitations shall be explicit. |
| Bugs | Report confirmed RTL mismatches in `bug_reports/BUG-NNN.md` with test, seed, format/configuration, spec section, input stimulus, expected value, observed value, and cycle. Rerun the exact seed and full regression after an RTL fix. Record corrected DV bugs under CHANGELOG Fixed. |

## 10. Risks, assumptions and open points

| Reference | Risk or open point | Handling |
|---|---|---|
| §3.1, §7 RST-005 | Release is described as synchronous. A testbench drive exactly at a sampling edge can race DUT sampling. | Release after a rising-edge sample using a deterministic scheduling region. Exercise the next rising edge as the first edge that samples high. |
| §6.2 TIM-002, §7 RST-002 and RST-008 | The first reset-low sample distinguishes busy abort from completion-cycle idle reset. | Test all offsets 1–35 separately from E36. Require D retention at E36. |
| §3.2, §4, §8 | A common permutation of K positions in A and B within one FDA leaves every exact FDA input term multiset unchanged. | Check independent fragment effects with routed signatures. A joint, within-half permutation is observationally equivalent through the ports. |
| §8, §9 CON-001, CON-003, CON-005 | Internal arithmetic states, synthesizability, forbidden internal constructs, and internal register resets are not directly observable. | Check external discriminators and tool diagnostics. Record remaining structural evidence as RTL-side scope. |
| §6.2 TIM-007, §7 RST-003–004 | No direct A/B read port exists. An inadvertently overwritten value may be numerically masked. | Reuse operands with discriminating partner patterns and check all results after busy writes and idle reset. |
| §5.2–5.3 | Special values or a second rounding may mask a first-half difference. | Use directed neutral halves and choose downstream products that expose the intermediate value when practical. |
| Environment | Questa and Verilator runs require the real RTL file list and the qualified tools. | Record blocked runs and available local evidence when a dependency is unavailable. |
