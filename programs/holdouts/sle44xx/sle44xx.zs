; Siemens SLE 4442 synchronous memory card (2-wire link), chip in the CARD role. Hold-out #9
; (docs/holdouts.md), written after the isa-v1 freeze, firmware only.
; Spec: SLE 4432/4442 data sheet (07.95), read in the text of the pin- and protocol-compatible
; second source Integral IZE4442: 2.2 transmission protocol, F2 answer-to-reset, F3/F4 command
; entry, F16 outgoing data, F17 processing, 2.3.x commands, 2.4 PSC verification, 2.6 break,
; 2.7 failures, table 3.2.4 AC characteristics.
;
; Pins: RST = ui3, CLK = ui4, I/O = uio0 (open drain, the reader's pull-up), LOOP = uio6 (a
; spare pad with a pull-up: the lane sends a stored byte out on it and reads it back, the only
; way to move a data-memory byte into the receive path).
; The chip has no ALU; the card's byte logic is done in the CRC unit, configured as x^8 + 1:
;  * COMPARE (PSC verification, 2.4): the stored reference byte is sent round LOOP and sampled
;    into the CRC, then the reader's byte is fed as it arrives; x^8 + 1 leaves (ref xor data) in
;    the CRC, so crcok (residue 0) means equal;
;  * "address < 16": the same CRC fed with address bits 4-7 only (crcskip 4).
;
; Memory: main memory bytes 0-15 live in dmem[0..15], followed by 16 bytes of FF, so a READ MAIN
; of 128 bits from N covers the stored rest and then ones; after that the card leaves I/O
; released, which reads as FF to the end. Protection dmem[32..35], security memory dmem[36..39]
; (error counter, reference bytes). capr = 1 once the PSC has been verified.
;
; Scope (128-word program memory): answer-to-reset, break, READ MAIN / PROTECTION / SECURITY,
; the PSC verification sequence (error-counter update, three COMPAREs, unlock, counter erase).
; Not implemented (the card answers with a failure, I/O stays released): UPDATE MAIN MEMORY,
; WRITE PROTECTION MEMORY, updates of the reference bytes, a verified counter update other than
; FF. Not checked: COMPARE order (1, 2, 3), that a locked counter update only clears bits.
.pin rst = ui3
.pin clk = ui4
.pin io = uio0
.pin la = uio6
.idle io=z la=z
.equ MEM = 0
.equ PROT = 32
.equ ECB = 36
.equ REF = 37
.equ CMD = 40
.equ DAT = 42
.equ ZERO = 43
.equ T7 = 2.5us
.crc 0 poly=0x01 width=8 init=zeros residue=0

.detect CKR  pin=clk edge=rise
.detect FALL pin=clk edge=fall
.detect FALL pin=rst edge=fall              ; F2: DO0 follows RST falling (t13), later bits CLK falls
.detect RW   pin=rst edge=rise              ; 2.6 break / F2 reset ...
.detect RW   pin=clk edge=rise qual=rst:1   ; ... and the answer-to-reset clock pulse during RST high
.detect SS   pin=io edge=fall qual=clk:1    ; F4: start condition ...
.detect SS   pin=io edge=rise qual=clk:1    ; ... and stop condition (I/O changes while CLK is high)
.class S    smp lane=0                      ; command bit
.class DO   out lane=0                      ; card I/O change after a CLK (or RST) fall
.class W    note lane=0                     ; waits for a start or stop condition
.class K    out lane=0                      ; release at RST rise; own bit on LOOP (read back)
.class SL   smp lane=0                      ; LOOP read-back / CLK level

.row DOM:  DO  band ref=FALL hi=T7 cond=FALL since=prev mode=if        ; T3.2.4 t7/t8/t9/t13 <= 2.5 us after the CLK (RST) fall
.row DOL:  DO  band ref=FALL lo=0 cond=FALL since=prev mode=need       ; 2.2: all card I/O changes follow a CLK falling edge
.row SB:   S   band ref=CKR lo=0 cond=CKR since=prev mode=need         ; F4: command bits are taken with the CLK rising edge
.row WS:   W   band ref=SS lo=0 cond=SS since=prev mode=need           ; F4: start / stop condition
.row CPY:  SL  band ref=K lo=150ns                                     ; LOOP: own bit settled before it is read back
.lane 0 start=main

.dmem 0: 0xA2, 0x13, 0x10, 0x91, 0x00, 0x11, 0x22, 0x33, 0x44, 0x55, 0x66, 0x77, 0x88, 0x99, 0xAA, 0xBB
.dmem 16: 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF
.dmem 32: 0xF0, 0xFF, 0xFF, 0xFF            ; protection: bytes 0-3 protected (bit = 0)
.dmem 36: 0xFF, 0x12, 0x34, 0x56            ; error counter 7 (three tries), PSC 12 34 56
.dmem 43: 0, 0, 0

; ---------------------------------------------------------------- lane 0
main:   set coder, lsb
        watch RW, rsth
