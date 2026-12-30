; SD card host, SD bus mode, 1-bit (CMD + CLK + DAT0), identification clock (default 400 kHz).
; Hold-out #1 (docs/holdouts.md), written after the isa-v1 freeze, firmware only.
; Spec: SD Physical Layer Simplified Specification (SD Association, free): command/response
; formats and CRC7/CRC16 (section 4.5, 4.9), command timing NCR/NID/NCC/NRC/NAC (section 4.12),
; power-up >= 74 clocks (section 6.4), bus timing tWL/tWH/tISU/tIH (section 6.7).
;
; Sequence (a command script in dmem; each entry is FF + 5 command bytes, the FF gives the
; >= 8 idle clocks NCC/NRC before every command; the chip appends CRC7 and the end bit):
;   74+ clocks, CMD0, CMD8 (R7), { CMD55 (R1), ACMD41 (R3) } until OCR busy = 1, CMD2 (R2: CID,
;   CRC7 over 120 bits), CMD3 (R6: RCA is written straight into CMD7's argument), CMD7 (R1b),
;   CMD16 (block length 8), CMD17 (R1 on CMD, data block on DAT0 checked with CRC16 by lane 1).
; The lane reads its own command back off the CMD wire (loopback sample) and dispatches on the
; command index it just sent: no command-type byte is needed in the script.
; Timeouts are table rows, not counters: a missing response parks lane 0 at row NCR, missing
; read data parks lane 1 at row NAC (STATUS names the row; irq bit 7).
; irq (lane 0): 1 = data block read, 4 = CRC7 or end-bit error on a response.
; irq (lane 1): 1 = data block CRC16 good, 4 = CRC16 or end-bit error.
; Limits: SDSC only (CMD16 partial read; an SDHC card ignores CMD16 and sends 512 bytes, which
; do not fit the 96-byte data memory), no busy wait after CMD7's R1b (the card model may not
; hold DAT0 busy), no R1 status-bit check, NID (5 clocks) not separated from NCR (64 clocks).
.param F = 400000
.param NACMS = 100
.pin clk = uo2
.pin cmd = uio0
.pin dat = uio1
.idle clk=0 cmd=z dat=z
.equ HALF = ceil(CLK_HZ / $F / 2)   ; whole cycles, so the clock the table makes is the one NCR counts
.equ T = 2 * HALF                   ; (400 kHz: 75 cycles at 30 MHz would give 37.5 + 37.5 -> 38 + 38)
.equ SCR = 59
.equ CID = 61
.equ DATA = 78
.equ RSP = 54
.equ C55 = 12
.equ C7 = 36

.class CLKF out lane=0          ; CLK falling edge
.class CLKR out lane=0          ; CLK rising edge (card samples CMD here)
.class CMDO out lane=0          ; host CMD bit change
.class CREL out lane=0          ; host releases CMD after the end bit
.class LSMP smp lane=0          ; loopback sample of our own command
.class WSMP smp lane=0          ; response start-bit search
.class SMP smp lane=0           ; response bit sample
.class CEND note lane=0         ; command end bit done (NCR counts from here)
.class RDGO note lane=0         ; CMD17 sent: arm the DAT0 lane
.class DARM note lane=1 slow    ; lane 1 armed (NAC counts from here, 256-cycle units)
.class DWSMP smp lane=1         ; data start-bit search on DAT0
.class DSMP smp lane=1          ; data bit sample on DAT0
.class DDONE note lane=1        ; data block done: lane 0 stops clocking

.row NCR:  WSMP  band ref=CEND hi=65*T+HALF            ; SD 4.12 NCR <= 64 clocks between end bit and response start bit (start bit at the 65th rise)
.row NAC:  DWSMP band ref=DARM lo=-100ns hi=$NACMS*1ms  ; SD 4.12 NAC: read data within the access time (<= 100 ms SDSC); lo -100 ns = the sample's pad offset, so the slow unit adds no delay
.row TWL:  CLKR  band ref=CLKF lo=HALF                  ; SD PLS 6.7 fOD <= 400 kHz / tWL: clock low half period
.row TWH:  CLKF  band ref=CLKR lo=HALF                  ; SD PLS 6.7 tWH: clock high half period
.row TISU: CLKR  band ref=CMDO lo=5ns                   ; SD PLS 6.7 tISU >= 5 ns: CMD setup before the card's CLK rise
.row TIH:  CMDO  band ref=CLKR lo=5ns                   ; SD PLS 6.7 tIH >= 5 ns: CMD hold after CLK rise
.row LS:   LSMP  band ref=CLKR lo=0                     ; loopback: read CMD as the card does, at the CLK rise
.row WS:   WSMP  band ref=CLKR lo=0                     ; host samples CMD at the CLK rise (card drives after the fall, tODLY)
.row SS:   SMP   band ref=CLKR lo=0                     ; host samples CMD at the CLK rise
.row ARM:  DARM  band ref=RDGO lo=0 cond=RDGO since=prev mode=need      ; lane 1 starts with CMD17's end
.row DWS:  DWSMP band ref=CLKR lo=0 cond=CLKR since=prev mode=need      ; DAT0 sampled at each CLK rise of lane 0
.row DS:   DSMP  band ref=CLKR lo=0 cond=CLKR since=prev mode=need      ; DAT0 sampled at each CLK rise of lane 0

.crc 0 poly=0x09 width=7 residue=0                      ; CRC7 x^7+x^3+1 (SD PLS 4.5)
.crc 1 poly=0x1021 width=16 residue=0                   ; CRC16-CCITT on DAT (SD PLS 4.5)
.lane 0 start=main
.lane 1 start=dlane

