; Renesas AUD (Advanced User Debugger), branch-trace mode, chip = debugger (receiver).
; Hold-out #7 (docs/holdouts.md), written after the isa-v1 freeze, firmware only.
; Spec: Renesas SH7058 hardware manual REJ09B0046-0300H, section 20 (AUD: pins, branch trace
; output 0011 idle / 10cc header / address nibbles LSB first with AUDSYNC low, interruption by a
; new branch) and section 27.3.12, table 27.17 (AC timing: data launched <= 40 ns after the
; AUDCK falling edge; AUDRST >= 10 tcyc; AUDMD set up >= 10 tcyc before AUDRST rises).
;
; Pins: AUDCK ui3, AUDSYNC ui4, AUDATA0-3 ui5 ui6 ui7 uio0 (inputs); AUDRST uo2, AUDMD uo3.
; The trick: two edge detectors feed one class CKQ: "AUDCK rose while AUDSYNC was low" (an
; address nibble) and "AUDCK rose while AUDATA3 was high" (a 10cc header). Idle cycles (0011,
; AUDSYNC high) raise neither, so the lanes do not run then: no branch and no instruction fetch
; while tracing, both recording lanes are single REP loops.
;   lane 0: AUDATA0..3 at every CKQ, two records per byte, low nibble first, dmem[0..47];
;   lane 1: AUDSYNC at every CKQ, record bit 0 (1 = header, 0 = address nibble), dmem[48..95].
;   lane 2: one note TO per idle gap, IDLE = GAP AUDCK periods after the last recorded cycle. A
;           follow row makes lanes 0 and 1 take one idle record (AUDATA 0011, AUDSYNC high) on it,
;           so a half byte left in a shift register is spilled; both streams stay record aligned
;           and the host skips idle records. IDLE is a whole number of AUDCK periods so TO falls
;           on an AUDCK rise: if a header comes at that very rise it is simply recorded.
; The host side (aud_host.py) splits the records at the headers and merges the nibbles with the
; previous fully output address into destination addresses (an address cut short by a new
; branch, figure 20.3, is reported as interrupted and does not become the compare base).
; Limits: AUDCK up to PER = 8 chip cycles, 3.75 MHz at 30 MHz (four serial samples per cycle, read around the AUDCK rise; the
; SH7058 may run AUDCK at Pphi up to 20 MHz, a reduced clock is assumed); PER must match the
; AUDCK period; a clock stretch inside an address must be shorter than IDLE; 96 records per
; capture, each idle gap costs one (no host streaming of data memory, C5).
.param TCYC = 1us                       ; target tcyc (Pphi period) used for the reset timing: >= the real one
.param PER = 8                          ; AUDCK period in chip cycles (30 MHz / 8 = 3.75 MHz; 5 MHz at 40 MHz)
.param GAP = 16                         ; idle AUDCK periods before the records so far are flushed
.pin ck = ui3
.pin sync = ui4
.pin d0 = ui5
.pin d1 = ui6
.pin d2 = ui7
.pin d3 = uio0
.pin rst = uo2
.pin md = uo3
.idle rst=1 md=1 d3=z

.detect CKQ pin=ck edge=rise qual=sync:0    ; 20.2.1: AUDSYNC low, an address nibble this cycle
.detect CKQ pin=ck edge=rise qual=d3:1      ; 20.2.1: AUDATA3 high with AUDSYNC high, a 10cc header
.class RSTL out lane=0
.class MDL  out lane=0
.class RSTH out lane=0
.class S0   smp lane=0                      ; AUDATA0 at the AUDCK rising edge
.class SO   smp lane=0                      ; AUDATA1..3 in the next three cycles; idle records
.class SS   smp lane=1                      ; AUDSYNC at the AUDCK rising edge
.class SSO  smp lane=1                      ; AUDSYNC filler samples, idle records
.class TO   note lane=2                     ; idle gap seen

.row MDS:  RSTH band ref=MDL  lo=10*$TCYC                               ; T27.17 tAUDMDS >= 10 tcyc: AUDMD set up before AUDRST rises
.row RSTW: RSTH band ref=RSTL lo=10*$TCYC                               ; T27.17 tAUDRSTW >= 10 tcyc
.row SMP:  S0   band ref=CKQ lo=0 cond=CKQ since=prev mode=need exact   ; T27.17: data launched <= 40 ns after the AUDCK fall, stable through the high phase
.row SSMP: SS   band ref=CKQ lo=0 cond=CKQ since=prev mode=need exact   ; same edge, AUDSYNC
.row TOA:  TO   band ref=CKQ lo=$GAP*$PER cond=CKQ since=prev mode=need ; no header or nibble for GAP AUDCK cycles (20.2.1), once per gap
.row TOF0: S0   follow ref=TO lo=0 cond=TO since=prev                   ; idle record (flush)
.row TOF1: SS   follow ref=TO lo=0 cond=TO since=prev                   ; idle record (flush)
.lane 0 start=main
.lane 1 start=l1
.lane 2 start=l2

main:   set coder, lsb
        ev RSTL drv0 rst            ; 20.3.2: assert AUDRST,
        ev MDL drv0 md              ; select branch trace mode (AUDMD low) while in reset,
        ev RSTH drv1 rst            ; then negate AUDRST
        set yp, 0
        setn rxn, 384               ; 96 records of 4 bits, dmem[0..47]
        ev SO smp d0                ; with the loop's first pass: one idle record (0011)
        rep 4, forever              ; rotated body: the first pass (all fetches) runs now, in
        ev SO smp d1                ; idle; later passes run from the loop buffer, so AUDATA1-3
        ev SO smp d2                ; are read 1, 2, 3 cycles after AUDATA0, never late
        ev SO smp d3
        ev S0 smp d0                ; waits for a header or nibble cycle (or TO: idle record)
        halt                        ; never reached: the REP runs forever

l1:     set coder, lsb
        set yp, 48
        setn rxn, 384               ; 96 records of 4 bits (AUDSYNC, then filler), dmem[48..95]
        ev SSO smp sync
        rep 4, forever
        ev SSO smp sync
        ev SSO smp sync
        ev SSO smp sync
        ev SS smp sync              ; record bit 0: AUDSYNC at the AUDCK rise (bits 1-3 filler)
        halt

l2:     rep 1, forever
        ev TO note
        halt
