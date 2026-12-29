// Black-box port declaration of the IHP SRAM macro RM_IHPSG13_1P_256x16_c2_bm_bist, for
// synthesis and lint in the hardening flow (LibreLane MACROS "vh"). Written from the port list in
// the PDK datasheet (ihp-sg13cmos5l/libs.ref/sg13cmos5l_sram/doc); no behaviour. Simulation uses
// the PDK's own behavioural model instead (test/sram_model, see docs/provenance.md).
// SPDX-License-Identifier: Apache-2.0
/* verilator lint_off UNUSEDSIGNAL */
/* verilator lint_off UNDRIVEN */
(* blackbox *)
module RM_IHPSG13_1P_256x16_c2_bm_bist (
    input  wire        A_CLK,
    input  wire        A_MEN,
    input  wire        A_WEN,
    input  wire        A_REN,
    input  wire [7:0]  A_ADDR,
    input  wire [15:0] A_DIN,
    input  wire        A_DLY,
    output wire [15:0] A_DOUT,
    input  wire [15:0] A_BM,
    input  wire        A_BIST_CLK,
    input  wire        A_BIST_EN,
    input  wire        A_BIST_MEN,
    input  wire        A_BIST_WEN,
    input  wire        A_BIST_REN,
    input  wire [7:0]  A_BIST_ADDR,
    input  wire [15:0] A_BIST_DIN,
    input  wire [15:0] A_BIST_BM
);
endmodule
/* verilator lint_on UNDRIVEN */
/* verilator lint_on UNUSEDSIGNAL */
