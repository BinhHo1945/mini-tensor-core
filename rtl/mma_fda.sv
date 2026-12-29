// -----------------------------------------------------------------------------
// Purpose:
//   Dot-product unit (DPU): fused dot-add c + sum of 8 products, rounded once
//   (FUNC-005). One instance serves one column of the tile.
//
// Ports/Parameters:
//   clk  (in,  1)        : clock.
//   bf16 (in,  1)        : format of a and b.
//   a    (in,  8 x 16)   : row slice of A, element i in bits [16i+15:16i].
//   b    (in,  8 x 16)   : column slice of B, same packing.
//   c    (in,  32)       : FP32 addend.
//   d    (out, 32)       : FP32 result, three cycles after the operands.
//
// Operation:
//   Stage 1 multiplies and finds the common exponent E, stage 2 aligns every
//   term to E, stage 3 adds, and the result is rounded combinationally. The
//   registers carry no reset (CON-005); validity is tracked by the controller.
// -----------------------------------------------------------------------------
module mma_fda
  import mma_pkg::*;
(
  input  logic                           clk,
  input  logic                           bf16,
  input  var logic [K_HALF-1:0][ELEM_W-1:0] a,
  input  var logic [K_HALF-1:0][ELEM_W-1:0] b,
  input  logic [FP32_W-1:0]              c,
  output logic [FP32_W-1:0]              d
);

  localparam int SH_W = $clog2(MAG_W + 1);

  operand_t                op_a [K_HALF];
  operand_t                op_b [K_HALF];
  term_t                   term [N_TERMS];
  logic signed [EXP_W-1:0] e_max;

  special_t                special;
  special_t                s1_special, s2_special, s3_special;
  logic                    c_exp_ones, c_frac_zero;
  logic [FP32_W-1:0]       rounded;

  term_t                   s1_term [N_TERMS];
  logic signed [EXP_W-1:0] s1_e;

  logic signed [TERM_W-1:0] aligned [N_TERMS];
  logic signed [TERM_W-1:0] s2_term [N_TERMS];
  logic signed [EXP_W-1:0]  s2_e;
  logic                     lost;
  logic                     s2_sticky, s3_sticky;

  logic signed [SUM_W-1:0] total;
  logic signed [SUM_W-1:0] s3_sum;
  logic signed [EXP_W-1:0] s3_e;

  // Operand decoders.
  for (genvar i = 0; i < K_HALF; i++) begin : g_dec
    mma_decode u_dec_a (.x(a[i]), .bf16(bf16), .op(op_a[i]));
    mma_decode u_dec_b (.x(b[i]), .bf16(bf16), .op(op_b[i]));
  end

  // Exact products, not renormalized, and c as the last term (spec 5.3).
  always_comb begin
    for (int i = 0; i < K_HALF; i++) begin
      term[i].sign = op_a[i].sign ^ op_b[i].sign;
      term[i].mag  = {PROD_W'(op_a[i].sig) * PROD_W'(op_b[i].sig), 4'b0};
      term[i].exp  = op_a[i].exp + op_b[i].exp;
    end
    term[K_HALF].sign = c[31];
    term[K_HALF].mag  = MAG_W'({c[30:23] != 8'd0, c[22:0], 1'b0});
    term[K_HALF].exp  = EXP_W'((c[30:23] == 8'd0) ? 8'd1 : c[30:23]) - EXP_W'(FP32_BIAS);
    for (int i = 0; i < N_TERMS; i++) begin
      if (term[i].mag == '0) term[i].exp = EXP_FLOOR;
    end
  end

  // Special values are detected before any arithmetic (spec 5.2).
  always_comb begin
    c_exp_ones      = (c[30:23] == '1);
    c_frac_zero     = (c[22:0] == '0);
    special.nan     = c_exp_ones && !c_frac_zero;
    special.pos_inf = c_exp_ones && c_frac_zero && !c[31];
    special.neg_inf = c_exp_ones && c_frac_zero && c[31];
    for (int i = 0; i < K_HALF; i++) begin
      logic prod_inf;
      prod_inf = op_a[i].inf || op_b[i].inf;
      special.nan |= op_a[i].nan || op_b[i].nan ||
                     (op_a[i].inf && op_b[i].zero) || (op_a[i].zero && op_b[i].inf);
      special.pos_inf |= prod_inf && !term[i].sign;
      special.neg_inf |= prod_inf && term[i].sign;
    end
    special.neg_zero = 1'b1;
    for (int i = 0; i < N_TERMS; i++) begin
      special.neg_zero &= term[i].sign && (term[i].mag == '0);
    end
  end

  // E is the largest exponent among the non-zero terms (NUM-006).
  always_comb begin
    e_max = term[0].exp;
    for (int i = 1; i < N_TERMS; i++) begin
      if (term[i].exp > e_max) e_max = term[i].exp;
    end
  end

  // Stage 1 registers.
  always_ff @(posedge clk) begin
    s1_term    <= term;
    s1_e       <= e_max;
    s1_special <= special;
  end

  // Align to E; the magnitude is truncated before the sign is applied (NUM-007).
  // Any lost non-zero part sets sticky, whatever the sign (NUM-008).
  always_comb begin
    lost = 1'b0;
    for (int i = 0; i < N_TERMS; i++) begin
      logic [EXP_W-1:0] diff;
      logic [SH_W-1:0]  sh;
      logic [MAG_W-1:0] kept;
      diff = EXP_W'(s1_e - s1_term[i].exp);
      sh   = (diff > EXP_W'(MAG_W)) ? SH_W'(MAG_W) : SH_W'(diff);
      kept = s1_term[i].mag >> sh;
      lost |= |(s1_term[i].mag & ~({MAG_W{1'b1}} << sh));
      aligned[i] = s1_term[i].sign ? -$signed({1'b0, kept}) : $signed({1'b0, kept});
    end
  end

  // Stage 2 registers.
  always_ff @(posedge clk) begin
    s2_term   <= aligned;
    s2_e      <= s1_e;
    s2_sticky <= lost;
    s2_special <= s1_special;
  end

  // Exact sum (NUM-009).
  always_comb begin
    total = '0;
    for (int i = 0; i < N_TERMS; i++) total += SUM_W'(s2_term[i]);
  end

  // Stage 3 registers.
  always_ff @(posedge clk) begin
    s3_sum    <= total;
    s3_e      <= s2_e;
    s3_sticky <= s2_sticky;
    s3_special <= s2_special;
  end

  // Normalize, round and pack the finite result.
  mma_round u_round (.sum(s3_sum), .e(s3_e), .sticky(s3_sticky), .fp(rounded));

  // Special values take priority in the order of spec 5.2.
  always_comb begin
    if (s3_special.nan || (s3_special.pos_inf && s3_special.neg_inf)) d = FP32_QNAN;
    else if (s3_special.pos_inf) d = {1'b0, FP32_INF_MAG};
    else if (s3_special.neg_inf) d = {1'b1, FP32_INF_MAG};
    else if (s3_special.neg_zero) d = {1'b1, {(FP32_W-1){1'b0}}};
    else d = rounded;
  end

endmodule
