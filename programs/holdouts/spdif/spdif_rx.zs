; S/PDIF (IEC 60958) receiver, 32 kHz frame rate (hold-out #6, written after the isa-v1 freeze).
; Input ui3 (TTL-level S/PDIF, or coax through a comparator). Biphase mark: a transition at
; every cell boundary, a second one mid-cell for a 1; cell = 1/(64 * 32 kHz) = 488.3 ns.
;
; Clock recovery without durations in code. Lane 0 runs a zero-overhead loop of two events:
; F, a note fired by the first edge after the previous sample (the cell boundary), and the
; sample S, 0.7 cell after it (second half of the cell, after any mid-cell edge). Lane 1 is a
; watchdog: its note T fires when the line has had no edge for 1.25 cells, which in biphase
; mark happens only in a preamble (three half cells at one level, a deliberate violation).
; Lane 0 has WATCH T armed for good: a preamble diverts it to three fixed preamble samples.
;
; One sample per cell, read through the NRZI decoder: two samples one cell apart differ by the
; boundary transition plus a mid-cell transition for a 1, so "same level" = 1 = the data bit.
; Each subframe gives exactly 32 samples, stored LSB first as one 32-bit word in dmem
; (circular, 24 subframes): bits 0-2 the preamble code (Z/B = 5, X/M = 6, Y/W = 0), bits
; 3-26 the 24 audio bits (LSB first), bit 27 V, 28 U, 29 C, 30 P, bit 31 = 0.
; Parity (time slots 4-31 even, IEC 60958-1) is checked on chip with a 1-bit CRC; a parity
; error raises irq bit 1.
.pin rx = ui3
.equ CELL = 1000000000ns / (64 * 32000)
.detect RXE pin=rx edge=any
.class F  note lane=0
.class S  smp  lane=0
.class SH smp  lane=0
.class S2 smp  lane=0
.class T  note lane=1
.row FEDGE: F  band ref=RXE lo=0 cond=RXE since=prev mode=need ; IEC 60958-4 biphase mark: a transition at every cell boundary
.row SNORM: S  band ref=prev:note lo=0.7*CELL-100ns          ; read the second half of the cell, after any mid-cell transition
.row SHALF: SH band ref=prev:smp lo=0.5*CELL                 ; preamble: one half cell later
.row SFULL: S2 band ref=prev:smp lo=1.0*CELL                 ; preamble: one cell later (the last half cell of the preamble)
.row TPRE:  T  band ref=RXE lo=1.25*CELL cond=RXE since=prev mode=need ; IEC 60958-1 preambles: 1.5 cells without a transition; data never exceeds 1 cell
.row TONCE: T  band ref=prev lo=4*CELL                       ; one preamble per subframe: ignore the second long run inside X and Z
.crc 0 poly=1 width=1 init=zeros residue=0
.lane 0 start=main
.lane 1 start=dog

main:   set coder, lsb nrzi
        set x, 2
        set ctrl, crcen crcrx          ; 1-bit CRC = parity, fed from receive
        watch T, pre
loop:   rep 2, forever
        ev F note
        ev S smp rx
pre:    ev F note                      ; the edge 1.5 cells into the preamble
        br xz, chk
        djnz pok                       ; first preamble after RUN: lock only (may be mid-preamble)
        set yp, 0                      ; second preamble: store from dmem[0]
        jmp pok
chk:    br crcok, pok                  ; parity of the subframe just finished
        irq 2
pok:    rxclr                          ; byte-align: this subframe's word starts here
        crci
        set crcskip, 3                 ; parity covers time slots 4-31, not the 3 preamble samples
        setn rxn, 2047
        ev S smp rx                    ; time slot 2, second half
        ev SH smp rx                   ; time slot 2/3 boundary half cell
        ev S2 smp rx                   ; time slot 3, second half: NRZI reference for slot 4
        jmp loop

dog:    ev T note
        jmp dog
