// -----------------------------------------------------------------------------
// Purpose:
//   Top level of the warp-level FP16/BF16 matrix multiply-accumulate unit:
//   D = A x B + C, A 16x16, B 16x8, C and D 16x8 FP32 (MMA-SPEC 1.0).
//
// Ports/Parameters (spec 3.1; no parameters):
//   clk      (in,  1)    : clock, rising edge.
//   rst_n    (in,  1)    : asynchronous active-low reset.
//   wr_en    (in,  1)    : write one warp register; ignored while busy.
//   wr_addr  (in,  4)    : 0-3 A0-A3, 4-5 B0-B1, 6-9 C0-C3, 10-15 ignored.
//   wr_data  (in,  1024) : lane l in bits [32l+31:32l].
//   start    (in,  1)    : start request; accepted while busy = 0.
//   cfg_bf16 (in,  1)    : 0: FP16, 1: BF16; captured at an accepted start.
//   busy     (out, 1)    : operation in progress (cycles 1..35).
//   done     (out, 1)    : completion pulse (cycle 36).
//   rd_en    (in,  1)    : read request for a C/D register.
//   rd_addr  (in,  2)    : 0-3 C0-C3.
//   rd_data  (out, 1024) : register content, one cycle after rd_en.
//
// Operation:
//   The controller issues one row of A per cycle, first k = 0..7 for all 16
//   rows, then k = 8..15. The register file delivers that row, the matching
//   half of B and the row of C; eight DPUs compute one fused dot-add each
//   through four stages, and the row is written back to C. The second half
//   reads the intermediate X written by the first, so D overwrites C and
//   repeated starts accumulate over a longer K dimension.
// -----------------------------------------------------------------------------
module mma_top
  import mma_pkg::*;
(
  input  logic             clk,
  input  logic             rst_n,
  input  logic             wr_en,
  input  logic [3:0]       wr_addr,
  input  logic [REG_W-1:0] wr_data,
  input  logic             start,
  input  logic             cfg_bf16,
  output logic             busy,
  output logic             done,
  input  logic             rd_en,
  input  logic [1:0]       rd_addr,
  output logic [REG_W-1:0] rd_data
);

  // Controller to register file and DPUs.
  logic             bf16, issue_half, wb_valid;
  logic [ROW_W-1:0] issue_row, wb_row;

  // Operand and result rows.
  logic [K_HALF-1:0][ELEM_W-1:0]             a_row;
  logic [N_COLS-1:0][K_HALF-1:0][ELEM_W-1:0] b_col;
  logic [N_COLS-1:0][FP32_W-1:0]             c_row, d_row;

  // Handshake, issue order and write-back strobes.
  mma_ctrl u_ctrl (
    .clk        (clk),
    .rst_n      (rst_n),
    .start      (start),
    .cfg_bf16   (cfg_bf16),
    .busy       (busy),
    .done       (done),
    .bf16       (bf16),
    .issue_half (issue_half),
    .issue_row  (issue_row),
    .wb_valid   (wb_valid),
    .wb_row     (wb_row)
  );

  // Warp registers.
  mma_regfile u_regfile (
    .clk     (clk),
    .wr_en   (wr_en && !busy),
    .wr_addr (wr_addr),
    .wr_data (wr_data),
    .rd_en   (rd_en),
    .rd_addr (rd_addr),
    .rd_data (rd_data),
    .issue_half (issue_half),
    .issue_row  (issue_row),
    .a_row      (a_row),
    .b_col      (b_col),
    .c_row      (c_row),
    .wb_valid   (wb_valid),
    .wb_row     (wb_row),
    .d_row      (d_row)
  );

  // Eight DPUs: a shared row of A, one column of B and one C element each.
  for (genvar n = 0; n < N_COLS; n++) begin : g_dpu
    mma_fda u_fda (
      .clk  (clk),
      .bf16 (bf16),
      .a    (a_row),
      .b    (b_col[n]),
      .c    (c_row[n]),
      .d    (d_row[n])
    );
  end

endmodule