;            FF  hdr   argument
.dmem 0:  0xFF, 0x40, 0x00, 0x00, 0x00, 0x00            ; CMD0  GO_IDLE_STATE
.dmem 6:  0xFF, 0x48, 0x00, 0x00, 0x01, 0xAA            ; CMD8  SEND_IF_COND 2.7-3.6 V, pattern AA
.dmem 12: 0xFF, 0x77, 0x00, 0x00, 0x00, 0x00            ; CMD55 APP_CMD, RCA 0
.dmem 18: 0xFF, 0x69, 0x40, 0xFF, 0x80, 0x00            ; ACMD41 HCS=1, OCR window 2.7-3.6 V
.dmem 24: 0xFF, 0x42, 0x00, 0x00, 0x00, 0x00            ; CMD2  ALL_SEND_CID
.dmem 30: 0xFF, 0x43, 0x00, 0x00, 0x00, 0x00            ; CMD3  SEND_RELATIVE_ADDR
.dmem 36: 0xFF, 0x47, 0x00, 0x00, 0x00, 0x00            ; CMD7  SELECT_CARD (RCA filled in from R6)
.dmem 42: 0xFF, 0x50, 0x00, 0x00, 0x00, 0x08            ; CMD16 SET_BLOCKLEN 8
.dmem 48: 0xFF, 0x51, 0x00, 0x00, 0x00, 0x00            ; CMD17 READ_SINGLE_BLOCK at 0

; ------------------------------------------------------------------ lane 0: clock, CMD
main:   set coder, msb
        ev CLKF drv0 clk
        ev CREL rel cmd
        set x, 80
pwr:    ev CLKR drv1 clk            ; >= 74 clocks with CMD high before the first command
        ev CLKF drv0 clk
        djnz pwr
        set xp, 0
next:   setn txn, 48
        set crcskip, 8
        set ctrl, crcen append
        crci
        set yp, SCR
        setn rxn, 16
        rep 4, txdone               ; FF, start, T, index, argument, CRC7 (appended)
        ev CMDO sym cmd
        ev CLKR drv1 clk
        ev LSMP smp cmd np
        ev CLKF drv0 clk
        ev CMDO drv1 cmd            ; end bit
        ev CLKR drv1 clk
        ev CEND note
        ev CLKF drv0 clk
        ev CREL rel cmd
        set ctrl, none
        cmp 0x40                    ; rxsr = the header byte we just put on the wire
        br eq next                  ; CMD0: no response
        set x, 1
        cmp 0x42
        br eq wait                  ; CMD2: R2
        set x, 2
        cmp 0x69
        br eq wait                  ; ACMD41: R3
        set x, 3
        cmp 0x51
        br !eq wait
        ev RDGO note                ; CMD17: DAT0 lane may see the start bit any time now
wait:   rxclr
        setn rxn, 1
        ev CLKR drv1 clk
        ev WSMP smp cmd
        ev CLKF drv0 clk
        br bit wait                 ; until the start bit (0)
        set ctrl, crcen crcrx
        crci
        djnz nr2
        set crcskip, 7              ; R2: CRC7 covers CID[127:8] only
        set yp, CID
        setn rxn, 134
        rep 3, rxdone
        ev CLKR drv1 clk
        ev SMP smp cmd
        ev CLKF drv0 clk
        jmp tail
nr2:    set yp, RSP
        djnz gen
        setn rxn, 8                 ; R3: T, 111111, then OCR bit 31 (busy, 1 = ready)
        rep 3, rxdone
        ev CLKR drv1 clk
        ev SMP smp cmd
        ev CLKF drv0 clk
        br bit r3rdy
        set xp, C55                 ; not ready: CMD55 + ACMD41 again
r3rdy:  set ctrl, none              ; R3's CRC field is 1111111: no check (CRC stays at init 0)
        crci
        jmp g2
gen:    set x, 0
        setn rxn, 7                 ; byte 0: start, T, index
        rep 3, rxdone
        ev CLKR drv1 clk
        ev SMP smp cmd
        ev CLKF drv0 clk
        cmp 0x11
        br !eq g1
        set x, 1                    ; CMD17 answered: clock the data block afterwards
g1:     cmp 0x03
        br !eq g2
        set yp, C7+2                ; R6: RCA goes straight into CMD7's argument
g2:     setn rxn, 39                ; 32 payload bits + CRC7 (the CRC byte stays in rxsr)
        rep 3, rxdone
        ev CLKR drv1 clk
        ev SMP smp cmd
        ev CLKF drv0 clk
tail:   br !crcok bad
        set ctrl, none
        ev CLKR drv1 clk            ; end bit (rxn = 0: checked, not stored)
        ev SMP smp cmd
        ev CLKF drv0 clk
        br !bit bad
        br xz next
        watch DDONE, fin            ; CMD17: keep clocking until lane 1 has the block
        rep 2, forever
        ev CLKR drv1 clk
        ev CLKF drv0 clk
fin:    unwatch
        ev CLKF drv0 clk
        set x, 8                    ; NRC/NCC: 8 clocks after the transfer
fl:     ev CLKR drv1 clk
        ev CLKF drv0 clk
        djnz fl
        irq 1
        halt
bad:    irq 4
        halt

; ------------------------------------------------------------------ lane 1: DAT0
dlane:  set coder, msb
        ev DARM note
dw:     ev DWSMP smp dat
        br bit dw                   ; until the data start bit (0)
        set ctrl, crcen crcrx
        crci
        set yp, DATA
        setn rxn, 80                ; 8 data bytes + CRC16
        rep 1, rxdone
        ev DSMP smp dat
        br !crcok dbad
        set ctrl, none
        ev DSMP smp dat             ; end bit (rxn = 0: checked, not stored)
        br !bit dbad
        irq 1
        ev DDONE note
        halt
dbad:   irq 4
        ev DDONE note
        halt
