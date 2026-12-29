; WS281x (WS2812B) LED pixel: take the first 24 bits of each frame, forward the rest reshaped.
; Hold-out #25 (docs/holdouts.md), written after the isa-v1 freeze, firmware only.
; Spec: Worldsemi WS2812B data sheet (five-page English edition): data transfer time (T0H 0.4,
; T1H 0.8, T0L 0.85, T1L 0.45 us, +/-150 ns; RES above 50 us), tPLZ <= 300 ns, data transmission
; method (each pixel keeps 24 bits and passes the rest on, reshaped), 24-bit composition
; G7..G0 R7..R0 B7..B0, high bit first.
;
; Pins: DIN = ui3, DOUT = uo2.
; Lane 1 raises RST after 50 us of low DIN (reset code); lane 0 WATCHes it, so every frame starts
; clean. The pixel's own bits: one sample 0.6 us after each DIN rise (between T0H max 0.55 and
; T1H min 0.65 us); 24 bits = 3 bytes G R B spilled to dmem (frame k at 3k). Then every further
; bit is forwarded by two events in a fetch-free loop: DOUT rises on the DIN rise (4 cycles,
; 100 ns <= tPLZ), and falls on the DIN fall (row FF) or at the latest 0.8 us after its rise
; (row FB: a maximum that is due fires the event): a 0 keeps its input width, a 1 becomes exactly
; T1H, without ever looking at the bit.
.pin din = ui3
.pin dout = uo2
.idle dout=0

.detect RISE pin=din edge=rise
.detect FALL pin=din edge=fall
.detect EDGE pin=din edge=any
.class S    smp lane=0              ; own bit
.class R    out lane=0              ; DOUT rise
.class F    out lane=0              ; DOUT fall
.class IW   note lane=0             ; idle until the first reset
.class W1   note lane=1             ; a DIN edge
.class RST  note lane=1             ; 50 us without one (DIN low: reset code)

.row SB:   S    band ref=RISE lo=0.6us cond=RISE since=prev mode=need  ; data transfer time: 0 high <= 0.55 us, 1 high >= 0.65 us
.row RB:   R    band ref=RISE lo=0 cond=RISE since=prev mode=need      ; tPLZ <= 300 ns: DOUT follows DIN
.row FF:   F    follow ref=FALL lo=0 cond=FALL since=prev                 ; a 0 (or a short 1) ends with DIN
.row FB:   F    band ref=PREV lo=0.8us hi=0.8us                           ; T1H 0.8 us: a long 1 is cut to nominal
.row IWB:  IW   band ref=RST lo=0 cond=RST since=prev mode=need
.row W1B:  W1   band ref=EDGE lo=0 cond=EDGE since=prev mode=need
.row RSB:  RST  band ref=EDGE lo=50us last                                ; RES: low above 50 us
.lane 0 start=main
.lane 1 start=l1

main:   set coder, msb
        set yp, 0
        watch RST, frm
idle:   ev IW note
frm:    rxclr
        setn rxn, 24
        rep 1, rxdone
        ev S smp din                ; G7 .. B0
        rep 2, forever
        ev R drv1 dout
        ev F drv0 dout
        halt

l1:     rep 2, forever
        ev RST note                 ; (first: 50 us after reset, the power-up low counts as a reset)
        ev W1 note
        halt
