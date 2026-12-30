; 10BASE-T transmitter (TX only): one Ethernet frame on TD+ = uo6, TD- = uo7 (lane pair mode,
; through the usual external transformer/resistor network).
; The lane does the line coding: Manchester (bit 0 = +/-, bit 1 = -/+, IEEE 802.3 7.3.1.1),
; LSB first, CRC32 FCS over the frame (preamble and SFD skipped), appended and inverted.
; Then TP_IDL: hold + and go idle 300 ns later (802.3 14.3.1.2.1).
; dmem holds 7 x 0x55, 0xD5 and then the frame without FCS (-D LEN bytes, -D FRAME list).
; Honest note: transmit-only, so the table is again a delay chain (2 cycles per half bit).
; Clock: needs 40 MHz (120/3), which is NOT the guaranteed clock. At the guaranteed 30 MHz a half bit
; is 1.5 cycles: the lane cannot issue an event every 1.5 cycles (band-max fault), and even a
; perfect 1/2-cycle alternation would put bit-boundary edges 16.7 ns off the grid (802.3 TD jitter
; is a few ns). 40 MHz closes timing only at the typical corner (docs/platform.md Results 15-16).
.clock 40000000
.param LEN = 60
.param FRAME = 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0x02, 0x00, 0x00, 0x00, 0x00, 0x01, 0x08, 0x00
.pin tdp = uo6
.idle uo6=0 uo7=0
.class FIRST out lane=0
.class TXH out lane=0
.class IDLP out lane=0
.class IDLE out lane=0
.row TXH  band ref=prev lo=50ns hi=50ns exact     ; half a bit time at 10 Mb/s
.row IDLP band ref=prev lo=50ns hi=50ns exact     ; end of the last bit cell
.row IDLE band ref=IDLP lo=300ns hi=300ns exact   ; TP_IDL: + for 250..450 ns after the last bit
.crc 0 poly=0x04C11DB7 width=32 init=ones xorout=ones
.lane 0 start=main pair=1
.dmem 0: 0x55, 0x55, 0x55, 0x55, 0x55, 0x55, 0x55, 0xD5, $FRAME

main:   set coder, lsb manch
        set ctrl, crcen append
        set crcskip, 64             ; preamble + SFD are not covered by the FCS
        crci
        set xp, 0
        setn txn, 8*(8+$LEN)
        ev FIRST sym tdp
        rep 1, txdone
        ev TXH sym tdp
        ev IDLP drv1 tdp
        ev IDLE drv0 tdp
        halt
