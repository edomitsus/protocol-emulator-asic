; PJDL (PJON Padded Jittering Data Link) v5.0 node, receiving side: decodes frames, checks the
; PJON v4.0 header CRC8 and end CRC8, and answers a frame addressed to it that requests an
; acknowledgement with a synchronous response (extra sync pad + ACK 6) inside the latency.
; Hold-out #5 (docs/holdouts.md), written after the isa-v1 freeze, firmware only.
; Spec: PJDL specification v5.0 (modes table, tolerance table, byte = sync pad + 8 bits LSB
; first, frame = 3 sync pads + bytes, synchronous response), PJON protocol specification v4.0
; (local-mode packet: id, header, length, CRC8(id, header, length), data, CRC8; header bit 2
; ACK requested; id 0 broadcast; CRC8 polynomial 0x97 in Koopman notation).
;
; Bus: one wire on uio0, idles low (pull-down), driven high and low by the transmitter.
; Receive timing: every byte is timed from the falling edge that ends its sync pad (rows PW, S1,
; S): PJDL receivers resynchronise only on pads. CRC8: PJON computes it MSB first per byte, but
; bytes travel LSB first, so the receive-fed CRC cannot be used. Instead the lane "transmits"
; each byte it has just stored, MSB first, through the X flag of a 'rel' on the bus it is not
; driving (no pin change; X consumes one transmit bit), with the CRC fed from transmit: a
; silent CRC pass.
; dmem[0..14]: the received frame. irq 1 = frame for us, ACK sent; 2 = frame ok, no ACK due
; (other id, broadcast or ACK bit clear); 4 = CRC error (no ACK).
; Limits: one mode per image (-D D= PAD= LAT=, default mode 1); frames up to 15 bytes (CRC8; longer frames use
; CRC32, which needs more than a 4-bit length); no shared-mode / extended-length headers;
; no pad-length validation on receive (a frame is recognised by its pad falling edges).
.param ID = 0x2B
.param D = 44us                         ; PJDL modes table, mode 1 (mode 2: 40, 3: 28, 4: 26 us)
.param PAD = 110us                      ; mode 1 (92, 70, 65 us)
.param LAT = 13us                       ; mode 1 (10, 8, 5 us)
.pin bus = uio0
.idle bus=z
.equ D = $D
.equ PAD = $PAD
.equ LAT = $LAT
.equ IDL = PAD + 8*D                    ; > the longest constant level inside a frame (9 low or 8 high data bits + pad), < PAD + 9*D + LAT

.detect FALL pin=bus edge=fall
.detect RISE pin=bus edge=rise
.class IDLE note lane=0                 ; bus quiet: the next rising edge starts a frame
.class PW   note lane=0                 ; end of a sync pad seen (falling edge)
.class S1   smp lane=0                  ; first data bit of a byte
.class S    smp lane=0                  ; following data bits
.class Z/Z1 out lane=0                  ; silent CRC bit: 'rel' of a line we do not drive, X takes the bit
.class AR   out lane=0                  ; response: first rising edge
.class TPAD out lane=0                  ; end of a sync pad we send
.class TD   out lane=0                  ; one data bit after our previous edge

.row ARMAX: AR  band ref=FALL hi=LAT cond=FALL since=prev mode=if      ; PJDL sync response: answer within the latency after the keep-busy fall
.row ARGO:  AR  band ref=FALL lo=LAT/2 cond=FALL since=prev mode=need  ; PJDL sync response: sync on that falling edge; half the latency keeps a readable low gap (spec bounds only the maximum)
.row QUIETF: IDLE band ref=FALL lo=IDL last                            ; PJDL: medium idle (one byte + latency) is longer than any constant level inside a frame
.row QUIETR: IDLE band ref=RISE lo=IDL last                            ; (no edge at all for IDL: the bus is idle low)
.row PADF:  PW  band ref=FALL lo=0   cond=FALL since=prev mode=need    ; PJDL: a byte is timed from the end of its sync pad
.row BIT0:  S1  band ref=PW   lo=1.5*D                                 ; PJDL: pad low data bit, then bit 0: sample its centre
.row BITN:  S   band ref=prev lo=D                                     ; PJDL: next data bit (no resync inside a byte)
.row TPADR: TPAD band ref=prev lo=PAD                                  ; PJDL modes table: sync pad high time
.row TDR:   TD  band ref=prev lo=D                                     ; PJDL modes table: data bit time
.crc 0 poly=0x2F width=8 residue=0                                     ; PJON CRC8, Koopman 0x97 = x^8+x^5+x^3+x^2+x+1
.lane 0 start=main

main:   set ctrl, crcen             ; CRC fed from (silent) transmit
frame:  ev IDLE note
        crci
        set yp, 0
        set xp, 0
        ev PW note                  ; three initialiser pads ...
        ev PW note
        ev PW note
; byte 0: id
        ev PW note
        set coder, lsb
        setn rxn, 8
        ev S1 smp bus
        rep 1, rxdone
        ev S smp bus
        capset 0                    ; capr = "ACK due" flag
        cmp $ID
        br !eq b0n
        capset 1
b0n:    set coder, msb
        setn txn, 8
        rep 1, txdone
        ev Z rel bus x
; byte 1: header (bit 2 = ACK requested)
        ev PW note
        set coder, lsb
        setn rxn, 8
        ev S1 smp bus
        ev S smp bus
        ev S smp bus                ; header bit 2
        br bit b1a
        capset 0
b1a:    rep 1, rxdone
        ev S smp bus
        set coder, msb
        setn txn, 8
        rep 1, txdone
        ev Z rel bus x
; byte 2: length
        ev PW note
        set coder, lsb
        setn rxn, 8
        ev S1 smp bus
        rep 1, rxdone
        ev S smp bus
        movx                        ; x = length; 4 bytes are id..header CRC
        djnz l1
l1:     djnz l2
l2:     djnz l3
l3:     djnz l4
l4:     set coder, msb
        setn txn, 8
        rep 1, txdone
        ev Z rel bus x
; byte 3: header CRC8 over id, header, length
        ev PW note
        set coder, lsb
        setn rxn, 8
        ev S1 smp bus
        rep 1, rxdone
        ev S smp bus
        set coder, msb
        setn txn, 8
        rep 1, txdone
        ev Z rel bus x
        br !crcok bad
; bytes 4 .. length-1: data, end CRC8 (the register is 0 after a good header CRC)
body:   ev PW note
        set coder, lsb
        setn rxn, 8
        ev S1 smp bus
        rep 1, rxdone
        ev S smp bus
        set coder, msb
        setn txn, 8
        rep 1, txdone
        ev Z rel bus x
        djnz body
        br !crcok bad
        cmpc 0
        br !gt noack
; synchronous response: extra sync pad + byte 6 (its own sync pad, low bit, 8 bits LSB first)
        set coder, lsb
        ev AR drv1 bus              ; within the latency after the keep-busy falling edge
        ev TPAD drv0 bus
        ev TD drv1 bus
        ev TPAD drv0 bus
        ldi 6
        setn txn, 8
        rep 1, txdone
        ev TD sym bus
        ev TD rel bus               ; end of bit 7: back to idle (pull-down)
        irq 1
        jmp frame
noack:  irq 2
        jmp frame
bad:    irq 4
        jmp frame
