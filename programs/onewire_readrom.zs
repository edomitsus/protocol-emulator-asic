; 1-Wire controller (standard speed) on uio2 with an external pull-up: reset, presence check,
; READ ROM (0x33), read the 8 ROM bytes into dmem[32..] and check their CRC8 in hardware.
; irq 1 = ROM read and CRC good, 2 = no presence pulse, 4 = CRC bad.
; Write and read slots use one data-selected class pair: REL0/REL1 is chosen by the bit being
; sent, and each has its own low time in the table. Recovery between slots is anchored on the
; OBSERVED rising edge, so a slow pull-up stretches the gap instead of breaking the slot.
.pin ow = uio2
.detect RISE pin=ow edge=rise
.class RSTL out lane=0           ; reset: pull low
.class RSTR out lane=0           ; reset: release
.class PSMP smp lane=0           ; presence sample
.class FALL out lane=0           ; slot start
.class REL0/REL1 out lane=0      ; end of the low part of a slot (by data bit)
.class SMP smp lane=0            ; read-slot sample
.row RSTR band ref=RSTL lo=500us                          ; DS18B20 tRSTL >= 480 us
.row PSMP band ref=RSTR lo=70us  hi=75us                  ; after tPDHIGH max (60 us), inside tPDLOW
.row FALL band ref=RSTR lo=490us                          ; tRSTH >= 480 us before the first slot
.row FALL band ref=FALL lo=70us                           ; tSLOT 60..120 us
.row FALL band ref=RISE lo=2us cond=RISE since=self mode=need ; tREC >= 1 us from the observed rise
.row REL1 band ref=FALL lo=6us  hi=10us                   ; write-1 / read: tLOW1 1..15 us
.row REL0 band ref=FALL lo=62us hi=70us                   ; write-0: tLOW0 60..120 us
.row SMP  band ref=FALL lo=12us hi=14us                   ; read: before tRDV = 15 us
.crc 0 poly=0x31 width=8 init=zeros residue=0
.lane 0 start=main
.dmem 0: 0x33

main:   set coder, lsb
        ev RSTL drv0 ow
        ev RSTR rel ow
        ev PSMP smp ow np
        br bit nodev                ; line still high at 70 us: nobody answered
        set xp, 0
        setn txn, 8
        rep 2, txdone               ; READ ROM command, LSB first
        ev FALL drv0 ow
        ev REL0 rel ow x
        set ctrl, crcen crcrx
        crci
        set yp, 32
        setn rxn, 64
        rep 3, rxdone               ; 64 read slots
        ev FALL drv0 ow
        ev REL1 rel ow
        ev SMP smp ow
        br !crcok badcrc
        irq 1
        halt
nodev:  irq 2
        halt
badcrc: irq 4
        halt
