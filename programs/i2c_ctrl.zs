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

.include "tables/i2c_ctrl_body.inc"
