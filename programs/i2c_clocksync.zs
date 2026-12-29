; Two I2C controllers on one bus, one loaded with the Standard-mode table, one with the
; Fast-mode table, running the SAME code (lane 1: cbase=9 for its classes, pbase=2 for its pins).
; On the board uio0+uio2 form SCL and uio1+uio3 form SDA (two controllers, one bus).
; Neither contains synchronisation code. UM10204 section 3.1.7 clock synchronisation
; (low = longest tLOW, high = shortest tHIGH) must emerge from rows anchored on observed edges.
.pin scl = uio0
.pin sda = uio1
.include "tables/i2c_timing.tbl"
.include "tables/i2c_ctrl_classes.tbl" S= L=0          ; classes 0..5
.include "tables/i2c_bus.tbl" B=                       ; classes 6..8 (shared bus inputs)
.include "tables/i2c_ctrl_classes.tbl" S=_B L=1        ; classes 9..14
.include "tables/i2c_ctrl_sync.tbl" S= B= M=SM
.include "tables/i2c_ctrl_sync.tbl" S=_B B= M=FM
.lane 0 start=main
.lane 1 start=main cbase=9 pbase=2       ; lane 1 drives uio2/uio3, wired to the same bus
.dmem 0: 0xA0, 0x10, 0x3C

main:   set coder, msb
        set xp, 0
        ev START drv0 sda w
        ev SCL_L drv0 scl
        set x, 3
wbyte:  setn txn, 8
        rep 3, txdone
        ev SDA_D symod sda
        ev SCL_R rel scl
        ev SCL_L drv0 scl
        ev SDA_D rel sda
        ev SCL_R rel scl
        ev SMP smp sda np
        ev SCL_L drv0 scl
        br bit nack
        djnz wbyte
        jmp stop
nack:   irq 1
stop:   ev SDA_D drv0 sda
        ev SCL_R rel scl
        ev STOP rel sda w
        halt
