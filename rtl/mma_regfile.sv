// -----------------------------------------------------------------------------
// Purpose:
//   Warp register file of the unit: A0-A3, B0-B1 and C0-C3.
//
// Ports/Parameters:
//   clk     (in,  1)    : clock.
//   wr_en   (in,  1)    : host write, already qualified with !busy.
//   wr_addr (in,  4)    : 0-3 A, 4-5 B, 6-9 C, 10-15 ignored (IF-003).
//   wr_data (in,  1024) : warp register value.
//   rd_en   (in,  1)    : host read request.
//   rd_addr (in,  2)    : C register index.
//   rd_data (out, 1024) : register content, one cycle after rd_en.
//   issue_half (in, 1)  : half of K being issued.
//   issue_row  (in, 4)  : row m being issued.
//   a_row   (out, 8 x 16)     : A[m][k] of the issued half.
//   b_col   (out, 8 x 8 x 16) : B[k][n] of the issued half, per column n.
//   c_row   (out, 8 x 32)     : C[m][n] per column n.
//   wb_valid (in, 1)    : write the result row.
//   wb_row  (in,  4)    : row m of the result.
//   d_row   (in,  8 x 32)     : D[m][n] per column n.
//
// Operation:
//   Flip-flop storage without reset (CON-005, RST-004). The read is registered,
//   so a read and a write at the same edge return the old content (TIM-010).
//   The fragment layout of spec 3.2 reduces to plain slices:
//     A: register {half, m[3]}, row m[2:0] is the 128-bit slice m[2:0];
//     B: register half, column n is the 128-bit slice n;
//     C: register {m[3], n[0]}, lane 4*m[2:0] + n/2.
//   Host writes (idle) and result writes (busy) never collide.
// -----------------------------------------------------------------------------
module mma_regfile
  import mma_pkg::*;
(
  input  logic             clk,
  input  logic             wr_en,
  input  logic [3:0]       wr_addr,
  input  logic [REG_W-1:0] wr_data,
  input  logic             rd_en,
  input  logic [1:0]       rd_addr,
  output logic [REG_W-1:0] rd_data,

  input  logic             issue_half,
  input  logic [ROW_W-1:0] issue_row,
  output logic [K_HALF-1:0][ELEM_W-1:0]             a_row,
  output logic [N_COLS-1:0][K_HALF-1:0][ELEM_W-1:0] b_col,
  output logic [N_COLS-1:0][FP32_W-1:0]             c_row,

  input  logic             wb_valid,
  input  logic [ROW_W-1:0] wb_row,
  input  var logic [N_COLS-1:0][FP32_W-1:0]         d_row
);

  localparam logic [3:0] ADDR_A0 = 4'd0;
  localparam logic [3:0] ADDR_B0 = 4'd4;
  localparam logic [3:0] ADDR_C0 = 4'd6;

  logic [REG_W-1:0] a_reg [4];
  logic [REG_W-1:0] b_reg [2];
  logic [REG_W-1:0] c_reg [4];

  // First bit, inside its register, of the lane holding C[m][n]; row is m mod 8.
  function automatic int lane_bit(input logic [2:0] row, input int n);
    return FP32_W * (4 * int'(row) + n / 2);
  endfunction

  // A and B are written by the host only (FUNC-004).
  always_ff @(posedge clk) begin
    for (int i = 0; i < 4; i++) begin
      if (wr_en && (wr_addr == ADDR_A0 + 4'(i))) a_reg[i] <= wr_data;
    end
    for (int i = 0; i < 2; i++) begin
      if (wr_en && (wr_addr == ADDR_B0 + 4'(i))) b_reg[i] <= wr_data;
    end
  end

  // C/D storage: host load, or one result row per cycle (FUNC-003).
  always_ff @(posedge clk) begin
    for (int i = 0; i < 4; i++) begin
      if (wr_en && (wr_addr == ADDR_C0 + 4'(i))) c_reg[i] <= wr_data;
    end
    if (wb_valid) begin
      for (int n = 0; n < N_COLS; n++) begin
        c_reg[{wb_row[3], n[0]}][lane_bit(wb_row[2:0], n) +: FP32_W] <= d_row[n];
      end
    end
  end

  // Operand slices of the issued row.
  always_comb begin
    a_row = a_reg[{issue_half, issue_row[3]}][SLICE_W * int'(issue_row[2:0]) +: SLICE_W];
    for (int n = 0; n < N_COLS; n++) begin
      b_col[n] = b_reg[issue_half][SLICE_W * n +: SLICE_W];
      c_row[n] = c_reg[{issue_row[3], n[0]}][lane_bit(issue_row[2:0], n) +: FP32_W];
    end
  end

  // Registered host read.
  always_ff @(posedge clk) begin
    if (rd_en) rd_data <= c_reg[rd_addr];
  end

endmodule
