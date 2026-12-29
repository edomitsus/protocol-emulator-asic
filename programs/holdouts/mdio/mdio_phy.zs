; IEEE 802.3 Clause 22 MDIO, PHY role (hold-out #28, written after the isa-v1 freeze).
; MDC ui3 (input from the station), MDIO uio0 (3-state, pull-up on the board).
; uio5 (zr) is a scratch pin held low (leave it unconnected): lane 0 samples it to shift a
; constant 0 into rxsr.
;
; Frame (22.2.4.5): PRE (32 ones) ST=01 OP (10 read, 01 write) PHYAD[4:0] REGAD[4:0] TA DATA[15:0],
; MSB first. The PHY samples MDIO on the MDC rise and, in a read, drives the second TA bit (0)
; and the data 0-300 ns after the MDC rise (22.3.4).
; Registers: 32 x 16 bits in data memory, big-endian, register r at dmem[2r].
; REGAD is sampled into rxsr: r4 r3 (movx -> x = group), r2 r1 r0, then a 0 from zr, so
; rxsr & 15 = 2 * (r & 7): ptrx/ptry index the 16-byte group chosen with br xz / djnz.
.param PHYAD = 1
.param TVAL = 300ns                      ; 22.3.4: MDIO valid 0-300 ns after the MDC rise (PHY driving)
.pin mdc = ui3
.pin io = uio0
.pin zr = uio5
.idle io=z zr=0
.equ RDC = 0x40 + $PHYAD
.equ WRC = 0x20 + $PHYAD
.detect RCK pin=mdc edge=rise
.class S smp lane=0
.class A out lane=0
.class D smp lane=0
.row AMAX: A band ref=RCK lo=0 hi=$TVAL cond=RCK since=prev mode=if ; 802.3 22.3.4: PHY drives MDIO 0-300 ns after the MDC rise
.row DRV:  A band ref=RCK lo=0 cond=RCK since=prev mode=need        ; 802.3 22.3.4: ... and not before it (the station samples at the rise)
.row SMP:  S band ref=RCK lo=0 cond=RCK since=prev mode=need        ; 802.3 22.3.4: MDIO sampled on the MDC rising edge
.row ZERO: D band ref=prev:smp lo=0                                 ; constant 0 from the scratch pin
.lane 0 start=pre
.dmem 0: 0x11, 0x00, 0x78, 0x09, 0x00, 0x00, 0x5A, 0x51

pre:    set coder, msb
        set x, 32
p1:     ev S smp io                      ; 22.2.4.5.1 preamble: 32 ones
        br !bit, pre
        djnz p1
p2:     ev S smp io                      ; more ones, or the first ST bit (0)
        br bit, p2
        ev S smp io                      ; ST second bit = 1
        br !bit, pre
        rxclr
        setn rxn, 7
        ev S smp io                      ; OP
        ev S smp io
        ev S smp io                      ; PHYAD
        ev S smp io
        ev S smp io
        ev S smp io
        ev S smp io
        cmp WRC
        br !eq, ckr
        cmp 0xFF                         ; eq := 0: a write
        jmp reg
ckr:    cmp RDC                          ; eq = 1: a read
        br !eq, pre                      ; another PHY, or a bad OP: wait for a preamble
reg:    rxclr
        setn rxn, 6
        ev S smp io                      ; REGAD[4]
        ev S smp io                      ; REGAD[3]
        movx
        ev S smp io                      ; REGAD[2:0]
        ev S smp io
        ev S smp io
        ev D smp zr
        br xz, g0
        djnz g23
        ptrx 16
        ptry 16
        jmp go
g23:    djnz g3
        ptrx 32
        ptry 32
        jmp go
g3:     ptrx 48
        ptry 48
        jmp go
g0:     ptrx 0
        ptry 0
go:     br !eq, wr
        ev A drv0 io                     ; 22.2.4.5.6 TA: Z then 0 from the PHY
        setn txn, 16
        rep 1, txdone
        ev A sym io                      ; DATA[15:0]
        ev A rel io
        jmp pre
wr:     ev S smp io                      ; TA (1, 0 from the station)
        ev S smp io
        rxclr
        setn rxn, 16
        rep 1, rxdone
        ev S smp io
        jmp pre
