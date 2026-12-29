// -----------------------------------------------------------------------------
// Purpose:
//   Shared dimensions, numeric widths and types of the MMA unit (mma_top).
//
// Ports/Parameters:
//   None. The unit has a fixed shape (m16n8k16), so these are constants.
//
// Operation:
//   Tile shape and register sizes follow spec sections 2 and 3.2. The numeric
//   widths follow spec section 5: every term of a fused dot-add is brought to
//   the common form  sign, magnitude, exponent  with
//       |term| * 2^(24 - e) = magnitude
//   so that alignment is a single right shift by (E - e).
// -----------------------------------------------------------------------------
package mma_pkg;

  // Tile shape.
  localparam int N_COLS  = 8;   // columns of B, C, D; one DPU each
  localparam int K_HALF  = 8;   // K elements per pass; multipliers per DPU
  localparam int N_ROWS  = 16;  // rows of A, C, D
  localparam int ROW_W   = $clog2(N_ROWS);

  // Register file.
  localparam int REG_W   = 1024;  // one warp register: 32 lanes of 32 bits
  localparam int ELEM_W  = 16;    // A and B element
  localparam int FP32_W  = 32;    // C and D element
  localparam int SLICE_W = K_HALF * ELEM_W;  // one row of A or column of B

  // Pipeline: multiply and E, align, add, then round and write.
  localparam int PIPE_REGS = 3;

  // Numeric widths.
  localparam int SIG_W  = 11;              // A/B significand, hidden bit included
  localparam int PROD_W = 2 * SIG_W;       // exact product
  localparam int MAG_W  = PROD_W + 4;      // term magnitude, below 2^26 (NUM-007)
  localparam int TERM_W = MAG_W + 1;       // aligned term, two's complement
  localparam int SUM_W  = 31;              // c plus 8 terms (spec 5.3 notes)
  localparam int EXP_W  = 10;              // signed exponent, -512..511
  localparam int N_TERMS = K_HALF + 1;     // products and c

  // FP32 special results (spec 5.2).
  localparam logic [FP32_W-1:0] FP32_QNAN    = 32'h7FC0_0000;
  localparam logic [FP32_W-2:0] FP32_INF_MAG = 31'h7F80_0000;

  // Exponent biases (spec 5.1).
  localparam int FP16_BIAS = 15;
  localparam int BF16_BIAS = 127;
  localparam int FP32_BIAS = 127;

  // Exponent carried by a zero term: the smallest exponent any non-zero term
  // can have (product of two BF16 subnormals), so zeros never raise E (NUM-006).
  localparam logic signed [EXP_W-1:0] EXP_FLOOR = EXP_W'(2 * (1 - BF16_BIAS));

  // Decoded A or B element: value = (-1)^sign * sig * 2^(exp - 10).
  typedef struct packed {
    logic                    sign;
    logic [SIG_W-1:0]        sig;
    logic signed [EXP_W-1:0] exp;
    logic                    zero;
    logic                    inf;
    logic                    nan;
  } operand_t;

  // Term of a dot-add: |value| * 2^(24 - exp) = mag (spec 5.3).
  typedef struct packed {
    logic                    sign;
    logic [MAG_W-1:0]        mag;
    logic signed [EXP_W-1:0] exp;
  } term_t;

  // Special values seen by one dot-add.
  typedef struct packed {
    logic nan;      // NaN operand or Inf x 0
    logic pos_inf;  // some product or c is +Inf
    logic neg_inf;  // some product or c is -Inf
    logic neg_zero; // every term is a negative zero (NUM-013)
  } special_t;

  // Controller states.
  typedef enum logic [1:0] {
    ST_IDLE  = 2'd0,  // waiting for a start
    ST_ISSUE = 2'd1,  // one row and one half of K per cycle
    ST_DRAIN = 2'd2   // last rows leave the pipeline
  } state_t;

endpackage
