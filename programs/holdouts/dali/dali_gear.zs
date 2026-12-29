; DALI control gear (hold-out #4, written after the isa-v1 freeze).
; One open-drain pin uio0 = the bus at logic level (1 = idle/high): read for receive, pulled
; low for transmit (through the interface's opto/transistor stages).
; uio7 is a scratch loopback pin (leave it unconnected): data memory has no copy instruction,
; so a byte is copied by sending it out on uio7 and sampling it back.
; 1200 bit/s bi-phase: half bit TE = 416.67 us; a 1 is low->high at mid-bit, a 0 high->low.
; Forward frame: start bit 1, address byte, data byte, MSB first, then >= 2 bits idle.
; Backward frame: start bit 1, 8 data bits MSB first.
;
; Decoding without durations in code: after each sample, a note W waits 0.9 TE (the bit
; boundary edge, if any, is over), then WATCH RXE races a timeout note TO: an edge first is the
; next mid-bit edge (sample 0.5 TE after it); the timeout first means the line stayed quiet,
; i.e. the stop condition. TO is a slow class, so it also anchors the settling window of the
; backward frame and the send-twice window, which are longer than a 16-bit age can span.
;
; State: actual level dmem[80], MAX dmem[81], MIN dmem[82], DTR dmem[72]; query answers are
; dmem[64 + n] for 0x9n and dmem[80 + n] for 0xAn (so the state bytes answer their queries).
; capr = 5 lamp on / 1 lamp off; the gt flag = "first STORE DTR AS MAX seen" (send twice).
.param ADDR = 0                          ; short address 0..63
.param TSMIN = 5.5ms                     ; settling time forward -> backward frame, minimum (DALI-2)
.param TSMAX = 10.5ms                    ; ... maximum
.param TWICE = 100ms                     ; send-twice window, start to start
.pin bus = uio0
.pin lb = uio7
.idle bus=z lb=0
.equ TE = 416.6667us
.detect RXF pin=bus edge=fall
.detect RXE pin=bus edge=any
.class N0  note lane=0
.class W   note lane=0
.class TO  note lane=0 slow
.class TP  note lane=0
.class Q   note lane=0
.class S   smp  lane=0
.class TXI out  lane=0
.class B0  out  lane=0
.class B   out  lane=0
.class C   out  lane=0
.class CS  smp  lane=0
.row BHALF: B  band ref=prev lo=TE hi=TE                  ; IEC 62386-101: backward frame half bit TE
.row BSET:  B0 band ref=TO lo=$TSMIN-2*TE hi=$TSMAX-2*TE  ; IEC 62386-101 (DALI-2): settling time forward -> backward frame; TO is 2 TE after the frame end
.row START: N0 band ref=RXF lo=0 cond=RXF since=prev mode=need ; a falling edge on an idle bus starts a frame
.row WIN:   W  band ref=prev:smp lo=0.9*TE                ; past the bit boundary (receiver half-bit tolerance)
.row TOUT:  TO band ref=prev lo=1.6*TE                    ; no mid-bit edge in time: stop condition
.row SMP:   S  band ref=RXE lo=0.5*TE cond=RXE since=prev mode=need ; second half of the bit: 0.5 TE after the mid-bit edge
.row QUIET: Q  band ref=RXE lo=2.5*TE last                ; skip a frame: wait for 2.5 TE without an edge
.row TWIN:  TP band ref=TO lo=$TWICE-34*TE-2*TE           ; IEC 62386-102: second copy of a send-twice command within 100 ms (frame start to start)
.row LOOP:  CS band ref=prev:out lo=0                     ; loopback copy: sample the scratch pin once our own edge is visible
.lane 0 start=main
.dmem 64: 0x00, 0xFF, 0x00, 0xFF, 0x00, 0x00, 0x00, 0x01, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00
.dmem 80: 0xFE, 0xFE, 0x01, 0xFE, 0xFE, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00

main:   ev TXI rel bus
        capset 5                         ; power on: level 254, lamp on
rx:     unwatch
        ev N0 note
        set yp, 93                       ; address byte -> dmem[93], data byte -> dmem[94]
        watch RXE, m0
        ev TO note
        jmp rx                           ; no mid-bit edge: a glitch, not a frame
m0:     unwatch
        ev S smp bus
        br !bit, skip                    ; start bit must be 1
        setn rxn, 8
sa:     ev W note
        watch RXE, ma
        ev TO note
        jmp rx                           ; frame ended early: ignore it
ma:     unwatch
        ev S smp bus
        br !rxdone, sa
        set x, 1                         ; x = frame kind: 1 command, 2 DAPC, 3 DTR
        cmp ($ADDR*2)+1
        br eq, seg2
        cmp 0xFF
        br eq, seg2
        set x, 2
        cmp $ADDR*2
        br eq, seg2
        cmp 0xFE
        br eq, seg2
        set x, 3
        cmp 0xA3                         ; special command: data -> DTR
        br eq, seg2
        jmp skip                         ; not addressed to us
seg2:   setn rxn, 8
sb:     ev W note
        watch RXE, mb
        ev TO note
        jmp rx
mb:     unwatch
        ev S smp bus
        br !rxdone, sb
        ev W note
        watch RXE, skip                  ; a 17th bit: not a 16-bit frame
        ev TO note                       ; stop condition: a valid 16-bit frame
        unwatch
        djnz nc
        cmp 0x2A                         ; STORE DTR AS MAX (send twice)
        br eq, store
        flagclr                          ; any other frame cancels a pending first copy
        cmp 0x00
        br eq, off
        cmp 0x05
        br eq, rmax
        cmp 0x06
        br eq, rmin
        cmp 0x93
        br eq, lamp
        cmp 0x91
        br eq, q9
        cmp 0x98
        br eq, q9
        cmp 0xA0
        br eq, qa
        cmp 0xA1
        br eq, qa
        cmp 0xA2
        br eq, qa
        jmp rx                           ; anything else: no answer
nc:     flagclr
        djnz dtr
        cmp 0xFF                         ; DAPC: 0xFF = MASK, no change
        br eq, rx
        capset 5
        cmp 0x00
        br !eq, dap
        capset 1                         ; DAPC 0: lamp off
dap:    set xp, 94
        set yp, 80
        jmp copy
dtr:    set xp, 94
        set yp, 72
        jmp copy
store:  br gt, st2
        cmpc 0                           ; gt := 1 (capr is never 0): first copy seen
        watch RXF, rx                    ; next frame inside the window keeps the flag
        ev TP note
        flagclr                          ; window over
        jmp rx
st2:    flagclr                          ; second copy: MAX := DTR
        set xp, 72
        set yp, 81
        jmp copy
off:    capset 1
        rxclr
        set yp, 80
        strx                             ; level := 0
        jmp rx
rmax:   capset 5
        set xp, 81
        set yp, 80
        jmp copy
rmin:   capset 5
        set xp, 82
        set yp, 80
copy:   set coder, msb
        setn txn, 8
        setn rxn, 8
        rep 2, rxdone
        ev C sym lb
        ev CS smp lb
        jmp rx
lamp:   cmpc 1                           ; QUERY LAMP POWER ON: answer YES only if on, else silence
        br !gt, rx
q9:     ptrx 64
        jmp reply
qa:     ptrx 80
reply:  set coder, manch                 ; MSB first; Manchester on transmit (bit 1 = low, high)
        setn txn, 8
        ev B0 drv0 bus                   ; start bit, first half
        ev B rel bus                     ; start bit, second half
        rep 1, txdone
        ev B symod bus
        ev B rel bus                     ; back to idle after the last half bit
        jmp rx
skip:   watch RXE, skip                  ; every edge restarts the quiet wait
        ev Q note
        jmp rx
