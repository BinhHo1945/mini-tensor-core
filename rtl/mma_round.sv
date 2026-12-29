// -----------------------------------------------------------------------------
// Purpose:
//   Converts the exact sum of one dot-add to FP32.
//
// Ports/Parameters:
//   sum  (in,  SUM_W, s) : sum of the aligned terms.
//   e    (in,  EXP_W, s) : common exponent; sum[0] weighs 2^(e - 24).
//   sticky (in,  1)      : some term lost a non-zero part in alignment.
//   fp   (out, 32)       : FP32 value.
//
// Operation:
//   Combinational sign-magnitude conversion, normalization, rounding to
//   nearest even and packing. Sticky is appended below the magnitude of the
//   sum, whatever the signs of the lost parts, so it acts as the positive eps
//   of NUM-010. A result below 2^-126 is shifted right onto the subnormal
//   grid before rounding, so it is rounded only once (NUM-012). A zero sum
//   gives +0; the all-negative-zero case is handled by the caller.
// -----------------------------------------------------------------------------
module mma_round
  import mma_pkg::*;
(
  input  logic signed [SUM_W-1:0] sum,
  input  logic signed [EXP_W-1:0] e,
  input  logic                    sticky,
  output logic [FP32_W-1:0]       fp
);

  localparam int ABS_W = SUM_W - 1;
  localparam int LZ_W  = $clog2(ABS_W + 1);
  localparam int EXT_W = ABS_W + 1;   // magnitude plus the sticky bit
  localparam int SIG24 = 24;          // FP32 significand, hidden bit included
  localparam int MAX_SH = SIG24 + 1;  // at this shift everything is sticky
  localparam int SH_W   = $clog2(MAX_SH + 1);
  localparam int DEN_W  = EXT_W + MAX_SH;

  localparam logic signed [EXP_W-1:0] EXP_MIN_NORM = EXP_W'(1 - FP32_BIAS);
  localparam logic signed [EXP_W-1:0] EXP_MAX      = EXP_W'(FP32_BIAS);

  logic                    sign;
  logic [ABS_W-1:0]        mag, norm;
  logic [LZ_W-1:0]         lz;
  logic signed [EXP_W-1:0] exp;
  logic signed [EXP_W-1:0] deficit;
  logic [SH_W-1:0]         sh;
  logic [7:0]              base_exp;
  logic [DEN_W-1:0]        shifted;
  logic [SIG24-1:0]        kept;
  logic                    guard, rest, round_up;
  logic [FP32_W-2:0]       packed_val;

  // Magnitude and leading-zero count; the highest set bit is assigned last.
  always_comb begin
    sign = sum[SUM_W-1];
    mag  = sign ? ABS_W'(-sum) : sum[ABS_W-1:0];
    lz   = LZ_W'(ABS_W);
    for (int i = 0; i < ABS_W; i++) begin
      if (mag[i]) lz = LZ_W'(ABS_W - 1 - i);
    end
  end

  // Normalize; exp is the weight of the leading one.
  always_comb begin
    norm = mag << lz;
    exp  = e + EXP_W'(ABS_W - 1 - SIG24) - EXP_W'(lz);
  end

  // Denormalization shift and exponent field. kept includes the hidden bit, so
  // the base of a normal number is its biased exponent minus one; it is zero
  // for a subnormal.
  always_comb begin
    deficit = EXP_MIN_NORM - exp;
    if (exp < EXP_MIN_NORM) begin
      sh       = (deficit > $signed(EXP_W'(MAX_SH))) ? SH_W'(MAX_SH) : SH_W'(deficit);
      base_exp = '0;
    end else begin
      sh       = '0;
      base_exp = 8'(exp - EXP_MIN_NORM);
    end
  end

  // Split into kept bits, guard and sticky, then round to nearest even.
  always_comb begin
    shifted  = {norm, sticky, {MAX_SH{1'b0}}} >> sh;
    kept     = shifted[DEN_W-1 -: SIG24];
    guard    = shifted[DEN_W-SIG24-1];
    rest     = |shifted[DEN_W-SIG24-2:0];
    round_up = guard && (rest || kept[0]);
  end

  // Pack. A rounding carry moves into the exponent field by itself, including
  // subnormal to normal and largest finite to infinity.
  always_comb begin
    packed_val = {base_exp, 23'b0} + 31'(kept) + 31'(round_up);
    if (exp > EXP_MAX) packed_val = FP32_INF_MAG;  // NUM-011
    fp = (mag == '0) ? '0 : {sign, packed_val};
  end

endmodule
