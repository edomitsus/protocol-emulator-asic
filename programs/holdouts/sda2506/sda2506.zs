; Siemens SDA 2506-5 serial EEPROM (128 x 8), chip in the EEPROM role. Hold-out #3
; (docs/holdouts.md), written after the isa-v1 freeze, firmware only.
; Spec: Siemens "Nonvolatile Memory 1-Kbit E2PROM SDA 2506-5", Preliminary Data 06.94:
; Circuit Description (control word A0..A6 + CB, LSB first; write word D0..D7 A0..A6 CB),
; Read / Erase / Write (Figs. UED01268-UED01271), characteristics p. 21 (tDD <= 2.5 us).
;
; Pins: /CE = ui3, F = ui4, D = uio0 (open drain, pull-up). LOOP is a board wire joining uio6
; and uio7, with a pull-up: the chip has no ALU, so to compute "old AND new" (an EEPROM write
; only clears bits) lane 0 drives uio6 and lane 1 drives uio7 open drain at the same time and
; lane 0 samples the wired AND. (One pad cannot do it: two lanes on one pin share one output
; register, the higher lane wins.)
; Erase is the same engine with both lanes sending ones; it also reloads the address byte.
;
; The chip has no indexed addressing beyond 16 bytes (ptrx/ptry add rxsr[3:0]), so the address
; is decoded as it arrives: A0..A3 go to rxsr[3:0], and A4, A5, A6 are branched on as they are
; sampled (a 3-level tree that leaves the bank in x). Words 0-79 live in dmem[0..79];
; addresses 80-127 do not fit the 96-byte data memory: they read 0xFF and writes are dropped.
; Every byte of a control word is decoded as if it were the address; the last one before /CE
; falls is. Lane 1 keeps the first byte of a 16-bit word (the write data) in dmem[80].
.pin ce = ui3
.pin f = ui4
.pin d = uio0
.pin loopa = uio6
.pin loopb = uio7
.idle d=z loopa=z loopb=z
.equ SCR = 80
.equ SCRA = 82
.equ FFC = 83
.equ DUMP = 84
.equ TDD = 2.5us

.detect CEf pin=ce edge=fall
.detect CEr pin=ce edge=rise
.detect FfC pin=f edge=fall qual=ce:1   ; F falling edge while /CE = 1: a control bit
.detect Ff  pin=f edge=fall             ; any F falling edge
.class S    smp lane=0                  ; control bit (lane 0: address decode)
.class DOUT out lane=0                  ; read data bit on D (also a note: start pulse seen)
.class DREL out lane=0                  ; D high-impedance after /CE rises
.class ORD  smp lane=0                  ; untimed sample (program order)
.class LA   out lane=0                  ; lane 0's bit on LOOP
.class S2   smp lane=0                  ; LOOP sample = wired AND of both lanes' bits
.class S1   smp lane=1                  ; control bit (lane 1: data byte capture)
.class B    out lane=1                  ; lane 1's bit on LOOP
.class W1   note lane=1                 ; lane 1 waits for /CE to rise
.class ORD1 smp lane=1                  ; untimed sample of lane 1

.row DMAX: DOUT band ref=Ff  hi=TDD cond=Ff  since=prev mode=if       ; SDA2506 p.21 tDD <= 2.5 us: output valid after the F falling edge
.row RMAX: DREL band ref=CEr hi=TDD cond=CEr since=prev mode=if       ; SDA2506 Read: D high-impedance after /CE 0->1 (tDD)
.row SB:   S    band ref=FfC lo=0 cond=FfC since=prev mode=need        ; SDA2506: D held tHD around the F falling edge; sampled there
.row SB1:  S1   band ref=FfC lo=0 cond=FfC since=prev mode=need        ; same bit, lane 1
.row DO:   DOUT band ref=Ff  lo=0 cond=Ff  since=prev mode=need        ; SDA2506 Read: next bit after each trailing edge of F
.row DR:   DREL band ref=CEr lo=0 cond=CEr since=prev mode=need        ; SDA2506 Read: output off when /CE goes 0->1
.row WR:   W1   band ref=CEr lo=0 cond=CEr since=prev mode=need        ; lane 1: next control word starts with /CE high
.row PAIR: B    band ref=LA  lo=0 cond=LA  since=self mode=need        ; LOOP: lane 1's bit follows lane 0's bit
.row AND:  S2   band ref=B   lo=25ns cond=B since=prev mode=need       ; LOOP: sample after both open-drain bits are on the wire
.lane 0 start=main
.lane 1 start=l1
.dmem 83: 0xFF

