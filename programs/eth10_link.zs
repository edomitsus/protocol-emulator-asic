; 10BASE-T link integrity: normal link pulses (NLP) on TD+ = uo6 / TD- = uo7, 100 ns wide,
; every 16 ms (802.3 14.2.1.1: 16 +/- 8 ms), forever (an idle link sends them continuously).
; Ages are 16-bit (1.6 ms max), so the 16 ms interval is ten 1.6 ms notes counted by djnz:
; a separation longer than the age range is built from a loop, honestly not a single row.
.pin tdp = uo6
.idle uo6=0 uo7=0
.class NLP out lane=0
.class NLPE out lane=0
.class TICK note lane=0
.row NLPE band ref=NLP  lo=100ns hi=100ns exact  ; pulse width (14.3.1.2.1: 100 ns nominal)
.row TICK band ref=prev lo=1.6ms exact            ; one tenth of the 16 ms link pulse interval
.row NLP  band ref=prev lo=1.6ms exact            ; the tenth tick
.lane 0 start=main pair=1

main:
pulse:  ev NLP drv1 tdp
        ev NLPE drv0 tdp
        set x, 9
tick:   ev TICK note
        djnz tick
        jmp pulse
