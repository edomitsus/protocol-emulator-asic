; I2C controller program body (lane 0): write [reg, d0, d1] to 0x50, repeated START, read 2.
; Expects dmem[0..4] = addr+W, reg, d0, d1, addr+R; read bytes go to dmem[32..].
; Entry label: main.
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
