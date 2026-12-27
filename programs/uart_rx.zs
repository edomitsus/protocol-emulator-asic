; UART receiver, 8N1, LSB first, with edge resynchronisation. -D BAUD=115200.
; Each data/stop sample prefers "half a bit after an edge seen since the previous sample";
; with no edge it prefers "one bit after the previous sample". A hard band of +/- BIT/4
; around the nominal point bounds the correction. Bytes land in dmem[0..].
.param BAUD = 115200
.param N = 8
.pin rx = ui3
.equ BIT = 40000000 / $BAUD
.equ W = BIT / 4
.detect RXF pin=rx edge=fall
.detect RXE pin=rx edge=any
.class SSTART smp lane=0
.class SBIT smp lane=0
.row SSTART band   ref=RXF  lo=BIT/2   cond=RXF since=prev mode=need   ; centre of the start bit
.row SBIT   band   ref=prev lo=BIT-W hi=BIT+W                           ; never more than W off nominal
.row SBIT   prefer ref=RXE  lo=BIT/2   cond=RXE since=prev mode=if      ; resync on an edge in this bit
.row SBIT   prefer ref=prev lo=BIT     cond=RXE since=prev mode=unless  ; otherwise nominal
.lane 0 start=main

main:   set coder, lsb
        set yp, 0
        set x, $N
byte:   ev SSTART smp rx
        br bit bad                 ; the start bit must still be low at its centre
        setn rxn, 8
        rep 1, rxdone
        ev SBIT smp rx
        ev SBIT smp rx             ; stop bit
        br !bit bad
        djnz byte
        halt
bad:    irq 2
        halt
