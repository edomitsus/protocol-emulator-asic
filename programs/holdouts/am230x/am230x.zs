; Aosong AM2302 / AM230x ("DHT22") single-bus sensor host: a reading every 2 s.
; Hold-out #29 (docs/holdouts.md), written after the isa-v1 freeze, firmware only.
; Spec: Aosong AM2302 product manual v1.1: 7.1-7.2 single bus (open drain, idle high, the host
; releases the line when not sending), 7.1 note 3 / 7.4 reads >= 2 s apart and 2 s after
; power-up, 7.3 / table 5 frame (start, response, 40 bits MSB first: RH hi, RH lo, T hi, T lo,
; check byte), table 6 timing, figure 6.
;
; Pin: SDA = uio0, open drain (pull-up on the board).
; Each read: a 1 ms start low, release; the response low (Trel) is waited for; then every bit is
; decoded by ONE sample 49 us after its rising edge: a 0 is high 22-30 us (so the line is already
; in the next bit's 48-55 us low), a 1 is high 68-75 us (still high). The response's own high
; part comes first and is read and dropped. The 40 bits spill to dmem 0-4 (the latest reading,
; raw), then a status at 5: 1 = answered, 0 = no answer within 8 ms (lane 1 times every read; a
; WATCH ends a read that is not answered).
; The 2 s interval: a slow note class W (256-cycle units) chained 5 times at GAP = 410 ms.
; The check byte (sum of the four bytes) is NOT verified on chip: there is no adder on received
; data. The host discards a reading whose dmem[4] is not the sum of dmem[0..3].
.param GAP = 410ms
.pin sda = uio0
.idle sda=z

.detect FALL pin=sda edge=fall
.detect RISE pin=sda edge=rise
.class ST  out lane=0               ; start: pull low
.class SE  out lane=0               ; start end: release
.class F1  note lane=0              ; the sensor's response low
.class S   smp lane=0               ; a bit, 49 us after its rising edge
.class TA  note lane=1 slow         ; (timeout lane) a start ended
.class TO  note lane=1              ; 8 ms later
.class W   note lane=0 slow         ; one link of the 2 s wait

.row WB:   W   band ref=W lo=$GAP                                      ; 7.1 note 3 / 7.4: >= 2 s between reads and after power-up (5 links)
.row SEL:  SE  band ref=PREV lo=1ms                                    ; table 6: Tbe host start low 0.8 / 1 / 20 ms
.row F1B:  F1  band ref=FALL lo=0 cond=FALL since=prev mode=need       ; table 6 / fig. 6: response low after Tgo
.row SB:   S   band ref=RISE lo=49us cond=RISE since=prev mode=need    ; table 6: TH0 <= 30 us, TH1 >= 68 us; TLOW >= 48 us
.row TAB:  TA  band ref=SE lo=0 cond=SE since=prev mode=need
.row TOB:  TO  band ref=TA lo=8ms                                      ; a whole answer takes <= 0.045 + 0.17 + 40 * 0.13 ms
.lane 0 start=main
.lane 1 start=l1

main:   set coder, msb
loop:   set x, 5
        rep 1, x
        ev W note                   ; 5 x GAP since the last link: >= 2 s from the previous start
        set yp, 0
        rxclr
        setn rxn, 0
        ev ST drv0 sda
        ev SE rel sda
        watch TO, tmo
        ev F1 note                  ; response low
        ev S smp sda                ; response high (read and dropped: rxn = 0)
        setn rxn, 40
        rep 1, rxdone
        ev S smp sda                ; 40 bits
        unwatch
        capset 1
        stc                         ; status 1 at 5 (yp = 5 after five spills)
        irq 1
        jmp loop
tmo:    unwatch
        set yp, 5
        capset 0
        stc                         ; status 0: no answer
        irq 2
        jmp loop

l1:     rep 2, forever
        ev TA note
        ev TO note
        halt
