; PS/2 keyboard, device role (hold-out #24, written after the isa-v1 freeze).
; Sources: IBM "Personal System/2 Hardware Interface Technical Reference - Common Interfaces"
; 84F9735 (1990/91) [HITR90]: figures 7-9 (frames, timing T1-T9), "Keyboards" (commands from
; and to the system, Read ID); IBM PS/2 Hardware Interface Technical Reference (1988) [HITR88]:
; keyboard "Clock and Data Signals" (inhibit, request-to-send, framing errors).
; CLK uio0, DATA uio1: open collector (drive low or release; external pull-ups).
; Scratch pins, leave unconnected: uio2 (aw: an option byte is due), uio3 (f0: it is for F0),
; uio5 (zr, held 0), uio6 (lb, loopback).
; Frames: start 0, D0..D7 LSB first, odd parity (a 1-bit CRC, init 1), stop 1.
; Device clock: 40 us low, 40 us high (T3/T4 and T7/T8 30-50 us).
; Golden replies (figure 1): EE -> EE; F2 -> FA AB 83; FE -> the last non-FE output again;
; FF -> FA, then AA 400 ms later; ED/F3/F0 -> FA and an option byte -> FA (F0 00 -> FA + the
; scan set number); EF, F1, any byte below ED, parity or framing error -> FE; others -> FA.
.pin clk = uio0
.pin dat = uio1
.pin aw = uio2
.pin f0 = uio3
.pin zr = uio5
.pin lb = uio6
.idle clk=z dat=z aw=0 f0=0 zr=0 lb=0
.equ RXB = 80               ; last host byte (spilled here)
.equ LAST = 84              ; last output byte that was not FE (spilled here by the read-back)
.equ JUNK = 86
.equ SET = 89               ; scan set number (90: scratch for stc's high byte)
.equ OUT = 91               ; 91 FA, 92 AB, 93 83 (Read ID), 94 EE, 95 FE
.dmem 88: 0xAA, 2, 0, 0xFA, 0xAB, 0x83, 0xEE, 0xFE
.crc 0 poly=1 width=1 init=ones residue=1            ; odd parity (receive: data, parity and stop 1 leave 1)
.detect RTS pin=clk edge=rise qual=dat:0               ; [HITR90] sending step 2: clock released, data low
.detect RTS pin=dat edge=fall qual=clk:1
.class W  note lane=0
.class KF out  lane=0
.class KR out  lane=0
.class SM smp  lane=0
.class LC out  lane=0
.class C  smp  lane=0
.class TD out  lane=0
.class TS smp  lane=0
.class TC smp  lane=0
.class P  out  lane=0
.class Z  note lane=0
.class SL note lane=0 slow
.class BW note lane=0
.class TF out  lane=0
.row KR:   KR band ref=prev:out lo=40us                   ; fig. 8/9 T3, T7: clock low 40 us
.row SM:   SM band ref=prev:out lo=15us                   ; fig. 9 T9: sample 5-25 us after the rising edge
.row KF:   KF band ref=prev:smp lo=25us                   ; fig. 9 T8: clock high 40 us (and 25 us after RTS)
.row LC:   LC band ref=prev:smp lo=5us                    ; fig. 9: line-control bit after the stop bit is read
.row TD:   TD band ref=prev:smp lo=18us                   ; fig. 8 T2: data changes 20 us after the rising edge
.row TS:   TS band ref=prev:out lo=2us                    ; read our own data bit back
.row TF:   TF band ref=prev lo=16us                       ; fig. 8 T1: falling edge 18 us after the data change
.row TC:   TC band ref=prev:out lo=2us                    ; [HITR90] receiving step 3: clock still high? else aborted
.row W:    W  band ref=RTS lo=0 cond=RTS since=prev mode=need  ; [HITR90] sending steps 1-2
.row BAT:  BW band ref=SL lo=400ms                        ; Power-On Routine: AA 300-500 ms after the ACK
.row FST:  P  band ref=prev lo=0
.row FSC:  C  band ref=prev lo=0
.lane 0 start=init

init:   set coder, lsb
idle:   ev W note                        ; wait for a request-to-send
; ---- receive a host byte: 11 device clocks ([HITR90] "System Sending Data", fig. 9)
hrx:    unwatch
        set ctrl, crcen crcrx
        crci
        rxclr
        set yp, RXB
        setn rxn, 8
        set x, 10
        rep 3, x
        ev KF drv0 clk
        ev KR rel clk
        ev SM smp dat                    ; D0..D7, parity, stop: CRC = 1 when parity odd and stop 1
        br bit, lc
        crci                             ; framing error ([HITR88] Data Input): CRC := 1, and the loop's
                                         ; final 1 makes it 0, never the residue, whatever the parity
fl:     ev KF drv0 clk                   ; clock on until data is high
        ev KR rel clk
        ev SM smp dat
        br !bit, fl
lc:     ev LC drv0 dat                   ; line-control bit
        ev KF drv0 clk
        ev KR rel clk
        ev TD rel dat                    ; released 18 us after the 11th rising edge
; ---- command layer (figure 1)
chk:    br !crcok, fe                    ; parity error, framing error or both -> Resend
        cmp 0xEE
        br eq, echo
        cmp 0xF2
        br eq, rid
        cmp 0xFE
        br eq, rsnd
        cmp 0xFF
        br eq, rst
        cmp 0xED
        br eq, opt8
        cmp 0xF3
        br eq, opt8
        cmp 0xF0
        br eq, optf
        cmp 0xEF
        br eq, fe
        cmp 0xF1
        br eq, fe
        setn rxn, 4
        rep 1, rxdone
        ev C smp zr                      ; rxsr := high nibble
        cmp 0x0F
        br eq, fa                        ; F4..FD -> ACK
        ev C smp aw                      ; below ED: an option byte?
        br !bit, fe
        ev C smp f0
        br !bit, fa                      ; ED / F3 option -> ACK
        set xp, RXB                      ; F0 option: the byte again, through lb
        setn txn, 8
        setn rxn, 8
        set yp, JUNK
        rep 2, txdone
        ev TF sym lb
        ev TS smp lb
        cmp 0
        br eq, f0q
        set yp, SET                      ; select scan set n
        strx
        jmp fa
f0q:    set xp, OUT                      ; F0 00: ACK, then the scan set number
        watch Z, f0r
        jmp tx
f0r:    set xp, SET
        jmp tx1
echo:   set xp, OUT+3
        jmp tx1
rsnd:   set xp, LAST
        jmp tx1
rid:    set xp, OUT                      ; Read ID: FA AB 83 (low byte first)
        watch Z, rid2
        jmp tx
rid2:   watch Z, tx1                     ; third byte, then idle
        jmp tx
rst:    set xp, OUT                      ; Reset: ACK, then the completion code
        watch Z, rs2
        jmp tx
rs2:    set yp, SET
        capset 2                         ; scan set 2
        stc
        watch RTS, hrx                   ; a host byte cancels it
        ev SL note
        ev BW note                       ; 400 ms
        set xp, 88
        jmp tx1
optf:   ev P drv1 f0
        jmp oc
opt8:   ev P drv0 f0
oc:     set xp, OUT
        watch Z, oc2
        jmp tx
oc2:    ev P drv1 aw                     ; the next byte may be the option
        jmp idle
fe:     set xp, OUT+4                    ; Resend: not remembered as an output
        set yp, JUNK
        watch Z, idle
        jmp tx2
fa:     set xp, OUT
tx1:    watch Z, idle
; ---- send the byte at dmem[xp] ([HITR90] "System Receiving Data", fig. 8); returns with Z
tx:     set yp, LAST
tx2:    ev P drv0 aw                     ; any reply ends an option wait (f0 matters only with aw)
txw:    ev C smp clk                     ; inhibited: wait for the clock
        br !bit, txw
        ev C smp dat
        br !bit, hrx                     ; request-to-send: receive (this reply is dropped)
        set ctrl, crcen append
        crci
        rxclr                            ; rxn stays 0: the clock check must not shift
        setn txn, 8
        set x, 11
        ev TD drv0 dat                   ; start bit
        jmp tf
tb:     ev TD symod dat                  ; D0..D7, parity, stop (released)
        ev TS smp dat                    ; read back: the byte spills to yp (LAST)
tf:     ev TF drv0 clk                   ; T1 18 us after the data change
        ev KR rel clk
        djnz ck
        ev Z note                        ; 11 clocks: done (the host may inhibit now, fig. 8 T5)
ck:     ev TC smp clk
        br !bit, abort                   ; host holds the clock: transmission terminated
        setn rxn, 1
        jmp tb
abort:  ev P rel dat
        jmp idle
