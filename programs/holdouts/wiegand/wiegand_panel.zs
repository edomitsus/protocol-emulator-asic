; Wiegand panel (receiver), 26-bit H10301 format (hold-out #10, written after the isa-v1 freeze).
; D0 ui3, D1 ui4: open-collector reader lines through a level shifter, idle high. A low pulse
; on D0 is a 0, on D1 a 1.
;
; One class PF is fed by both falling-edge detectors; the sample S reads D0 TS after it:
; low = the D0 pulse = 0, high = a D1 pulse = 1. So a bit costs one event and no code.
; Frame end: lane 1's note END fires when no pulse came for TEND (S is a slow class so the
; age reaches milliseconds); lane 0 keeps WATCH END armed.
; Parity on chip with 1-bit CRCs: bits 1-13 even (own profile), bits 14-26 odd (crci alt,
; lane 1's profile has residue 1).
; Result: dmem[0..2] = bits 1-24 MSB first, dmem[3] = bits 19-26 (bits 25, 26 in its low bits), irq bit 0 = frame
; OK, bit 1 = parity error (bits still stored, irq at the frame end), bit 2 = wrong length (frame discarded).
.param TS = 10us                    ; sample point after the falling edge (pulse width >= 20 us)
.param TEND = 25ms                  ; no pulse for this long: frame over (bit interval <= 20 ms)
.pin d0 = ui3
.pin d1 = ui4
.detect PF pin=d0 edge=fall filter
.detect PF pin=d1 edge=fall filter
.class S   smp  lane=0 slow
.class END note lane=1
.row SMP:  S   band ref=PF lo=$TS cond=PF since=prev mode=need   ; SIA AC-01 / HID: data pulse 20-100 us; read the line mid-pulse
.row GAP:  END band ref=S lo=$TEND cond=S since=prev mode=need    ; HID: pulse interval 200 us - 20 ms; a longer gap ends the frame
.crc 0 poly=1 width=1 init=zeros residue=0
.crc 1 poly=1 width=1 init=zeros residue=1
.lane 0 start=main
.lane 1 start=dog

main:   set coder, msb
        set ctrl, crcen crcrx
frame:  set yp, 0
        rxclr                        ; a short frame may leave a partial byte
        watch END, short
        crci                         ; even parity over bits 1-13
        setn rxn, 13
        rep 1, rxdone
        ev S smp d0
        br !crcok, perr1
        crci alt                     ; odd parity over bits 14-26
        setn rxn, 13
        rep 1, rxdone
        ev S smp d0
        watch END, done
        ev S smp d0                  ; a 27th pulse: not a 26-bit frame
long:   watch END, frame             ; wait until the line is quiet, then discard
        irq 4
        rep 1, forever
        ev S smp d0
done:   strx                         ; rxsr = bits 19-26: dmem[3] bits 1-0 = bits 25, 26
        br !crcok, perr2
        irq 1
        jmp frame
perr1:  crci alt                     ; keep receiving: the frame still ends at the gap
        setn rxn, 13
        rep 1, rxdone
        ev S smp d0
        watch END, perr3
        ev S smp d0
        jmp long
perr2:  irq 2
        jmp frame
perr3:  strx
        irq 2                        ; reported at the frame end, with all 26 bits in dmem
        jmp frame
short:  irq 4                        ; frame ended before 26 bits
        jmp frame

dog:    ev END note
        jmp dog