idle:   ev W note                   ; start condition
        rxclr                       ; (a failure may have left a partial byte)
        set yp, CMD
        setn rxn, 8
        rep 1, rxdone
        ev S smp io                 ; control byte
disp:   setn rxn, 8
        cmp 0x30
        br eq, rm
        cmp 0x34
        br eq, rp
        cmp 0x31
        br eq, rsec
        cmp 0x39
        br eq, usec
        br !eq, fail                ; COMPARE outside a verification, UPDATE MAIN, WRITE PROTECTION

rm:     crci                        ; READ MAIN MEMORY from address N
        set crcskip, 4
        set ctrl, crcen crcrx
        rep 1, rxdone
        ev S smp io
        br !crcok, fail             ; N >= 16: all FF, I/O stays released
        ptrx MEM                    ; 128 bits from N: the stored rest, then the FF tail
        setn txn, 128
        jmp outw
rp:     set xp, PROT                ; READ PROTECTION MEMORY: 32 bits
        setn txn, 32
outw:   ev W note                   ; stop condition; its pulse is pulse 0
outc:   rep 1, txdone
        ev DO symod io              ; F16: DO_k after the fall of pulse k
        ev DO rel io                ; the next fall releases I/O
        jmp idle

rsec:   set xp, ECB                 ; READ SECURITY MEMORY: error counter (3 bits), 5 zeros,
        setn txn, 3                 ; reference bytes (zeros while locked, 2.3.5)
        ev W note                   ; stop condition
        rep 1, txdone
        ev DO symod io
        ldi 0
        setn txn, 5
        rep 1, txdone
        ev DO symod io
        set xp, ZERO
        cmpc 0
        br !gt, rs1
        set xp, REF
rs1:    setn txn, 24
        jmp outc

usec:   rep 1, rxdone               ; UPDATE SECURITY MEMORY: address
        ev S smp io
        ptry ECB                    ; the new byte spills onto the error counter
        cmp 0
        br !eq, fail                ; reference bytes: not supported (limit)
        setn rxn, 7                 ; first 7 bits of the new byte: is it FF?
        rep 1, rxdone
        ev S smp io
        setn rxn, 1
        cmp 0xFE                    ; (rxsr was the address 0, so FF reads FE here)
        set x, 122                  ; m = 124 (2.3.3)
        cmpc 0
        br !gt, uslk
        br !eq, fail                ; verified: only an erase (FF) is supported (limit)
        ev S smp io
        jmp pstop
uslk:   br eq, fail                 ; locked: the counter may only lose bits (2.3.6): FF refused
        ev S smp io                 ; (other bit patterns are not checked: limit)
        ev W note                   ; stop condition
        ev DO drv0 io               ; F17: processing, m = 124
        rep 1, x
        ev DO drv0 io
        ev DO rel io
        capset 0
        set x, 3                    ; 2.4: COMPARE reference bytes 1, 2, 3
ver:    ev W note                   ; start condition
        set yp, CMD
        setn rxn, 8
        rep 1, rxdone
        ev S smp io
        cmp 0x33
        br !eq, disp                ; anything else ends the verification
        setn rxn, 8
        rep 1, rxdone
        ev S smp io                 ; reference byte number
        ptrx ECB                    ; reference byte round LOOP into the CRC, then the reader's
        setn txn, 8
        crci
        set ctrl, crcen crcrx
        setn rxn, 0
        rep 2, txdone
        ev K symod la
        ev SL smp la
        ev K rel la
        setn rxn, 8
        rep 1, rxdone
        ev S smp io
        br crcok, vok
        capset 2                    ; mismatch: no processing (2.7); stays locked
        ev W note                   ; stop condition
        jmp vnext
vok:    ev W note                   ; stop condition
        ev DO drv0 io               ; F10: m = 3: low after the fall of pulse 0,
        ev DO drv0 io               ; held at pulse 1,
        ev DO rel io                ; released after the fall of pulse 2
vnext:  djnz ver
        cmpc 0                      ; all three equal: verified
        capset 1
        br !gt, idle
        capset 0
        jmp idle

pstop:  ev W note                   ; stop condition
        ev DO drv0 io               ; F17: I/O low after the fall of pulse 0
        rep 1, x
        ev DO drv0 io               ; (held through pulses 1 .. m-2; x = m - 2)
        ev DO rel io                ; released after the fall of pulse m-1
        jmp idle
fail:   ev W note                   ; failure (2.7): I/O stays released; wait for the stop
        jmp idle

rsth:   ev K rel io                 ; RST rose (2.6 break, t19), or the reset clock pulse came
        ev SL smp clk
        br bit, atr
        ev DO rel io                ; (RST fall) break over, I/O stays released
        jmp idle
atr:    ev DO rel io                ; (the fall of the reset clock pulse, RST still high)
        set xp, MEM                 ; F2: RST high with one clock pulse: DO0 when RST falls
        setn txn, 32                ; (t13), DO1..DO31 after the CLK falls, release at pulse 32
        jmp outc












