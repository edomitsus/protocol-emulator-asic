; STM8 SWIM host: entry sequence, then ROTF (read on the fly) of $N bytes from address $AE:$AH:$AL,
; low speed. Hold-out #27 (docs/holdouts.md), written after the isa-v1 freeze, firmware only.
; Spec: ST UM0470 "STM8 SWIM communication protocol and debug module" DocID14024 Rev 4:
; 3.2 / figures 4-5 entry sequence and synchronization frame; 3.3 bit format (low speed: 22 SWIM
; clocks per bit, 1 = 2 low + 20 high, 0 = 20 low + 2 high); 3.4 / figures 8-9 frames (host
; packet = header 0, bits, parity, ack from the target; target data = header 1, b7..b0, parity,
; ack from the host; a NACKed packet or byte is sent again); 3.5 ROTF; 3.9 table 3 timing.
;
; Pin: SWIM = uio0, open drain (pull-up on the board). TC = the target's SWIM clock period, a time
; or chip cycles (default 125ns = 8 MHz HSI/2 after reset, 3.2 step 8): the host does not measure the
; synchronization frame (no arithmetic), so a target with a different HSI needs -D TC=.
; The parity bit is the CRC unit as x + 1 (width 1), appended after the data bits on transmit and
; checked on receive (the header is sampled before the CRC is switched on). Every host bit starts
; 23 TC after the last falling edge of the line, whoever made it (row DF), so the host never starts
; a bit inside one of the target's (table 3: inter-bit time > 0).
; Received bytes go to dmem from 16 as [byte, status, 0]: status 1 = parity good (ACKed), 0 =
; parity bad (NACKed: the target sends the same byte again in the next record).
.param TC = 125ns                   ; 8 MHz SWIM clock (was 5 cycles, written for 40 MHz; 3.75 cycles at 30 MHz)
.param N = 4
.param AE = 0x00                    ; address @E @H @L (24 bit, 3.5)
.param AH = 0x48
.param AL = 0x00
.pin swim = uio0
.idle swim=z
.dmem 0: 0x00, 0xFF, 0x20, $N, $AE, $AH, $AL
; 0-1: entry pulse pattern (4 slow, 4 fast); 2: ROTF = 001 (top 3 bits); 3-6: N, @E, @H, @L
.equ RXB = 16
.crc 0 poly=0x1 width=1 init=zeros residue=0   ; parity (x + 1)

.detect FALL pin=swim edge=fall
.detect RISE pin=swim edge=rise
.class D      out lane=0            ; a bit starts: pull low
.class R0/R1  out lane=0            ; release after 20 TC (0) or 2 TC (1)
.class E16    out lane=0            ; entry: release after 16 us
.class Z0/Z1  out lane=0            ; entry: pull low after 500 us (1 kHz) / 250 us (2 kHz) high
.class Y0/Y1  out lane=0            ; entry: release after 500 / 250 us low
.class SF     note lane=0           ; synchronization frame starts
.class SR     note lane=0           ; ... and ends
.class A      smp lane=0            ; a target bit, 9 TC after its falling edge

.row DF:   D    band ref=FALL lo=23*$TC last                      ; 3.3: a bit is 22 SWIM clocks; table 3: inter-bit time > 0
.row DR:   D    band ref=RISE lo=0.3us last                         ; 3.2 step 5: line high >= 300 ns before communication
.row R0L:  R0   band ref=PREV lo=20*$TC                             ; 3.3 / table 3: low speed 0 = 20 clocks low
.row R1L:  R1   band ref=PREV lo=2*$TC                              ; 3.3 / table 3: low speed 1 = 2 clocks low
.row E16L: E16  band ref=PREV lo=16us                               ; 3.2: SWIM pin low 16 us
.row Z0L:  Z0   band ref=PREV lo=500us                              ; 3.2: four pulses at 1 kHz
.row Z1L:  Z1   band ref=PREV lo=250us                              ; 3.2: four pulses at 2 kHz
.row Y0L:  Y0   band ref=PREV lo=500us                              ; (same)
.row Y1L:  Y1   band ref=PREV lo=250us                              ; (same)
.row SFB:  SF   band ref=FALL lo=0 cond=FALL since=prev mode=need   ; 3.2: the target answers with 128 clocks low
.row SRB:  SR   band ref=RISE lo=0 cond=RISE since=prev mode=need   ; (its end)
.row AB:   A    band ref=FALL lo=9*$TC cond=FALL since=prev mode=need  ; 3.3: decoded 1 if <= 8 low samples, 0 if >= 9
.lane 0 start=main

