; Microwire 93xx46 serial EEPROM, x16 organisation, EEPROM role (hold-out #18, written after
; the isa-v1 freeze). Source: Microchip DS20001749K (93AA46/93LC46/93C46), sections 2.1-2.7.
; CS ui3, CLK ui4, DI ui5 (inputs); DO uio0 (3-state). Scratch pins, leave unconnected:
; uio5 (zr, held 0), uio6 (one, held 1).
;
; Memory: words 0-39 in dmem[0..79] (word a at 2a, big-endian); data memory has 96 bytes, so
; words 40-63 are not stored: writes to them go to the scratch bytes 80-95 and reads return
; those bytes (a documented partial).
; Address: SB, op1, op0, A5..A0 at CLK rises. A5 A4 A3 -> x (movx) selects a 16-byte group;
; A2 A1 A0 and a 0 from zr give rxsr & 15 = 2 * (A & 7) for ptrx/ptry.
; The address parse is shared by READ, WRITE and ERASE: each arms WATCH Z at its own
; continuation and the shared code ends with note Z (a computed return).
; READ: the dummy 0 must follow the A0 rise at once, so each op preloads txsr (ldi): READ
; 0x00, the others 0xFF, and the shared code sends one open-drain symbol after A0: 0 drives
; the dummy, 1 leaves DO released.
; EWEN state: capr (5 enabled, 0 disabled: cmpc 0 -> gt). Programming is instant; with CS high
; again DO shows Ready (1) until CS falls (sections 2.4-2.5).
; ERAL and WRAL are decoded and ignored (with EWEN, Ready shows at once): the datasheet requires VCC >= 4.5 V for them (table
; 1-2 / section 2.5) and this board runs at 3.3 V; also a 640-bit fill takes longer than the
; host waits before polling Ready/Busy, and one lane cannot show Busy while it fills.
.pin cs = ui3
.pin clk = ui4
.pin di = ui5
.pin do = uio0
.pin zr = uio5
.pin one = uio6
.idle do=z zr=0 one=1
.equ JUNK = 80
.detect CKR pin=clk edge=rise
.detect CSR pin=cs edge=rise
.detect CSF pin=cs edge=fall
.class S  smp  lane=0
.class D  smp  lane=0
.class Q  out  lane=0
.class Q2 out  lane=0
.class Z  note lane=0
.class N  note lane=0
.row QMAX: Q  band ref=CKR lo=0 hi=250ns cond=CKR since=prev mode=if ; table 1-2 A9: DO valid within tPD = 250 ns of the CLK rise, or park
.row SMP:  S  band ref=CKR lo=0 cond=CKR since=prev mode=need   ; 2.1: DI clocked in on the CLK rising edge
.row OUT:  Q  band ref=CKR lo=0 cond=CKR since=prev mode=need   ; 2.7: output bits change on the CLK rising edge
.row DUM:  Q2 band ref=prev:smp lo=0                            ; 2.7: the dummy 0 right after the A0 rising edge
.row FAST: D  band ref=prev lo=0                                ; scratch-pin samples (constants, loopback)
.row RET:  Z  band ref=prev lo=0                                ; computed return
.row CSHI: N  band ref=CSR lo=0 cond=CSR since=prev mode=need   ; CS rose
.lane 0 start=main

main:   capset 0                         ; 2.3: power-up in EWDS
idle:   unwatch
        set coder, msb
        ev Q2 rel do
        ev N note                        ; CS high
        watch CSF, idle                  ; CS low before the op is known: drop it (a status-clear Start bit)
sb:     ev S smp di
        br !bit, sb                      ; 2.1: Start bit = DI high at a CLK rise
        setn txn, 1
        ev S smp di                      ; op1
        ldi 0xFF
        br !bit, op0x
        ev S smp di                      ; op0
        br bit, erase
        ldi 0x00                         ; READ: the dummy 0
        watch Z, read
        jmp addr
erase:  watch Z, era
        jmp addr
op0x:   ev S smp di                      ; op0
        br !bit, misc
        watch Z, write
addr:   rxclr
        setn rxn, 3
        ev S smp di                      ; A5
        ev S smp di                      ; A4
        ev S smp di                      ; A3
        movx                             ; x = A5..A3
        setn rxn, 4
        ev S smp di                      ; A2
        ev S smp di                      ; A1
        ev S smp di                      ; A0
        ev Q2 symod do                   ; READ: dummy 0; others: DO stays released
        ev D smp zr
        br xz, g0
        djnz g1
        ptrx 16
        ptry 16
        ev Z note
g1:     djnz g2
        ptrx 32
        ptry 32
        ev Z note
g2:     djnz g3
        ptrx 48
        ptry 48
        ev Z note
g3:     djnz g4
        ptrx 64
        ptry 64
        ev Z note
g4:     ptrx JUNK
        ptry JUNK
        ev Z note
g0:     ptrx 0
        ptry 0
        ev Z note
read:   watch CSF, idle                  ; 2.2: DO high-Z when CS falls
        set coder, msb
        setn txn, 2047
        rep 1, forever
        ev Q sym do                      ; 2.7: data MSB first, sequential words while CS stays high
write:  cmpc 0
        br gt, w1
        set yp, JUNK                     ; EWDS: not programmed
w1:     rxclr
        setn rxn, 16
        rep 1, rxdone
        ev S smp di
        jmp prog
era:    cmpc 0
        br !gt, prog
        rxclr
        setn rxn, 16
        rep 1, rxdone
        ev D smp one                     ; 2.4: ERASE sets all bits to 1
prog:   cmpc 0
        br !gt, idle                     ; EWDS: no programming cycle, no status
        ev N note                        ; 2.4: CS high again: Ready
        watch CSF, idle
        ev Q2 drv1 do
stay:   ev Z note
        jmp stay
misc:   unwatch                          ; 00 group: A5 A4 = sub-op
        ev S smp di
        br bit, m1x
        ev S smp di
        br !bit, ewds
        set x, 20                        ; 00 01xxxx WRAL: A3..A0 + 16 data bits consumed, ignored
        jmp skipp
ewds:   capset 0                         ; 00 00xxxx EWDS
        jmp rest
m1x:    ev S smp di
        br bit, ewen
        set x, 4                         ; 00 10xxxx ERAL: A3..A0 consumed, ignored
skipp:  rep 1, x
        ev S smp di
        jmp prog                         ; Ready at once if EWEN (no cycle runs; see README)
ewen:   capset 5                         ; 00 11xxxx EWEN
rest:   set x, 4
        rep 1, x
        ev S smp di                      ; A3..A0 (ignored)
        jmp idle
