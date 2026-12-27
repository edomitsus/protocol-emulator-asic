; SPI target, any mode: -D EDGE=rise for modes 0 and 3, -D EDGE=fall for modes 1 and 2 (the
; controller's sampling edge), MSB first. Answers with dmem[0..], stores MOSI bytes in dmem[32..].
; MISO changes as soon as the controller's sampling edge for the current bit is seen (the
; controller no longer needs the old bit), giving the full SCK period for the next bit.
; A CS rise aborts the frame through a watch vector.
.pin sck = ui3
.pin mosi = ui4
.pin cs = ui5
.pin miso = uio2
.detect CSF pin=cs edge=fall
.detect CSR pin=cs edge=rise
.detect SEDGE pin=sck edge=$EDGE
.class MIDLE out lane=0
.class MOUT0 out lane=0
.class MOUT out lane=0
.class SMP smp lane=0
.row MOUT0 band ref=CSF   lo=0 cond=CSF since=prev mode=need exact   ; bit 0: as soon as CS falls
.row MOUT  band ref=SEDGE lo=0 cond=SEDGE since=prev mode=need exact ; later bits: right after the sampling edge
.row SMP  band ref=SEDGE lo=0 cond=SEDGE since=prev mode=need exact ; sample MOSI aligned with the sampling edge
.lane 0 start=main
.dmem 0: 0xC5, 0x3A, 0x0F, 0xF0

main:   set coder, msb
        ev MIDLE rel miso
        watch CSR, frame
frame:  set xp, 0
        set yp, 32
        setn txn, 255
        setn rxn, 255
        ev MOUT0 sym miso
        rep 2, rxdone
        ev SMP smp mosi np
        ev MOUT sym miso
        halt
