; SPI target, any mode, MSB first. Answers with dmem[0..], stores MOSI bytes in dmem[32..].
;   -D EDGE=rise for modes 0 and 3, EDGE=fall for modes 1 and 2 (the controller's sampling edge).
;   -D OEDGE=<opposite of EDGE> NP=   (default, "launch"): MISO changes after the launch edge, as
;        datasheets specify; bit 0 is driven as soon as CS falls. SMP becomes PREV, so
;        "OEDGE since prev" is the launch edge after this bit's sample.
;   -D OEDGE=<same as EDGE> NP=np     ("sample"): MISO changes right after the sampling edge. The
;        controller no longer needs the old bit, so the next bit gets a full SCK period instead of
;        half of one: this is how the target keeps up with fast clocks despite synchroniser
;        latency. SMP is marked np so that MOUT can use the same sampling edge.
; A CS rise releases MISO and re-arms the frame through a watch vector.
.param EDGE = rise
.param OEDGE = fall
.param NP =
.pin sck = ui3
.pin mosi = ui4
.pin cs = ui5
.pin miso = uio2
.detect SEDGE pin=sck edge=$EDGE
.detect OEDGE pin=sck edge=$OEDGE
.detect CSF pin=cs edge=fall
.detect CSR pin=cs edge=rise
.class MIDLE out lane=0
.class MOUT0 out lane=0
.class MOUT out lane=0
.class SMP smp lane=0
.row MOUT0 band ref=CSF   lo=0 cond=CSF since=prev mode=need exact   ; bit 0: as soon as CS falls
.row MOUT  band ref=OEDGE lo=0 cond=OEDGE since=prev mode=need exact ; later bits: right after the output edge
.row SMP   band ref=SEDGE lo=0 cond=SEDGE since=prev mode=need exact ; sample MOSI aligned with the sampling edge
.lane 0 start=main
.dmem 0: 0xC5, 0x3A, 0x0F, 0xF0

main:   set coder, msb
        watch CSR, abort
frame:  set xp, 0
        set yp, 32
        setn txn, 255
        setn rxn, 255
        ev MOUT0 sym miso
        rep 2, rxdone
        ev SMP smp mosi $NP
        ev MOUT sym miso
        halt
abort:  ev MIDLE rel miso           ; CS high: stop driving MISO
        jmp frame
