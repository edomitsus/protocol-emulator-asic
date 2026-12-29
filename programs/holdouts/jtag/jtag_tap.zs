; IEEE 1149.1 test access port, TARGET role (hold-out #2, written after the isa-v1 freeze).
; TCK ui3, TMS ui4, TDI ui5 (inputs); TDO uio0 (3-state: driven only in Shift-IR/Shift-DR).
;
; Lane 0 is the TAP controller (IEEE 1149.1 clause 6, figure 6-1): one TMS sample per TCK rise,
; the 16 states are 16 places in the code. It tells lane 1 what happened with notes:
;   IRX  entered Shift-IR (from Capture-IR or Exit2-IR); also reset/empty-scan (followed by EX)
;   SDR  entered Shift-DR (from Capture-DR or Exit2-DR)
;   CONT still in Shift-xR after this rise         EX  left Shift-xR (to Exit1-xR)
;   UPD  entered Update-IR / Update-DR
; Lane 1 is the shift path. It holds the INSTRUCTION in x (1 IDCODE, 2 DATA, 3 BYPASS) and
; the instruction register's shift stage in rxsr. A shift register longer than 16 bits is kept
; in data memory: TDO is transmitted from [capture bytes][bytes spilled from TDI], so after
; the register's length TDO repeats TDI delayed by that length, as a real shift register does.
;   IR    16 bits, capture 0x0001 (clause 7.1.1: two LSBs = 01). Opcode = IR[15:8]:
;         0x00 IDCODE (the reset value and the capture value both select it), 0x01 DATA,
;         0xFF BYPASS, every other opcode BYPASS (clause 8.1.1).
;   IDCODE 32 bits from dmem[12..15]   (clause 12.1.1, LSB = 1)
;   DATA   32 bits: captures dmem[32..35] (written by the host); TDI bits land in dmem[36..]
;   BYPASS 1 bit, captures 0 (clause 10.1.1)
; Timing: TMS/TDI sampled at the rising edge of TCK, TDO changes on the falling edge
; (clause 6.1.1 / 6.1.2). TCK rate is set by the host; see README for the measured limit.
.param TDOV = 200ns                 ; TDO valid after the TCK fall (the TAP's datasheet maximum)
.pin tck = ui3
.pin tms = ui4
.pin tdi = ui5
.pin tdo = uio0
.idle tdo=z
.detect TCKR pin=tck edge=rise
.detect TCKF pin=tck edge=fall
.class T    smp  lane=0
.class SDR  note lane=0
.class IRX  note lane=0
.class CONT note lane=0
.class EX   note lane=0
.class UPD  note lane=0
.class W    note lane=1
.class U    note lane=1
.class ACK  note lane=1
.class K    note lane=1
.class SI   smp  lane=1
.class TDO  out  lane=1
.row TDOF: TDO band ref=TCKF lo=0 cond=TCKF since=prev mode=need          ; 1149.1 6.1.2: TDO changes on the falling edge of TCK
.row TDOV: TDO band ref=TCKF lo=0 hi=$TDOV cond=TCKF since=prev mode=if    ; TDO valid within TDOV of that falling edge, or the lane parks
.row TMSR: T   band ref=TCKR lo=0 cond=TCKR since=prev mode=need exact     ; 1149.1 6.1.1: TMS sampled on the rising edge of TCK
.row TDIR: SI  band ref=TCKR lo=0 cond=TCKR since=prev mode=need exact     ; 1149.1 6.1.1: TDI sampled on the rising edge of TCK
.row EXAK: EX  band ref=ACK lo=0 cond=ACK since=self mode=need             ; lane handshake: the shift lane armed its exit vector
.row WSDR: W   band ref=SDR lo=0 cond=SDR since=prev mode=need             ; lane handshake: wait for Shift-DR
.row WUPD: U   band ref=UPD lo=0 cond=UPD since=prev mode=need             ; lane handshake: wait for Update-xR
.row WCNT: K   band ref=CONT lo=0 cond=CONT since=self mode=need           ; lane handshake: still in Shift-xR after this rise
.row TDO  before cond=TCKR since=prev       ; never silently late: TDO must change before the next rise
.row SI   before cond=TCKF since=prev       ; ...the TDI sample before the next fall
.row K    before cond=TCKF since=prev       ; ...the shift lane learns "still shifting" before the fall
.row SDR  before cond=TCKR since=prev       ; ...and the controller's notes come before the next rise
.row IRX  before cond=TCKR since=prev
.row CONT before cond=TCKR since=prev
.row EX   before cond=TCKR since=prev
.row UPD  before cond=TCKR since=prev
.lane 0 start=tap
.lane 1 start=sh
.dmem 0: 0x01, 0x00                 ; IR capture value 0x0001
.dmem 12: 0x01, 0xA0, 0xB5, 0x12    ; IDCODE 0x12B5A001: version 1, part 0x2B5A, manufacturer field 0 (even parity: not a JEDEC code, no real maker), LSB 1
.dmem 32: 0x44, 0x33, 0x22, 0x11    ; DATA capture word (host-writable)

; ---------------------------------------------------------------- lane 0: TAP controller
tap:    ev T smp tms                ; Test-Logic-Reset
        br bit, tap
rti:    ev T smp tms                ; Run-Test/Idle
        br !bit, rti
seldr:  ev T smp tms                ; Select-DR-Scan
        br bit, selir
        ev T smp tms                ; Capture-DR
        br bit, ex1dr
sdr:    ev SDR note
shdr:   ev T smp tms                ; Shift-DR
        br bit, xdr
        ev CONT note
        jmp shdr
xdr:    ev EX note
ex1dr:  ev T smp tms                ; Exit1-DR
        br bit, upd
paudr:  ev T smp tms                ; Pause-DR
        br !bit, paudr
        ev T smp tms                ; Exit2-DR
        br !bit, sdr
upd:    ev UPD note
        ev T smp tms                ; Update-DR / Update-IR
        br bit, seldr
        jmp rti
selir:  ev T smp tms                ; Select-IR-Scan
        br bit, tlrin
        ev T smp tms                ; Capture-IR
        br bit, cap0
sir:    ev IRX note
        ev CONT note                ; "this is a shift, not a reset": releases the shift lane's first TDO
shir:   ev T smp tms                ; Shift-IR
        br bit, xir
        ev CONT note
        jmp shir
xir:    ev EX note
ex1ir:  ev T smp tms                ; Exit1-IR
        br bit, upd
pauir:  ev T smp tms                ; Pause-IR
        br !bit, pauir
        ev T smp tms                ; Exit2-IR
        br !bit, sir
        jmp upd
cap0:   ev IRX note                 ; Capture-IR -> Exit1-IR: empty scan, IR keeps 0x0001 = IDCODE
        ev EX note
        jmp ex1ir
tlrin:  ev IRX note                 ; entering Test-Logic-Reset: IR := IDCODE (clause 7.2.1)
        ev EX note
        jmp tap

; ---------------------------------------------------------------- lane 1: shift path
sh:     set coder, lsb              ; 1149.1 shifts least significant bit first
tlr:    set x, 1                    ; IR := IDCODE
idle:   watch IRX, irx
        djnz i2
        set x, 1                    ; IDCODE
        set xp, 12
        set yp, 16
        setn txn, 160
        setn rxn, 128
        jmp dwait
i2:     djnz i3
        set x, 2                    ; DATA
        set xp, 32
        set yp, 36
        setn txn, 512
        setn rxn, 480
dwait:  ev W note
        watch EX, dexm
        ev ACK note
mshift: ev TDO sym tdo
        rep 3, forever
        ev SI smp tdi
        ev K note
        ev TDO sym tdo
dexm:   ev TDO rel tdo              ; Exit1-DR: TDO inactive from this falling edge
        watch SDR, dresm
        ev U note
        jmp idle
dresm:  watch EX, dexm              ; Exit2-DR -> Shift-DR: carry on where we stopped
        ev ACK note
        jmp mshift
i3:     set x, 3                    ; BYPASS
        ev W note
        watch EX, dexb
        ev ACK note
        ev TDO drv0 tdo             ; captured 0
bl:     ev SI smp tdi
        ev K note
bout:   br bit, b1
        ev TDO drv0 tdo
        jmp bl
b1:     ev TDO drv1 tdo
        jmp bl
dexb:   ev TDO rel tdo
        watch SDR, dresb
        ev U note
        jmp idle
dresb:  watch EX, dexb
        ev ACK note
        jmp bout
irx:    watch EX, tlr               ; IRX then EX (no CONT) = reset or empty scan
        set xp, 0
        set yp, 2
        setn txn, 96
        setn rxn, 80
        rxclr
        ev ACK note
        ev K note                   ; wait for CONT (Shift-IR) or be diverted by EX (reset)
ishift: ev TDO sym tdo
        watch EX, irexit
        rep 3, forever
        ev SI smp tdi
        ev K note
        ev TDO sym tdo
irexit: ev TDO rel tdo
        watch IRX, irres
        ev U note                   ; Update-IR: decode the opcode byte (last 8 bits shifted)
        cmp 0x00
        br eq, tlr
        cmp 0x01
        br eq, sdat
        set x, 3
        jmp idle
sdat:   set x, 2
        jmp idle
irres:  watch EX, irexit
        ev ACK note
        ev K note
        jmp ishift
