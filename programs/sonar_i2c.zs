; Wire Sonar + I2C controller: before talking, the chip measures its own bus.
;  1. SCL: pull low 2 us, release, timestamp the observed rise (or give up after 20 us).
;  2. SDA: same, while holding SCL low (so no START/STOP appears on the bus).
;  3. No rise within ~19.6 us on either line: no pull-up -> refuse to start (irq 2).
;  4. Otherwise write tSU;DAT + measured SDA rise time into the TSU row and run the normal
;     controller program (tables/i2c_ctrl_body.inc) with the table it just derived.
; dmem[48..49] = SCL rise, dmem[50..51] = SDA rise, in cycles from release to the observed
; threshold crossing, including the 3-cycle input latency (so slightly conservative).
; Honest limits: the input threshold is ~50 % VDD, the I2C rise time is defined 30 %..70 %,
; so the measured value is ~0.69 RC while the receiver's VIH point needs ~1.2 RC; the margin
; row and the anchoring of every SCL row on observed edges cover the rest. Rise times above
; FM's 300 ns are reported (irq 4) for the host to choose the Standard-mode table.
.param M = FM
.pin scl = uio0
.pin sda = uio1
.include "tables/i2c_timing.tbl"
.include "tables/i2c_ctrl_classes.tbl" S= L=0
.include "tables/i2c_bus.tbl" B=
.include "tables/i2c_ctrl.tbl" S= B= M=$M
.detect SDAr pin=sda edge=rise
.class PDN out lane=0
.class PREL out lane=0
.class PSEEN mark lane=0
.row PREL  band   ref=PDN  lo=2us                        ; discharge the line
.row PSEEN follow ref=SDAr cond=SDAr since=prev          ; SDA crossed the input threshold
.row PSEEN follow ref=SCLr cond=SCLr since=prev          ; SCL crossed the input threshold
.row PSEEN band   ref=prev lo=20us                       ; nothing within 20 us: give up
.lane 0 start=probe
.dmem 0: 0xA0, 0x10, 0xC3, 0x5A, 0xA1

probe:  set yp, 48
        ev PDN drv0 scl
        ev PREL rel scl
        ev PSEEN mark stamp
        stc
        cmpc 196                ; > 784 cycles: SCL has no pull-up
        br gt floating
        ev PDN drv0 scl         ; hold SCL low while probing SDA
        ev PDN drv0 sda
        ev PREL rel sda
        ev PSEEN mark stamp
        stc
        cmpc 196
        br gt floating
        ev PREL rel scl
        cmpc 4                  ; > 16 cycles (400 ns incl. latency): slower than Fast-mode tr
        br !gt fast
        irq 4
fast:   cadd $M_TSUDAT
        roww TSU, lo            ; tSU;DAT row := tSU;DAT + SDA rise time
        jmp main
floating:
        ev PREL rel scl
        ev PREL rel sda
        irq 2
        halt
.include "tables/i2c_ctrl_body.inc"
