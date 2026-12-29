// -----------------------------------------------------------------------------
// Purpose:
//   Unpacks one 16-bit A or B element.
//
// Ports/Parameters:
//   x    (in,  16)        : encoded element.
//   bf16 (in,  1)         : 0: FP16, 1: BF16.
//   op   (out, operand_t) : sign, significand, unbiased exponent and class.
//
// Operation:
//   Combinational (NUM-001, NUM-002). The significand and exponent of Inf
//   and NaN are meaningless; the class flags override the arithmetic.
// -----------------------------------------------------------------------------
module mma_decode
  import mma_pkg::*;
(
  input  logic [ELEM_W-1:0] x,
  input  logic              bf16,
  output operand_t          op
);

  logic [4:0] exp5;  // FP16 exponent field
  logic [7:0] exp8;  // BF16 exponent field
  logic       exp_ones, exp_zero, frac_zero;

  // Both formats end up with an 11-bit significand; BF16 fractions are padded
  // on the right. A subnormal shares the exponent of field value 1.
  always_comb begin
    exp5    = x[14:10];
    exp8    = x[14:7];
    op.sign = x[15];
    exp_ones  = bf16 ? (exp8 == '1) : (exp5 == '1);
    exp_zero  = bf16 ? (exp8 == '0) : (exp5 == '0);
    frac_zero = bf16 ? (x[6:0] == '0) : (x[9:0] == '0);
    op.zero   = exp_zero && frac_zero;
    op.inf    = exp_ones && frac_zero;
    op.nan    = exp_ones && !frac_zero;
    if (bf16) begin
      op.sig = {exp8 != 8'd0, x[6:0], 3'b000};
      op.exp = EXP_W'((exp8 == 8'd0) ? 8'd1 : exp8) - EXP_W'(BF16_BIAS);
    end else begin
      op.sig = {exp5 != 5'd0, x[9:0]};
      op.exp = EXP_W'((exp5 == 5'd0) ? 5'd1 : exp5) - EXP_W'(FP16_BIAS);
    end
  end

endmodule
