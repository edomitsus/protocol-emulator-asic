; TI TLC5620 quadruple 8-bit DAC, serial interface (chip = the DAC). Hold-out #23
; (docs/holdouts.md), written after the isa-v1 freeze, firmware only.
; Spec: TI SLAS081E: terminal functions (DATA shifted on CLK falling with LOAD high, LOAD falling
; latches, LDAC), figure 1 / table 2 (word A1 A0 RNG D7..D0, MSB first), figures 3/4 (16-clock
; transfers: don't-care bits first, the word is the last 11 bits), recommended operating
; conditions, settling 10 us (note 9).
;
; Pins: CLK ui3, DATA ui4, LOAD ui5 (inputs); uio3-uio7 are read-back pads (outputs read back
; by the lane that drives them): LZ (constant 0), LR0/LD0 (lane 0), LR1/LD1 (lane 1).
; The DAC outputs are data memory: [code, RNG] of DAC A..D at dmem 0-1, 2-3, 4-5, 6-7 (the
; registers a PWM or parallel output would follow; the host reads them).
;
; "The last 11 bits before LOAD falls" needs either a long shift register or knowing the length
; in advance; rxsr has 8 bits. So two hypotheses run side by side, one per lane:
;   lane 0: the transfer has 11 clocks (figure 1);
;   lane 1: the transfer has 16 clocks (figures 3/4: 5 don't-care bits first).
; Each lane shifts in A1 A0 and a 0 read from LZ, so rxsr = 2 * DAC and ptry points yp at that
; DAC's register pair; it writes only when LOAD falls at the end of its hypothesis. A 12th clock
; (WATCH) aborts lane 0; a LOAD fall after 11 clocks (WATCH) restarts lane 1.
; The code is the 8 bits after RNG and a spill writes it, but a spill on the 8th sample would come
; at the last CLK fall, BEFORE LOAD falls. So the last data bit is parked on a read-back pad (LD,
; driven to its value) and shifted in from the pad after LOAD falls: the write happens then. RNG
; waits on its own pad (LR) the same way and goes in with strx right after the code.
; Not supported: LDAC (the deferred update needs a copy of four input latches to the four
; outputs, i.e. a data-memory read; tie LDAC low), transfers other than 11 or 16 clocks.
.pin clk = ui3
.pin data = ui4
.pin load = ui5
.pin lz = uio3
.pin lr0 = uio4
.pin ld0 = uio5
.pin lr1 = uio6
.pin ld1 = uio7
.idle lz=0 lr0=0 ld0=0 lr1=0 ld1=0

.detect CKQ pin=clk edge=fall qual=load:1    ; a data clock (CLK falling with LOAD high)
.detect LOADF pin=load edge=fall
.class S0  smp lane=0               ; DATA at a data clock
.class P0  out lane=0               ; park a bit on a pad
.class LF0 smp lane=0               ; LOAD fell: D0 from its pad
.class F0  smp lane=0               ; a pad read (no wait)
.class S1  smp lane=1
.class P1  out lane=1
.class LF1 smp lane=1
.class F1  smp lane=1

.row S0B:  S0  band ref=CKQ lo=0 cond=CKQ since=prev mode=need      ; terminal functions: DATA shifted in on CLK falling with LOAD high (tsu, tv 50 ns)
.row S1B:  S1  band ref=CKQ lo=0 cond=CKQ since=prev mode=need      ; (same)
.row L0B:  LF0 band ref=LOADF lo=0.3us cond=LOADF since=prev mode=need  ; LOAD falling latches and updates (LDAC low); output within 10 us (note 9)
.row L1B:  LF1 band ref=LOADF lo=0.3us cond=LOADF since=prev mode=need  ; (same)
.lane 0 start=c11
.lane 1 start=c16

; ---------------------------------------------------------------- lane 0: 11 clocks
c11:    unwatch
        set coder, msb
        rxclr
        setn rxn, 2
        rep 1, rxdone
        ev S0 smp data              ; A1 A0
        setn rxn, 1
        ev F0 smp lz                ; a 0: rxsr = 2 * DAC
        ptry 0                      ; yp -> [code, RNG] of that DAC
        ev S0 smp data              ; RNG (rxn = 0: only the bit)
        br bit, r0
        ev P0 drv0 lr0
        jmp d0
r0:     ev P0 drv1 lr0
d0:     rxclr
        setn rxn, 7
        rep 1, rxdone
        ev S0 smp data              ; D7..D1
        ev S0 smp data              ; D0: only the bit
        watch CKQ, ab0              ; a 12th clock: not an 11-clock transfer
        br bit, o0
        ev P0 drv0 ld0
        jmp e0
o0:     ev P0 drv1 ld0
e0:     setn rxn, 1
        ev LF0 smp ld0              ; LOAD fell: D0 in, spill = code
        rxclr
        setn rxn, 1
        ev F0 smp lr0
        strx                        ; RNG
        jmp c11
ab0:    setn rxn, 0
        ev LF0 smp ld0              ; (wait for LOAD to fall; no write)
        jmp c11

; ---------------------------------------------------------------- lane 1: 16 clocks
c16:    watch LOADF, c16            ; LOAD fell after 11 clocks: restart
        set coder, msb
        rxclr
        set x, 5
        rep 1, x
        ev S1 smp data              ; 5 don't-care bits
        setn rxn, 2
        rep 1, rxdone
        ev S1 smp data              ; A1 A0
        setn rxn, 1
        ev F1 smp lz
        ptry 0
        ev S1 smp data              ; RNG
        br bit, r1
        ev P1 drv0 lr1
        jmp d1
r1:     ev P1 drv1 lr1
d1:     rxclr
        setn rxn, 7
        set x, 4
        rep 1, x
        ev S1 smp data              ; D7..D4 (clocks 9-12)
        unwatch                     ; past clock 12: LOAD may not fall before clock 16
        rep 1, rxdone
        ev S1 smp data              ; D3..D1
        ev S1 smp data              ; D0: only the bit
        br bit, o1
        ev P1 drv0 ld1
        jmp e1
o1:     ev P1 drv1 ld1
e1:     setn rxn, 1
        ev LF1 smp ld1
        rxclr
        setn rxn, 1
        ev F1 smp lr1
        strx
        jmp c16
