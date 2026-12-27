; I2C bus clear (UM10204 3.1.16): if SDA is stuck low, clock SCL (up to 9 pulses) until the
; target lets go, then send a STOP. irq 1 = bus was free or has been freed, 2 = still stuck.
; Uses the normal controller table: every SCL edge is timed from the observed bus, so a
; target that also stretches SCL is handled without extra code.
.param M = FM
.pin scl = uio0
.pin sda = uio1
.include "tables/i2c_timing.tbl"
.include "tables/i2c_ctrl_classes.tbl" S= L=0
.include "tables/i2c_bus.tbl" B=
.include "tables/i2c_ctrl.tbl" S= B= M=$M
.class CHK smp lane=0
.row CHK band ref=SCLr lo=$M_THIGH/2 cond=SCLr since=prev mode=need ; look at SDA mid-high
.lane 0 start=main

main:   ev CHK smp sda np           ; after SYNC SCL counts as just risen
        br bit done
        set x, 9
clock:  ev SCL_L drv0 scl
        ev SCL_R rel scl
        ev CHK smp sda np
        br bit free
        djnz clock
        irq 2
        halt
free:   ev SCL_L drv0 scl           ; STOP: SDA low while SCL low, SCL up, then SDA up
        ev SDA_D drv0 sda
        ev SCL_R rel scl
        ev STOP rel sda
done:   irq 1
        halt
