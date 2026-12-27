; UART transmitter, 8N1, LSB first. -D BAUD=115200 (default) or any rate.
; Honest note: transmit-only UART is the degenerate case of this architecture: the table is
; a chain of exact separations from the previous event, i.e. a delay line with a fractional
; accumulator. The model is the same, it just has nothing to react to.
.param BAUD = 115200
.pin tx = uo2
.equ BIT = 40000000 / $BAUD                 ; cycles per bit (fractional)
.class TIDLE out lane=0
.class TSTART out lane=0
.class TBIT out lane=0
.class TEND mark lane=0
.row TSTART band ref=prev lo=BIT            ; start bit at least one bit after the stop bit / idle
.row TBIT   band ref=prev lo=BIT hi=BIT     ; data and stop bits: exactly one bit after the previous edge
.row TEND   band ref=prev lo=BIT            ; let the last stop bit finish
.lane 0 start=main
.dmem 0: 0x55, 0x00, 0xFF, 0xA7, 0x0D, 0x0A

main:   set coder, lsb
        set xp, 0
        ev TIDLE drv1 tx
        set x, 6
byte:   setn txn, 8
        ev TSTART drv0 tx
        rep 1, txdone
        ev TBIT sym tx
        ev TBIT drv1 tx            ; stop bit
        djnz byte
        ev TEND mark
        halt
