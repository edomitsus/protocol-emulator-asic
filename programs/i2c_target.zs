; I2C target at address 0x50 with a 16-byte register file at dmem[64..79].
; Write: [ptr, data...] stores at reg[ptr++]. Read: returns reg[ptr++] until the controller NACKs.
; Repeated START and STOP are handled by one watch vector (SDA edge while SCL is high).
; Before answering a read it stretches SCL for at least $STRETCH (a table entry, not code).
.param STRETCH = 2us
.pin scl = uio0
.pin sda = uio1
.equ THD = 300ns
.detect SCLr pin=scl edge=rise
.detect SCLf pin=scl edge=fall
.detect SS pin=sda edge=any qual=scl:1
.class IDLE out lane=0
.class CHK smp lane=0
.class SMP smp lane=0
.class FALL note lane=0         ; "SDA may change now": an observed SCL fall + hold
.class SDAO out lane=0          ; every SDA change we make
.class STR out lane=0           ; start of our clock stretch
.class STRR out lane=0          ; end of our clock stretch
.row SMP  band   ref=SCLr lo=0   cond=SCLr since=prev mode=need exact     ; sample at the observed rise
.row FALL band   ref=SCLf lo=THD cond=SCLf since=prev mode=need           ; SDA may change after a fall + hold
.row SDAO before                 cond=SCLr since=prev                     ; ...and must, before the next rise, or park
.row STRR band   ref=STR  lo=$STRETCH                                      ; hold SCL low at least this long
.lane 0 start=main

main:   set coder, msb
        ev IDLE rel scl
        ev IDLE rel sda
        watch SS, ss
idle:   jmp idle
ss:     ev CHK smp sda             ; SDA after the edge: 0 = START, 1 = STOP
        br bit idle
        set yp, 90                 ; address byte goes to a scratch byte
        setn rxn, 8
        rep 1, rxdone
        ev SMP smp sda
        cmp 0xA0
        br eq wr
        cmp 0xA1
        br eq rd
        jmp idle                   ; not our address: wait for the next START/STOP
wr:     ev FALL note
        ev SDAO drv0 sda           ; ACK
        ev FALL note
        ev SDAO rel sda
        set yp, 90
        setn rxn, 8                ; register pointer
        rep 1, rxdone
        ev SMP smp sda
        ptry 64
        ptrx 64
        ev FALL note
        ev SDAO drv0 sda
        ev FALL note
        ev SDAO rel sda
wdata:  setn rxn, 8
        rep 1, rxdone
        ev SMP smp sda
        ev FALL note
        ev SDAO drv0 sda
        ev FALL note
        ev SDAO rel sda
        jmp wdata                  ; a STOP or repeated START ends this through the watch
rd:     ev FALL note
        ev SDAO drv0 sda           ; ACK the address
        ev STR drv0 scl            ; stretch the ACK clock's low phase
        ev STRR rel scl
rbyte:  setn txn, 8
        rep 2, txdone
        ev FALL note
        ev SDAO symod sda
        ev FALL note
        ev SDAO rel sda            ; release for the controller's ACK
        ev SMP smp sda
        br !bit rbyte              ; ACK: next byte
        jmp idle                   ; NACK: wait for STOP