main:   set coder, msb
        set yp, RXB
        set ctrl, none
        set xp, 0
        setn txn, 16
        ev D drv0 swim              ; 3.2 entry: low 16 us
        ev E16 rel swim
        rep 2, txdone
        ev Z0 drv0 swim x           ; 4 x 1 kHz then 4 x 2 kHz, ending high
        ev Y0 rel swim x
        ev SF note
        ev SR note                  ; synchronization frame over: low speed
cmd:    set xp, 2                   ; ROTF
        crci
        set ctrl, crcen append      ; parity = XOR of the data bits (CRC x+1, appended)
        setn txn, 3
        ev D drv0 swim              ; header 0
        ev R0 rel swim
        rep 2, txdone
        ev D drv0 swim
        ev R0 rel swim x            ; data bits, then the parity bit
        set ctrl, none
        ev A smp swim               ; the target's ack (1) / nack (0)
        br !bit, cmd              ; nack: the same packet again (3.4)
pn:     set xp, 3                   ; N
        crci
        set ctrl, crcen append      ; parity = XOR of the data bits (CRC x+1, appended)
        setn txn, 8
        ev D drv0 swim              ; header 0
        ev R0 rel swim
        rep 2, txdone
        ev D drv0 swim
        ev R0 rel swim x            ; data bits, then the parity bit
        set ctrl, none
        ev A smp swim               ; the target's ack (1) / nack (0)
        br !bit, pn              ; nack: the same packet again (3.4)
pe:     set xp, 4                   ; @E
        crci
        set ctrl, crcen append      ; parity = XOR of the data bits (CRC x+1, appended)
        setn txn, 8
        ev D drv0 swim              ; header 0
        ev R0 rel swim
        rep 2, txdone
        ev D drv0 swim
        ev R0 rel swim x            ; data bits, then the parity bit
        set ctrl, none
        ev A smp swim               ; the target's ack (1) / nack (0)
        br !bit, pe              ; nack: the same packet again (3.4)
ph:     set xp, 5                   ; @H
        crci
        set ctrl, crcen append      ; parity = XOR of the data bits (CRC x+1, appended)
        setn txn, 8
        ev D drv0 swim              ; header 0
        ev R0 rel swim
        rep 2, txdone
        ev D drv0 swim
        ev R0 rel swim x            ; data bits, then the parity bit
        set ctrl, none
        ev A smp swim               ; the target's ack (1) / nack (0)
        br !bit, ph              ; nack: the same packet again (3.4)
pl:     set xp, 6                   ; @L
        crci
        set ctrl, crcen append      ; parity = XOR of the data bits (CRC x+1, appended)
        setn txn, 8
        ev D drv0 swim              ; header 0
        ev R0 rel swim
        rep 2, txdone
        ev D drv0 swim
        ev R0 rel swim x            ; data bits, then the parity bit
        set ctrl, none
        ev A smp swim               ; the target's ack (1) / nack (0)
        br !bit, pl              ; nack: the same packet again (3.4)
        set x, $N
byte:   crci
        ev A smp swim               ; header (1)
        set ctrl, crcen crcrx
        setn rxn, 8
        rep 1, rxdone
        ev A smp swim               ; b7..b0 (spilled)
        ev A smp swim               ; parity (into the CRC only)
        set ctrl, none
        capset 1
        br crcok, ack
        capset 0
        stc
        ev D drv0 swim              ; NACK: the target resends the byte
        ev R0 rel swim
        jmp byte
ack:    stc
        ev D drv0 swim              ; ACK
        ev R1 rel swim
        djnz byte
        irq 1                       ; ROTF complete
        halt
