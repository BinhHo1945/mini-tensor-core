// -----------------------------------------------------------------------------
// Purpose:
//   Sequencer of one MMA operation: start handshake, issue of rows to the DPUs,
//   write-back strobes and the busy/done timing.
//
// Ports/Parameters:
//   clk         (in,  1) : clock.
//   rst_n       (in,  1) : asynchronous active-low reset.
//   start       (in,  1) : start request, accepted while idle.
//   cfg_bf16    (in,  1) : operand format, captured at an accepted start.
//   busy        (out, 1) : operation in progress.
//   done        (out, 1) : completion pulse.
//   bf16        (out, 1) : captured format of the running operation.
//   issue_half  (out, 1) : 0: k = 0..7, 1: k = 8..15.
//   issue_row   (out, 4) : row m being issued.
//   wb_valid    (out, 1) : a row leaves the pipeline and is written to C/D.
//   wb_row      (out, 4) : row m being written.
//
// Operation:
//   Cycle 0 is the accepted start. Cycles 1..32 issue rows 0..15 of the first
//   half of K, then of the second half. Cycles 33..35 drain the pipeline and
//   cycle 36 pulses done, already idle, so a new start is accepted there.
//   Row m of the first half is written at the end of cycle m + 4 and read again
//   in cycle m + 17, so the second half always sees the intermediate X.
//   A pipeline slot is written PIPE_REGS cycles after it was issued.
// -----------------------------------------------------------------------------
module mma_ctrl
  import mma_pkg::*;
(
  input  logic             clk,
  input  logic             rst_n,
  input  logic             start,
  input  logic             cfg_bf16,
  output logic             busy,
  output logic             done,
  output logic             bf16,
  output logic             issue_half,
  output logic [ROW_W-1:0] issue_row,
  output logic             wb_valid,
  output logic [ROW_W-1:0] wb_row
);

  localparam int ISSUE_CYCLES = 2 * N_ROWS;
  localparam int BUSY_CYCLES  = ISSUE_CYCLES + PIPE_REGS;
  localparam int CNT_W        = $clog2(BUSY_CYCLES);

  localparam logic [CNT_W-1:0] LAST_ISSUE = CNT_W'(ISSUE_CYCLES - 1);
  localparam logic [CNT_W-1:0] LAST_BUSY  = CNT_W'(BUSY_CYCLES - 1);

  state_t               state, state_next;
  logic [CNT_W-1:0]     cnt;        // busy cycle number minus one
  logic                 accept;     // start taken at this edge
  logic                 last_cycle; // final busy cycle
  logic [PIPE_REGS-1:0] vld_pipe;
  logic [ROW_W-1:0]     row_pipe [PIPE_REGS];

  // Next state. Starts are looked at only when idle (TIM-004).
  always_comb begin
    accept     = (state == ST_IDLE) && start;
    last_cycle = (state == ST_DRAIN) && (cnt == LAST_BUSY);
    state_next = state;
    case (state)
      ST_IDLE:  if (start) state_next = ST_ISSUE;
      ST_ISSUE: if (cnt == LAST_ISSUE) state_next = ST_DRAIN;
      ST_DRAIN: if (cnt == LAST_BUSY) state_next = ST_IDLE;
      default:  state_next = ST_IDLE;
    endcase
  end

  // State, cycle counter and the done pulse.
  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      state <= ST_IDLE;
      cnt   <= '0;
      done  <= 1'b0;
    end else begin
      state <= state_next;
      cnt   <= (state == ST_IDLE) ? '0 : cnt + 1'b1;
      done  <= last_cycle;
    end
  end

  // Operand format, sampled only at an accepted start (TIM-003).
  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n)      bf16 <= 1'b0;
    else if (accept) bf16 <= cfg_bf16;
  end

  // Valid bits are reset so that an aborted operation writes nothing (RST-002).
  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) vld_pipe <= '0;
    else        vld_pipe <= {vld_pipe[PIPE_REGS-2:0], state == ST_ISSUE};
  end

  // Row tag travelling with the data; qualified by vld_pipe, so no reset.
  always_ff @(posedge clk) begin
    row_pipe[0] <= issue_row;
    for (int i = 1; i < PIPE_REGS; i++) row_pipe[i] <= row_pipe[i-1];
  end

  // Outputs decoded from the state and the counter.
  always_comb begin
    busy       = (state != ST_IDLE);
    issue_row  = cnt[ROW_W-1:0];
    issue_half = cnt[ROW_W];
    wb_valid   = vld_pipe[PIPE_REGS-1];
    wb_row     = row_pipe[PIPE_REGS-1];
  end

endmodule
