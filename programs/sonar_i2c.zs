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
; row and the anchoring of every SCL row on observed edges cover the rest.
;  5. The measured SDA rise is also added to the tHIGH row (the peer crosses VIH later than our
;     ~50 % detector). Rise above FM's limit: irq 4, and the chip rewrites its own rows to
;     Standard-mode (row += SM - current, never shrinks) unless the host set its MAILBOX bit,
;     in which case the host reloads with M=SM itself (the v1 policy, kept as an option).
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
.class PSEEN note lane=0
.row PREL  band   ref=PDN  lo=2us                        ; discharge the line
.row PSEEN follow ref=SDAr cond=SDAr since=prev          ; SDA crossed the input threshold
.row PSEEN follow ref=SCLr cond=SCLr since=prev          ; SCL crossed the input threshold
.row PSEEN band   ref=prev lo=20us                       ; nothing within 20 us: give up
.lane 0 start=probe
.dmem 0: 0xA0, 0x10, 0xC3, 0x5A, 0xA1

probe:  set yp, 48
        ev PDN drv0 scl
        ev PREL rel scl
        ev PSEEN note stamp
        stc
        cmpc 196                ; > 784 cycles: SCL has no pull-up
        br gt floating
        ev PDN drv0 scl         ; hold SCL low while probing SDA
        ev PDN drv0 sda
        ev PREL rel sda
        ev PSEEN note stamp
        stc
        cmpc 196
        br gt floating
        ev PREL rel scl
        roww THIGH, lo, add     ; tHIGH row += SDA rise: the peer sees VIH later than our 50 % detector
        cmpc 4                  ; gt := rise > 16 cycles (400 ns incl. latency): slower than Fast-mode tr
        cadd $M_TSUDAT
        roww TSU, lo            ; tSU;DAT row := tSU;DAT + SDA rise time
        br !gt main
        irq 4                   ; report: too slow for Fast-mode
        br host main            ; MAILBOX bit set: the host reloads a table itself (old policy)
        capset SM_TLOW-$M_TLOW        ; otherwise the chip picks Standard-mode by itself: every
        roww TLOW, lo, add              ; row grows by (SM - current mode), never shrinks
        capset SM_THIGHC-$M_THIGHC
        roww THIGH, lo, add
        capset SM_TSUSTA-$M_TSUSTA
        roww TSUSTA, lo, add
        capset SM_THDSTA-$M_THDSTA
        roww THDSTA, lo, add
        capset SM_TSUSTO-$M_TSUSTO
        roww TSUSTO, lo, add
        capset SM_TBUF-$M_TBUF
        roww TBUF, lo, add
        capset (SM_THIGHC-$M_THIGHC)/2
        roww TSMP, lo, add
        capset SM_TSUDAT-$M_TSUDAT
        roww TSU, lo, add
        jmp main
floating:
        ev PREL rel scl
        ev PREL rel sda
        irq 2
        halt
.include "tables/i2c_ctrl_body.inc"
