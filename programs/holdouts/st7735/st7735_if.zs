; Sitronix ST7735R 4-line serial interface, DISPLAY (target) role (hold-out #16, written after
; the isa-v1 freeze). Source: Sitronix ST7735R datasheet V0.2, section 9.4 / 9.5.
; CSX ui3, D/CX ui4, SCL ui5 (inputs); SDA uio0 (input, driven by the display only for a read
; reply).
;
; The chip is the display's interface; the display model (what the commands do) is the host's:
; each CSX-low burst is stored for it and the host updates the reply registers between bursts.
;   lane 0: SDA, 8 bits per packet MSB first at the SCL rises -> dmem[32..63] (one byte per
;           packet); D/CX sampled at the 8th rise (section 9.4); a read command is answered.
;   lane 1: D/CX at every SCL rise -> dmem[64..95], one byte per packet (bit 0 = D/CX at the
;           8th rise); 0x55 (never a D/CX byte: D/CX changes only once per packet) ends a burst.
;   At CSX high (WATCH on both lanes) an incomplete packet is dropped (section 9.5: it is never
;   spilled), SDA is released, the end marker is written and irq 1 tells the host.
; Read replies (section 9.4.2: shifted out on the SCL fall, MSB first), from data memory:
;   04h RDDID 24 bits dmem[0..2], 09h RDDST 32 bits dmem[4..7] (each after one dummy clock),
;   0Ah-0Fh dmem[16+n-10], DAh-DCh dmem[24+n-10] (8 bits, no dummy clock).
; Limit: a burst holds at most 32 packets (RAM write streams longer than that are not stored).
.param TACC = 5cyc                       ; reply bit valid after the SCL fall (datasheet tACC 50 ns: R6, see README); 5 cycles = 167 ns at 30 MHz (was 125 ns at 40 MHz)
.pin csx = ui3
.pin dcx = ui4
.pin scl = ui5
.pin sda = uio0
.idle sda=z
.detect SR  pin=scl edge=rise
.detect SF  pin=scl edge=fall
.detect CSF pin=csx edge=fall
.detect CSR pin=csx edge=rise
.class N  note lane=0
.class S  smp  lane=0
.class DC smp  lane=0
.class Q  out  lane=0
.class W  note lane=0
.class R  out  lane=0
.class N1 note lane=1
.class L  smp  lane=1
.row SMP:  S  band ref=SR lo=0 cond=SR since=prev mode=need     ; 9.4: SDA sampled at the rising edge of SCL
.row DCS:  DC band ref=prev:smp lo=0                            ; 9.4 (4-line): D/CX read at the 8th rising edge
.row QMAX: Q  band ref=SF lo=0 hi=$TACC cond=SF since=prev mode=if ; table 8.4.1 tACC: a reply bit later than TACC parks the lane
.row SHIFT: Q band ref=SF lo=0 cond=SF since=prev mode=need     ; 9.4.2: the driver shifts SDA out at the falling edge of SCL
.row DUMMY: W band ref=SF lo=0 cond=SF since=prev mode=need     ; figure 9.4.6: one dummy clock before 24/32-bit replies
.row REL:  R  band ref=prev lo=0                                ; table 8.4.1 tOH: release SDA as soon as CSX rises
.row START: N band ref=CSF lo=0 cond=CSF since=prev mode=need   ; 9.4: a falling CSX starts a transmission
.row START1: N1 band ref=CSF lo=0 cond=CSF since=prev mode=need
.row DCX1: L  band ref=SR lo=0 cond=SR since=prev mode=need     ; 9.4: D/CX at the rising edges (only the 8th counts)
.lane 0 start=main
.lane 1 start=m1
.dmem 0: 0x5A, 0x51, 0x16, 0x00, 0x00, 0x61, 0x00, 0x00   ; RDDID (this design's own ID bytes), RDDST
.dmem 16: 0x08, 0x00, 0x06, 0x00, 0x00, 0x00, 0x00, 0x00, 0x5A, 0x51, 0x16  ; 0Ah-0Fh, RDID1-3

main:   set coder, msb
idle:   ev N note                        ; CSX fell
        watch CSR, end
        set yp, 32
        rxclr
pk:     setn rxn, 8                      ; read commands are recognised bit by bit (MSB first), so a
        ev S smp sda                     ; write packet costs no code after its last bit:
        br bit, h1                       ;   04h, 09h, 0Ah-0Fh = 0000_xxxx, DAh-DCh = 1101_1xxx
        ev S smp sda
        br bit, rest
        ev S smp sda
        br bit, rest
        ev S smp sda
        br bit, rest
        ev S smp sda
        br bit, l1                       ; 0000_1xxx
        ev S smp sda
        br !bit, rest
        ev S smp sda
        br bit, rest
        ev S smp sda
        br bit, rest0
        ev DC smp dcx                    ; 04h, if D/CX = 0 (a command)
        br bit, pk
        jmp r24
l1:     ev S smp sda
        br bit, l1x                      ; 0000_11xx: 0Ch-0Fh
        ev S smp sda
        br bit, l1x                      ; 0000_101x: 0Ah, 0Bh
        ev S smp sda
        br !bit, rest0                   ; 08h: not a read
        ev DC smp dcx                    ; 09h
        br bit, pk
        jmp r32
l1x:    rep 1, rxdone
        ev S smp sda
        ev DC smp dcx                    ; 0Ah-0Fh
        br bit, pk
        ptrx 6                           ; 16 + (n - 10)
        jmp r8s
h1:     ev S smp sda
        br !bit, rest
        ev S smp sda
        br bit, rest
        ev S smp sda
        br !bit, rest
        ev S smp sda
        br !bit, rest                    ; 1101_1xxx
        ev S smp sda
        br bit, h2
        ev S smp sda
        br !bit, rest                    ; 1101_101x: DAh, DBh
        ev S smp sda
        jmp hid
h2:     ev S smp sda
        br bit, rest                     ; 1101_110x
        ev S smp sda
        br bit, rest0                    ; DCh
hid:    ev DC smp dcx
        br bit, pk
        ptrx 14                          ; 24 + (n - 10)
r8s:    setn txn, 8
        jmp send
rest:   rep 1, rxdone                    ; any other packet: the remaining bits
        ev S smp sda
rest0:  ev DC smp dcx
        jmp pk
r24:    set xp, 0
        setn txn, 24
        jmp dum
r32:    set xp, 4
        setn txn, 32
dum:    ev W note                        ; the falling edge before the dummy rise
send:   rep 1, txdone
        ev Q sym sda
        jmp hold                         ; (more clocks: the last bit stays until CSX rises)
hold:   ev W note
        jmp hold
end:    ev R rel sda                     ; CSX high: release SDA, burst over
        irq 1
        jmp idle

m1:
i1:     ev N1 note
        watch CSR, e1
        set coder, msb
        rxclr
        set yp, 64
        setn rxn, 2047
        rep 1, forever
        ev L smp dcx
e1:     capset 0x55                      ; end of burst marker
        stc
        jmp i1
