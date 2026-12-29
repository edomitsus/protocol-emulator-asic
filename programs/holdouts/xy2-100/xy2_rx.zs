; XY2-100 galvo command bus, receiver role (hold-out #22, written after the isa-v1 freeze).
; Source: ScannerMAX "Mach-DSP User's Manual" MACH-DSP-9021, section 3.2b (pp. 11-13) and
; table 3.2c (there is no free owner document for XY2-100; see the checker's spec.py flag).
; CLK ui3, SYNC ui4, X ui5, Y ui6 (inputs). uio5 is a scratch pin held 0: leave unconnected.
; Lane 0 receives X, lane 1 receives Y, in step. Each frame: the 19 meaningful bits (control
; C2 C1 C0 / D17 D16, then D15..D0) are stored left-aligned, big-endian, in 3 bytes
; (X at dmem 0-2, Y at 3-5; 5 trailing zeros, filled in the clock-19 low phase so the next
; frame can follow at once), then irq 1. Bit 20 is ignored.
; The 19-bit word (24-bit value >> 5) reads directly as mode and value: bit 18 set = 18-bit position (D17..D0);
; bits 18..16 = 001 = 16-bit position (D15..D0); anything else is reserved (table 3.2c).
.pin clk = ui3
.pin sync = ui4
.pin xd = ui5
.pin yd = ui6
.pin zr = uio5
.idle zr=0
.detect CKF pin=clk edge=fall                    ; 3.2b: data observed on the high-to-low transition
.detect FS  pin=clk edge=fall qual=sync:1        ; 3.2b: a frame starts with Frame Sync high at a falling edge
.class XF smp lane=0
.class XS smp lane=0
.class XD smp lane=0
.class YF smp lane=1
.class YS smp lane=1
.class YD smp lane=1
.row XFR: XF band ref=FS lo=0 cond=FS since=prev mode=need     ; 3.2b: first bit (C2) at the Sync-high falling edge
.row XBT: XS band ref=CKF lo=0 cond=CKF since=prev mode=need   ; 3.2b: next bits, one per falling edge
.row XZR: XD band ref=prev lo=0                                ; leading zeros from the scratch pin
.row YFR: YF band ref=FS lo=0 cond=FS since=prev mode=need
.row YBT: YS band ref=CKF lo=0 cond=CKF since=prev mode=need
.row YZR: YD band ref=prev lo=0
.lane 0 start=ax
.lane 1 start=ay

ax:     set yp, 0
        rxclr
        setn rxn, 24
        ev XF smp xd                     ; clock 1
        set x, 18
        rep 1, x
        ev XS smp xd                     ; clocks 2-19
        rep 1, rxdone
        ev XD smp zr                     ; 5 trailing zeros: 3 bytes spill
        irq 1
        ev XS smp sync                   ; clock 20: data ignored; Sync must be low by now
xw:     br !bit, ax
        ev XS smp sync                   ; Frame Sync Error: wait for Sync low
        jmp xw

ay:     set yp, 3
        rxclr
        setn rxn, 24
        ev YF smp yd                     ; clock 1
        set x, 18
        rep 1, x
        ev YS smp yd                     ; clocks 2-19
        rep 1, rxdone
        ev YD smp zr                     ; 5 trailing zeros: 3 bytes spill
        irq 1
        ev YS smp sync
yw:     br !bit, ay
        ev YS smp sync
        jmp yw
