; Atmel PDI (Program and Debug Interface), target role (hold-out #20, written after the isa-v1
; freeze). Source: Atmel 8331F "XMEGA AU Manual", chapter 32 (sections cited per line).
; PDI_CLK ui3 (input), PDI_DATA uio0. Scratch pins, leave unconnected: uio1-uio4 (p0-p3, the
; instruction's low nibble), uio5 (zr, held 0), uio6 (md, instruction bit 6), uio7 (m2, ST flag).
;
; Frames (32.3.3): start, 8 data bits LSB first, even parity, 2 stops. Parity is a 1-bit CRC
; (poly 1): fed from receive it must end at 0; on transmit `append` sends it.
; Data space: a 16-byte window. Direct and pointer addresses decode their low 4 bits only
; (dmem MEM + (addr & 15)); *(ptr++) bursts continue linearly through dmem.
; The pointer is xp (reads) and yp (writes): both are set together by LDS, STS and ST ptr.
; Instruction decode: Cmd = bits 7:5, by shifting 5 zeros into rxsr and a djnz chain. The low
; nibble (sizes) is parked on p0-p3 by transmitting the stored instruction byte onto them, and
; read back by sampling the pins: no data memory reads needed in the gaps between host frames.
; KEY (32.5.3): the 8 key frames are fed to a CRC-32 (the partner lane's profile, crci alt)
; and compared with the signature of the correct key (residue below).
.pin clk = ui3
.pin d = uio0
.pin p0 = uio1
.pin p1 = uio2
.pin p2 = uio3
.pin p3 = uio4
.pin zr = uio5
.pin md = uio6
.pin m2 = uio7
.idle d=z p0=0 p1=0 p2=0 p3=0 zr=0 md=0 m2=0
.equ MEM = 0                ; 16-byte data window, bursts run on to 36
.equ CSB = 48               ; 48 STATUS, 49 RESET, 50 CTRL (control/status registers, 32.7)
.equ IB = 52                ; instruction byte (spilled here); 53 = LO, the first operand byte
.equ LO = 53
.equ RJ = 64                ; REPEAT count (scratch)
.equ KJ = 37                ; KEY scratch: 11 spills end exactly at CSB
.equ GJ = 68                ; guard-time scratch (16 bytes)
.equ Z0 = 84                ; constant zero byte
.crc 0 poly=1 width=1                                   ; even parity
.crc 1 poly=0x04C11DB7 width=32 residue=0xFF6291D6      ; CRC-32 of the 8 KEY frames (96 bits: start, data, parity, stops)
.dmem 48: 0, 0, 0
.dmem 84: 0
.detect CKR pin=clk edge=rise
.detect CKF pin=clk edge=fall
.class S  smp  lane=0
.class T  out  lane=0
.class G  smp  lane=0
.class D  smp  lane=0
.class P  out  lane=0
.class Z  note lane=0
.class E  smp  lane=0
.class Q  out  lane=0
.row TMAX: T band ref=CKF lo=0 hi=200ns cond=CKF since=prev mode=if ; 32.3.4: drive in the CLK low phase, or park
; (TMAX was 150 ns = 6 cycles at 40 MHz; 200 ns keeps 6 cycles at the guaranteed 30 MHz, far inside the >= 700 ns low phase)
.row SMP:  S band ref=CKR lo=0 cond=CKR since=prev mode=need    ; 32.3.4 / fig. 32-6: sample at the rising edge
.row TOUT: T band ref=CKF lo=0 cond=CKF since=prev mode=need    ; 32.3.4: change data at the falling edge
.row GRD:  G band ref=CKF lo=0 cond=CKF since=prev mode=need    ; 32.3.7: count IDLE bits for the guard time
.row FAST: D band ref=prev lo=0                                 ; scratch-pin samples
.row PST:  P band ref=prev lo=0                                 ; scratch-pin drives
.row RET:  Z band ref=prev lo=0                                 ; computed return
.row PIN:  E band ref=prev:out lo=0                             ; read back a scratch pin just driven
.row LBO:  Q band ref=prev:smp lo=0                             ; next looped-back bit after its read
.lane 0 start=init
.lane 1 start=l1                         ; never started (.run): only holds the KEY CRC-32 profile
.run 1

repeat: set yp, RJ                       ; 32.5.6.8: count (1-byte count only)
        watch Z, rp1
        jmp rx
rp1:    movx                             ; x := count, used by the next LD/ST *(ptr++)
idle:   set yp, IB                       ; the instruction byte spills to IB
        watch Z, inst                    ; x = 0 here unless REPEAT set it
; ---- receive one frame; returns with note Z (callers arm WATCH Z at their continuation).
; The data byte spills to dmem[yp++].
rx:     ev S smp d                       ; IDLE bits until a start bit
        br bit, rx
        rxclr
        setn rxn, 8
        crci
        rep 1, rxdone
        ev S smp d                       ; data bits 0..7
        ev S smp d                       ; parity
        br !crcok, err                   ; 32.3.6: parity error
        ev S smp d                       ; stop 1
        br !bit, brk                     ; low: taken as a BREAK (32.3.3: >= 12 low bits)
        ev S smp d                       ; stop 2 (not checked)
        ev Z note
brk:    ev S smp d                       ; wait for the end of the BREAK
        br !bit, brk
        jmp idle
err:    watch Z, err                     ; 32.5.4: ERROR, frames ignored until a BREAK
        jmp rx
; ---- instruction (32.5.6, fig. 32-14)
inst:   cmp 0x64                         ; ST *(ptr++), size 1
        br eq, stj
        cmp 0x24                         ; LD *(ptr++), size 1
        br eq, ldj
        ptrx CSB                         ; LDCS: xp := CSB + a
        ptry CSB                         ; STCS: the value spills to CSB + a
        setn rxn, 5
        rep 1, rxdone
        ev D smp zr                      ; rxsr := Cmd
        movx
        br xz, ls                        ; 0 LDS
        djnz i2
        jmp idle                         ; 1 LD, other pointer modes and sizes: not supported
i2:     djnz i3
        jmp ls                           ; 2 STS
i3:     djnz i4
        jmp st                           ; 3 ST (ptr)
i4:     djnz i5
        jmp tx                           ; 4 LDCS: one byte from CSB + a (x = 0)
i5:     djnz i6
        jmp repeat                       ; 5 REPEAT
i6:     djnz key                         ; 7 KEY
        watch Z, idle                    ; 6 STCS: the value byte spills to CSB + a
        jmp rx
; ---- LDS / STS / ST ptr: the first address byte spills to LO, the rest are ignored
st:     ev P drv1 m2                     ; ST ptr (4-byte pointer only)
        set xp, Z0                       ; a zero byte: SizeB - 1 = 0, so x ends at 0
        jmp lsx
ls:     ev P drv0 m2
        set xp, IB
lsx:    setn txn, 7
        ev P sym p0                      ; SizeB - 1 onto p1 p0
        ev P sym p1
        rep 1, txdone
        ev P sym md                      ; bits 2..6: md := bit 6 (0 LDS, 1 STS)
ad:     set yp, LO                       ; (dispatch pointed yp at CSB + a)
        watch Z, a1
        jmp rx
a1:     set x, 3                         ; 4-byte addresses only: 3 more bytes, ignored
a2:     watch Z, a2b
        jmp rx
a2b:    djnz a2
a3:     setn rxn, 8
        ev D smp p0
        ev D smp p1
        rep 1, rxdone
        ev D smp zr
        movx                             ; x := SizeB - 1
; ---- pointer := MEM + (LO & 15) (32.6.2: LSB first), LO looped back through scratch pin p2
lor:    set xp, LO
        setn txn, 4
        setn rxn, 8
        rep 2, txdone
        ev Q sym p2                      ; LO bits 0..3
        ev E smp p2
        rep 1, rxdone
        ev D smp zr                      ; rxsr := LO & 15
        ptrx MEM
        ptry MEM
        ev D smp m2
        br bit, idle                     ; ST ptr: done (x = 0)
        ev D smp md
        br !bit, tx                      ; LDS: reply
sti:    watch Z, si2                     ; STS data / ST *(ptr++): x + 1 bytes spill to yp
        jmp rx
si2:    br xz, idle
        djnz sti
        jmp sti
stj:    ev P drv1 md                     ; ST *(ptr++): pointer from LO, then sti
sj2:    ev P drv0 m2
        jmp lor
ldj:    ev P drv0 md                     ; LD *(ptr++): pointer from LO, then tx
        jmp sj2
; ---- reply: x + 1 bytes from xp, after the guard time (32.3.7: GUARDTIME default 128)
tx:     set ctrl, crcen append
        set yp, GJ
        setn rxn, 128
        rep 1, rxdone
        ev G smp zr                      ; 128 IDLE bits
tb:     ev T drv0 d                      ; start
        crci
        setn txn, 8
        rep 1, txdone
        ev T sym d                       ; data bits 0..7, then the parity bit
        ev T drv1 d                      ; 2 stops
        ev T drv1 d
        br xz, txe
        djnz tb
        jmp tb
txe:    ev T rel d                       ; 32.3.7: back to RX
init:   set coder, lsb                   ; 32.3.3: bit 0 first
        set ctrl, crcen crcrx
        jmp idle
; ---- KEY: 8 frames into the CRC-32 signature; match sets STATUS.NVMEN (32.7.1)
key:    crci alt
        set yp, KJ                       ; the key frames spill to 37..47
        set x, 8
k1:     ev S smp d                       ; key bytes back to back (IDLE bits would enter the signature)
        br bit, k1
        setn rxn, 11
        rep 1, rxdone
        ev S smp d                       ; data, parity, 2 stops
        djnz k1
        br !crcok, idle
        capset 2                         ; (yp = CSB after the 11 spills)
        stc                              ; STATUS := 0x02
        jmp idle
l1:     halt
