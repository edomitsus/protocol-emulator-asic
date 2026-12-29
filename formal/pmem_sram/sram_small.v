// Formal-only stand-in for RM_IHPSG13_1P_256x16_c2_bm_bist: the PDK's own behavioural core
// (SRAM_1P_behavioral_bm_bist, unmodified) with 8 words instead of 256, to keep the solver fast.
// Sound for this harness because zs_pmem_sram with PAW = 2 drives A_ADDR[7:2] = 0 (asserted).
// SPDX-License-Identifier: Apache-2.0
module RM_IHPSG13_1P_256x16_c2_bm_bist (
    input A_CLK, input A_MEN, input A_WEN, input A_REN, input [7:0] A_ADDR, input [15:0] A_DIN,
    input A_DLY, output [15:0] A_DOUT, input [15:0] A_BM,
    input A_BIST_CLK, input A_BIST_EN, input A_BIST_MEN, input A_BIST_WEN, input A_BIST_REN,
    input [7:0] A_BIST_ADDR, input [15:0] A_BIST_DIN, input [15:0] A_BIST_BM);
  always @* assert (A_ADDR[7:3] == 0);
  SRAM_1P_behavioral_bm_bist #(.P_DATA_WIDTH(16), .P_ADDR_WIDTH(3)) i_core (
      .A_CLK(A_CLK), .A_MEN(A_MEN), .A_WEN(A_WEN), .A_REN(A_REN), .A_ADDR(A_ADDR[2:0]),
      .A_DLY(A_DLY), .A_DIN(A_DIN), .A_DOUT(A_DOUT), .A_BM(A_BM),
      .A_BIST_CLK(A_BIST_CLK), .A_BIST_EN(A_BIST_EN), .A_BIST_MEN(A_BIST_MEN),
      .A_BIST_WEN(A_BIST_WEN), .A_BIST_REN(A_BIST_REN), .A_BIST_ADDR(A_BIST_ADDR[2:0]),
      .A_BIST_DIN(A_BIST_DIN), .A_BIST_BM(A_BIST_BM));
endmodule
