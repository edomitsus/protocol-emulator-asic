; I2C controller: write [reg, d0, d1] to 0x50, then repeated START and read 2 bytes.
; Bytes to send are in dmem[0..]; read bytes land in dmem[32..].
; Timing table selected with -D M=SM|FM|FMP (default FM). -D MARGIN=n sets the guard in cycles
; added to minimums anchored on observed edges (default 1; 0 = exactly the spec minimum).
.param M = FM
.param MARGIN = 1
.margin $MARGIN
.pin scl = uio0
.pin sda = uio1
.include "tables/i2c_timing.tbl"
.include "tables/i2c_ctrl_classes.tbl" S= L=0
.include "tables/i2c_bus.tbl" B=
.include "tables/i2c_ctrl.tbl" S= B= M=$M
.lane 0 start=main
.dmem 0: 0xA0, 0x10, 0xC3, 0x5A, 0xA1     ; addr+W, reg 0x10, data C3 5A, addr+R

main:   set coder, msb
        set xp, 0
        set yp, 32
        ev START drv0 sda t
        ev SCL_L drv0 scl
        set x, 4                ; address + 3 bytes
wbyte:  setn txn, 8
        rep 3, txdone
        ev SDA_D symod sda
        ev SCL_R rel scl
        ev SCL_L drv0 scl
        ev SDA_D rel sda        ; ACK clock
        ev SCL_R rel scl
        ev SMP smp sda np
        ev SCL_L drv0 scl
        br bit nack
        djnz wbyte
        ; repeated START + read address
        ev SDA_D rel sda
        ev SCL_R rel scl
        ev START drv0 sda t
        ev SCL_L drv0 scl
        setn txn, 8
        rep 3, txdone
        ev SDA_D symod sda
        ev SCL_R rel scl
        ev SCL_L drv0 scl
        ev SDA_D rel sda
        ev SCL_R rel scl
        ev SMP smp sda np
        ev SCL_L drv0 scl
        br bit nack
        set x, 2                ; bytes to read
rbyte:  setn rxn, 8
        ev SDA_D rel sda
        rep 3, rxdone
        ev SCL_R rel scl
        ev SMP smp sda np
        ev SCL_L drv0 scl
        djnz ack
        ev SDA_D rel sda        ; NACK the last byte
        ev SCL_R rel scl
        ev SCL_L drv0 scl
        jmp stop
ack:    ev SDA_D drv0 sda
        ev SCL_R rel scl
        ev SCL_L drv0 scl
        jmp rbyte
nack:   irq 1
stop:   ev SDA_D drv0 sda
        ev SCL_R rel scl
        ev STOP rel sda t
        halt