; ------------------------------------------------------------ lane 0: decode, read, program
main:   set coder, lsb
        watch CEf, cef
ctl:
byte:   set yp, SCRA                ; lane 0's spill of each byte lands here (the last is the address)
        setn rxn, 4
        rep 1, rxdone
        ev S smp d                  ; A0..A3 -> rxsr[3:0] once the byte is complete
        setn rxn, 4
        ev S smp d                  ; A4
        br bit n1
        ev S smp d                  ; A5 (A4 = 0)
        br bit n01
        ev S smp d                  ; A6 (00)
        br bit k4
        set x, 1
        jmp cbit
k4:     set x, 5
        jmp cbit
n01:    ev S smp d                  ; A6 (A5 = 1, A4 = 0)
        br bit unm
        set x, 3
        jmp cbit
n1:     ev S smp d                  ; A5 (A4 = 1)
        br bit n11
        ev S smp d                  ; A6 (01)
        br bit unm
        set x, 2
        jmp cbit
n11:    ev S smp d                  ; A6 (11)
        br bit unm
        set x, 4
        jmp cbit
unm:    set x, 6
cbit:   ev S smp d                  ; CB (byte complete: spilled to SCRA)
        jmp byte

cef:    djnz c1                     ; x = bank + 1: point xp (read) and yp (program) at the word
        ptrx 0
        ptry 0
        set x, 1
        jmp go
c1:     djnz c2
        ptrx 16
        ptry 16
        set x, 2
        jmp go
c2:     djnz c3
        ptrx 32
        ptry 32
        set x, 3
        jmp go
c3:     djnz c4
        ptrx 48
        ptry 48
        set x, 4
        jmp go
c4:     djnz c5
        ptrx 64
        ptry 64
        set x, 5
        jmp go
c5:     set xp, FFC                 ; address 80-127: not stored
        set yp, DUMP
        set x, 6
go:     br bit prog                 ; CB (the last control bit)
        setn txn, 8                 ; read: D0..D7, one per F falling edge
        rep 1, txdone
        ev DOUT symod d
        ev DREL rel d
        jmp ctl

prog:   setn rxn, 0                 ; (a control byte may have been started: do not shift D in)
        ev ORD smp d                ; D at /CE falling: 1 = erase, 0 = write
        br !bit pw
        ldi 0xFF                    ; erase: ones AND ones
pw:     ev DOUT rel d               ; trailing edge of the start pulse: programming starts (D stays released)
        setn txn, 8
        setn rxn, 8
        rep 2, txdone
        ev LA symod loopa            ; old word (write) or ones (erase)
        ev S2 smp loopa              ; AND lane 1's bit -> rxsr -> spilled into the word
        set yp, SCRA                ; reload the address byte from SCRA through LOOP (lane 1 sends it),
        ldi 0xFF                    ; so an erase can be followed by a write without a new control word
        setn txn, 8
        setn rxn, 8
        rep 2, txdone
        ev LA symod loopa
        ev S2 smp loopa              ; (the last bits on LOOP are ones: both lanes have released it)
        ev DREL rel d               ; wait for /CE 0->1
        jmp ctl

; ------------------------------------------------------------ lane 1: data byte, LOOP partner
l1:     set coder, lsb
        watch CEf, l1cef
l1rst:  rxclr
        set yp, SCR                 ; byte 1 -> SCR (write data), byte 2 -> SCR+1
        setn rxn, 16
        rep 1, forever
        ev S1 smp d
l1cef:  br !bit l1w                 ; CB = 0: a read, nothing for lane 1
        ev ORD1 smp d               ; 1 = erase, 0 = write
        br !bit l1wr
        ldi 0xFF
        jmp l1go
l1wr:   set xp, SCR
l1go:   setn txn, 8
        rep 1, txdone
        ev B symod loopb
        set xp, SCRA                ; then the address byte back to lane 0
        setn txn, 8
        rep 1, txdone
        ev B symod loopb             ; (its last bit is CB = 1: LOOP is left released)
l1w:    ev W1 note
        jmp l1rst
