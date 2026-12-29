; SAE J1850 VPW (10.4 kbit/s) node with arbitration. Hold-out #15 (docs/holdouts.md), written
; after the isa-v1 freeze, firmware only.
; Spec (SAE J1850 is paywalled): Freescale S12BDLC Block Guide V01.03, 4.1.1 frame format and CRC,
; 4.1.2 VPW symbols (each bit is one level between two transitions, levels alternate, every byte
; starts passive; 0 = passive 64 us / active 128 us, 1 = passive 128 us / active 64 us; SOF
; active 200 us, EOD passive 200 us), table 4-1 transmitter and table 4-3 receiver timing.
;
; Pin: BUS = uio0, open drain, 0 = active (the logic side of an inverting transceiver).
; Receiving (lane 0) has a neat property: sample the bus when the symbol is decided, i.e. at
; the next transition if it comes before 96 us (short) or at 96 us (long). Then the level read
; IS the bit, for both symbol levels: passive short -> already active = 0, passive long -> still
; passive = 1, active short -> already passive = 1, active long -> still active = 0. So one
; sample per bit (row SF: follow the next edge, row SL: or 96 us after the last edge), and a note
; N that takes the transition starting the next symbol (at once after a short symbol, or when it
; comes after a long one).
; Lane 2 raises FRM when the bus has kept its level for 164 us (SOF if active, EOD if passive,
; table 4-3); lane 0 WATCHes it. The CRC (x^8+x^4+x^3+x^2+1, preset FF) runs over every sampled
; bit; at EOD it has also taken two extra passive "bits" (the sample 96 us into the EOD and the
; level read when FRM comes at 164 us), so the good-frame residue is C4 shifted by two 1 bits = 0x10.
; Received bytes go to dmem from 0, each
; frame closed by a two-byte marker (5A 00 = CRC good, BA 00 = bad).
; Transmitting (lane 1): SOF after an IFS of 300 us, then each passive symbol ends with an
; active drive and each active symbol with a release; the transmit bit picks the class of that
; event (X flag: pair P0/P1 or A0/A1), whose row gives 64 or 128 us. CRC appended by the lane.
; Arbitration: a foreign edge while a passive symbol runs is a "before" row (LOST), and a bus that
; does not go passive within 5 us of our release is a passed maximum (RH): either parks lane 1
; (cause visible in STATUS); the host restarts it to retry after the winner's frame.
; Timing: passive symbols are timed from the bus edge that started them (P0L/P1L, `exact`: no
; synchroniser margin, so two transmitters with the same bit change the bus in the same cycle and
; neither sees the other's edge early); active symbols from our own drive (A0L/A1L, ref=PREV: our
; own edge is not seen yet when the row is evaluated).
; The frame to send: dmem[64..], $N bytes (without CRC).
.param N = 5
.pin bus = uio0
.idle bus=z
.equ TXB = 64
.dmem 64: 0x68, 0x6A, 0xF1, 0x01, 0x00, 0, 0, 0, 0, 0, 0, 0
.crc 0 poly=0x1D width=8 init=ones residue=0x10
.crc 1 poly=0x1D width=8 init=ones xorout=ones

.detect EDGE pin=bus edge=any
.class N    note lane=0             ; the transition that starts a symbol
.class S    smp lane=0              ; the bit, sampled when the symbol is decided
.class ZS   smp lane=0              ; bus level when FRM came
.class IW   note lane=0             ; idle
.class SOFA out lane=1              ; SOF: bus active
.class SOFR out lane=1              ; SOF end
.class P0/P1 out lane=1             ; end of a passive symbol (drive active), by bit
.class A0/A1 out lane=1             ; end of an active symbol (release), by bit
.class R    note lane=1             ; the bus went passive after our release
.class W2   note lane=2             ; any transition
.class FRM  note lane=2             ; 164 us without one

.row RH:   R    band ref=PREV hi=5us                                 ; arbitration: the bus must follow our release (else another node is active: lost)
.row NB:   N    band ref=EDGE lo=0 cond=EDGE since=self mode=need     ; 4.1.2: each bit is the level between two transitions
.row SF:   S    follow ref=EDGE lo=0 cond=EDGE since=prev             ; table 4-3: a transition before 96 us ends a short symbol
.row SL:   S    band ref=EDGE lo=96us last                            ; table 4-3: short 32-95 us, long 96-163 us
.row FRB:  FRM  band ref=EDGE lo=164us last                           ; table 4-3: SOF / EOD 164-239 us
.row W2B:  W2   band ref=EDGE lo=0 cond=EDGE since=prev mode=need     ; (lane 2) next transition
.row IWB:  IW   band ref=FRM lo=0 cond=FRM since=prev mode=need       ; (lane 0 idle)
.row IFS:  SOFA band ref=EDGE lo=300us last                           ; table 4-1 / 4.1.1: IFS 298-302 us of passive bus before an SOF
.row SOFL: SOFR band ref=SOFA lo=200us                                ; table 4-1: SOF active 198-202 us
.row P0L:  P0   band ref=EDGE lo=64us last exact                      ; table 4-1: passive 0 = short 62-66 us
.row P1L:  P1   band ref=EDGE lo=128us last exact                     ; table 4-1: passive 1 = long 126-130 us
.row A1L:  A1   band ref=PREV lo=64us                                 ; table 4-1: active 1 = short
.row A0L:  A0   band ref=PREV lo=128us                                ; table 4-1: active 0 = long
.row LOST0: P0  before ref=EDGE cond=EDGE since=prev                  ; arbitration: the bus went active while we are passive
.row LOST1: P1  before ref=EDGE cond=EDGE since=prev                  ; (same)
.row RB:   R    band ref=EDGE lo=0 cond=EDGE since=prev mode=need     ; (the release's rising edge)
.lane 0 start=main
.lane 1 start=tx
.lane 2 start=l2

; ---------------------------------------------------------------- lane 0: receiver
main:   set coder, msb
        set yp, 0
        watch FRM, frm
idle:   ev IW note
frm:    ev ZS smp bus               ; active for 164 us: SOF; passive: EOD
        br bit, eod
        rxclr
        crci
        set ctrl, crcen crcrx
        setn rxn, 511
        ev N note                   ; (an old transition: fires at once)
        rep 2, forever
        ev N note                   ; symbol start (the SOF's end first)
        ev S smp bus                ; the bit
        halt
eod:    capset 0xBA
        br !crcok, mk
        capset 0x5A
mk:     stc                         ; frame marker
        set ctrl, none
        jmp idle

; ---------------------------------------------------------------- lane 1: transmitter
tx:     set coder, msb
        crci
        set ctrl, crcen append
        set xp, TXB
        setn txn, 8*$N
        ev SOFA drv0 bus
        ev SOFR rel bus
        ev R note
        rep 3, txdone
        ev P0 drv0 bus x            ; passive symbol over: bus active (64 or 128 us by the bit)
        ev A0 rel bus x             ; active symbol over: release (by the bit)
        ev R note
        irq 1                       ; sent (EOD follows: the bus stays passive)
        halt

; ---------------------------------------------------------------- lane 2: SOF / EOD finder
l2:     rep 2, forever
        ev W2 note
        ev FRM note
        halt
