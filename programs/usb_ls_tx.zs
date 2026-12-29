; Low-speed USB (1.5 Mbit/s) transmitter: one DATA0 packet from a device.
; Pins: D- on uio0, D+ on uio1, driven as a pair (lane pair mode: D+ = NOT D- for symbols,
; both low for SE0). Low-speed J = D- high. The board has the device's 1.5 kohm pull-up on D-.
; The lane's coder does everything the line needs: LSB first, bit stuffing (a 0 after six 1s,
; including a final stuff bit), NRZI, and CRC16 over the data field (skipping SYNC and PID),
; appended high-order bit first and inverted. EOP: SE0 for two bit times, J for one, release.
; Honest note: like UART TX this is a pure transmit chain, so the table degenerates to exact
; separations from the previous edge (a fractional delay line: 26 11/16 cycles per bit).
.param N = 8
.param DATA = 0x12, 0x01, 0xFF, 0xFF, 0x00, 0x7E, 0x3F, 0x08
.pin dm = uio0
.idle dm=z uio1=z
.equ BIT = 40000000 / 1500000
.class FIRST out lane=0
.class TXB out lane=0
.class SE0 out lane=0
.class EOPJ out lane=0
.class DONE out lane=0
.row TXB  band ref=prev lo=BIT hi=BIT        ; USB 2.0 7.1.11: TLDRATE 1.5 Mb/s +-1.5 %
.row SE0  band ref=prev lo=BIT hi=BIT        ; EOP starts one bit after the last bit
.row EOPJ band ref=prev lo=2*BIT hi=2*BIT    ; 7.1.13.2: TLEOPT, SE0 for two bit times
.row DONE band ref=prev lo=BIT hi=BIT        ; J for one bit time, then release to idle
.crc 0 poly=0x8005 width=16 init=ones xorout=ones residue=0x800D
.lane 0 start=main pair=1
.dmem 0: 0x80, 0xC3, $DATA                   ; SYNC (KJKJKJKK), PID DATA0, data

main:   set coder, lsb nrzi stuff ones k=6
        set ctrl, crcen append
        set crcskip, 16             ; SYNC and PID are not covered by the CRC
        crci
        set xp, 0
        setn txn, 8*(2+$N)
        ev FIRST sym dm
        rep 1, txdone
        ev TXB sym dm
        ev SE0 drv0 dm
        ev EOPJ drv1 dm
        ev DONE rel dm
        halt
