; HDMI-CEC follower, chip on one open-drain line. Hold-out #13 (docs/holdouts.md), written
; after the isa-v1 freeze, firmware only.
; Spec: ST RM0041 Rev 6 chapter 24 (HDMI-CEC 1.3a controller): 24.3.2 frame (start bit, blocks
; of 8 data bits MSB first + EOM + ACK, header = initiator / destination), figure 271 bit
; timing, figure 272 follower ACK, table 137 receiver windows; ST AN4066 (same figures).
;
; Pin: CEC = uio0 (open drain, 27 kOhm pull-up on the board). Parameter ADDR = own logical
; address (0-14).
; Lane 1 finds start bits: a low still there 2.0 ms after its falling edge (longer than any data
; bit, table 137), and raises the note STB. Lane 0 WATCHes STB, so every start bit restarts frame
; reception (a frame cut short, an error bit, a retransmission). Each bit is sampled 1.05 ms after
; its falling edge, between the latest 1 (0.8 ms) and the earliest 0 (1.3 ms).
; "Is the header for me?": the header's destination bits go through the CRC unit configured as
; a 4-bit shift register (x^4 + 1, crcskip 4): crcok means destination = ADDR (residue). The
; answer is kept in capr and every block's ACK bit is pulled low (a 0, 1.5 ms) when it is set.
; Broadcast frames are taken but not ACKed (accepting a broadcast = leaving ACK high).
; Received blocks go to dmem from 0: the data byte, then EOM sampled eight times (00 / FF), so the
; host can split frames (aud-style decoding in tests/holdouts/test_cec.py).
.param ADDR = 4
.pin cec = uio0
.idle cec=z
.equ ACK0 = 1.5ms
.crc 0 poly=0x1 width=4 init=zeros residue=$ADDR

.detect FALL pin=cec edge=fall
.class S    smp lane=0              ; a bit, 1.05 ms after its falling edge
.class SE   smp lane=0              ; EOM read again (7 more times)
.class AK   out lane=0              ; ACK: pull low after the initiator's falling edge
.class AR   out lane=0              ; ACK released: a 0 is 1.5 ms low
.class WA   note lane=0             ; ACK slot of a block not for us
.class IW   note lane=0             ; idle
.class W1   note lane=1             ; a falling edge
.class M1   note lane=1             ; 1.6 ms later
.class L1   smp lane=1              ; 2.0 ms after the edge: still low = start bit
.class STB  note lane=1             ; start bit seen

.row SB:   S   band ref=FALL lo=1.05ms cond=FALL since=prev mode=need  ; RM0041 24.3.3 / table 137: sample between 1 (<= 0.8 ms) and 0 (>= 1.3 ms) low times
.row SEB:  SE  band ref=FALL lo=1.05ms last                               ; (same bit)
.row AKB:  AK  band ref=FALL lo=0 cond=FALL since=prev mode=need       ; fig. 272: follower ACK starts after the initiator's falling edge
.row AKM:  AK  band ref=FALL hi=0.3ms cond=FALL since=prev mode=if     ; fig. 272: ... at most 0.35 ms after it
.row ARL:  AR  band ref=FALL lo=ACK0 last                                 ; fig. 271: a 0 is low 1.5 ms (1.3-1.7)
.row WAB:  WA  band ref=FALL lo=0 cond=FALL since=prev mode=need       ; the ACK slot's falling edge
.row IWB:  IW  band ref=STB lo=0 cond=STB since=prev mode=need        ; (idle until a start bit)
.row W1B:  W1  band ref=FALL lo=0 cond=FALL since=prev mode=need       ; (lane 1) each falling edge
.row M1B:  M1  band ref=FALL lo=1.6ms last                                ; (chained: a row spans at most 1.6 ms)
.row L1B:  L1  band ref=M1 lo=0.4ms                                    ; table 137: data bits are low at most 1.7 ms, start bits 3.5-3.9 ms
.lane 0 start=main
.lane 1 start=l1

main:   set coder, msb
        set yp, 0
        watch STB, frame
idle:   ev IW note                  ; parked until a start bit (the WATCH diverts)
frame:  ev WA note                   ; (the start bit's falling edge: not a data bit)
        capset 0
        crci                        ; header: destination bits into the CRC
        set crcskip, 4
        set ctrl, crcen crcrx
        setn rxn, 8
        rep 1, rxdone
        ev S smp cec
        set ctrl, none
        br !crcok, blk1
        capset 1                    ; for us: ACK every block
        jmp blk1
blk:    setn rxn, 8
        rep 1, rxdone
        ev S smp cec                ; data byte
blk1:   setn rxn, 8
        ev S smp cec                ; EOM
        rep 1, rxdone
        ev SE smp cec
        cmpc 0
        br !gt, noack
        ev AK drv0 cec              ; ACK = 0
        ev AR rel cec
        br !bit, blk
        jmp idle                    ; EOM = 1: frame done
noack:  ev WA note
        br !bit, blk
        jmp idle

l1:     set coder, msb
w:      ev W1 note
        ev M1 note
        ev L1 smp cec
        br bit, w
        ev STB note
        jmp w
