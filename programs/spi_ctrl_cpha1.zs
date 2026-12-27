; SPI controller, CPHA=1, CPOL=-D CPOL (0/1), MSB first. Sends dmem[0..N-1] in one CS frame,
; receives N bytes into dmem[32..]. -D P=FAST|MID|SLOW picks the target part's timing table:
; the SCK rate is not a parameter anywhere; it is whatever the part's numbers allow.
.param CPOL = 0
.param P = MID
.pin sck = uo2
.pin mosi = uo3
.pin cs = uo4
.pin miso = ui3
.idle sck=$CPOL cs=1               ; idle levels while the host loads: no stray frame at power-up
.include "tables/spi_part.tbl"
.equ RT = 25ns                   ; one board/pad cycle allowance for MISO coming back
.class IDLE out lane=0
.class CSL out lane=0
.class CSH out lane=0
.class LEAD out lane=0
.class TRAIL out lane=0
.class MO out lane=0
.class SMP smp lane=0
.row LEAD  band ref=CSL   lo=$P_TCSS                   ; CS setup
.row LEAD  band ref=TRAIL lo=$P_TCL                    ; SCK idle-phase width
.row LEAD  band ref=TRAIL lo=$P_TH                     ; MOSI hold: the next change follows the leading edge
.row MO    band ref=LEAD  lo=0                         ; change MOSI with the drive (leading) edge
.row TRAIL band ref=MO    lo=$P_TSU                    ; MOSI setup to the sampling (trailing) edge
.row TRAIL band ref=LEAD  lo=$P_TCH                    ; SCK active-phase width
.row TRAIL band ref=LEAD  lo=$P_TV+RT                  ; MISO valid after the drive edge (+ our round trip)
.row SMP   band ref=TRAIL lo=0                         ; sample MISO as the trailing edge leaves the pad
.row CSH   band ref=TRAIL lo=$P_TCSH                   ; CS hold
.row CSL   band ref=CSH   lo=$P_TCSD                   ; CS deselect time
.lane 0 start=main
.dmem 0: 0x9F, 0x00, 0xA5, 0x3C

main:   set coder, msb
        set xp, 0
        set yp, 32
        ev IDLE drv1 cs
        ev IDLE drv$CPOL sck
        setn txn, 32
        setn rxn, 32
        ev CSL drv0 cs t
        rep 4, txdone
        ev LEAD tog sck
        ev MO sym mosi
        ev TRAIL tog sck
        ev SMP smp miso np
        ev CSH drv1 cs t
        halt
