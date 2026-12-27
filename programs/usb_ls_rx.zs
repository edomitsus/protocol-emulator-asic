; Low-speed USB receiver (attempt): one packet of known length on D- (ui3), J = D- high.
; Samples SYNC..CRC with edge resynchronisation (same rows as the UART receiver), NRZI-decodes,
; removes stuff bits (flags a missing one), checks CRC16 over the data field, stores
; SYNC, PID, data and CRC bytes in dmem[0..]. irq 1 = good packet, 2 = stuff error, 4 = CRC bad.
; Limits (honest): the packet length must be known in advance (-D N data bytes): EOP (SE0) is
; not detected, because a single-ended sample cannot tell SE0 from K; no PID check in hardware.
.param N = 8
.pin dm = ui3
.equ BIT = 40000000 / 1500000
.equ W = BIT / 4
.detect DE pin=dm edge=any
.detect DF pin=dm edge=fall               ; J -> K: start of SYNC
.class SOP smp lane=0
.class SMP smp lane=0
.row SOP band   ref=DF   lo=BIT/2 cond=DF since=prev mode=need    ; centre of the first SYNC bit
.row SMP band   ref=prev lo=BIT-W hi=BIT+W                         ; USB 2.0 7.1.15: receiver jitter budget
.row SMP prefer ref=DE   lo=BIT/2 cond=DE since=prev mode=if       ; resync on a transition in this bit
.row SMP prefer ref=prev lo=BIT   cond=DE since=prev mode=unless   ; otherwise one bit after the last sample
.crc 0 poly=0x8005 width=16 init=ones xorout=ones residue=0x800D
.lane 0 start=main

main:   set coder, lsb nrzi stuff ones k=6
        set ctrl, crcen crcrx
        set crcskip, 16
        crci
        set yp, 0
        setn rxn, 8*(2+$N)+16
        ev SOP smp dm
        rep 1, rxdone
        ev SMP smp dm
        br stufferr bad
        br !crcok badcrc
        irq 1
        halt
bad:    irq 2
        halt
badcrc: irq 4
        halt
