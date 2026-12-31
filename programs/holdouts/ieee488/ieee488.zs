; IEEE 488 (GPIB) listener with the acceptor handshake. Hold-out #17 (docs/holdouts.md), written
; after the isa-v1 freeze, firmware only.
; Spec (IEEE 488.1 is paywalled): TI TMS9914A GPIB Controller Data Manual (1982): section 3.2 /
; figure 3-2 / table 3-3, acceptor handshake states AIDS ANRS ACRS ACDS AWNS; section 3.4, listener
; addressed by MLA and unaddressed by UNL or IFC; section 4.4.5, td14 ATN -> NDAC true <= 195 ns
; (IEEE 488's 200 ns as widely quoted). Codes MLA = 0x20|addr, UNL = 0x3F from common GPIB docs.
;
; Pins (logic side of SN75160B / SN75161B transceivers; every GPIB line is true when LOW):
; DIO1-5 = ui3-ui7, DIO6-8 = uio0-uio2, DAV uio3, ATN uio4, EOI uio5, IFC uio6 (inputs);
; NRFD uo2, NDAC uo3 (outputs: 0 = true, 1 = false, into the transceiver).
; Parameter ADDR = primary address (0-30).
;
; The program counter is the interface state:
;   idle      AIDS, not addressed and ATN false: both lines false (released);
;   un/acrs   taking part because ATN is true (every device takes command bytes): WATCH on
;             "ATN went false" -> idle;
;   addressed after MLA: WATCH on "IFC" -> back to idle (or to un if ATN is true).
; The ATN response is one waiting event (NA, NDAC true) whose row follows the ATN falling edge:
; pad to pad 4 cycles = 133 ns at the guaranteed 30 MHz (100 ns at 40 MHz).
; Handshake per byte: ACRS (NRFD false) -> DAV true -> ACDS (NRFD true), read DIO8..1 (MSB first:
; the stored byte is the INVERTED byte, as on the wire) and ATN, EOI -> decide addressing -> AWNS
; (NDAC false) -> DAV false -> ANRS (NDAC true) -> ACRS. Addressing is decided while NDAC still
; holds the talker, so the WATCH is armed before ATN can go false.
; Log in dmem from 0: [~byte, tag, 0] per byte taken (stc writes capr as two bytes), tag 0 = data, 1 = data with EOI, 2 = command.
.param ADDR = 9
.equ MLAI = 255 - 32 - $ADDR         ; MLA (0x20 + ADDR) as read: inverted
.equ UNLI = 255 - 63                 ; UNL (0x3F) inverted
.pin dio1 = ui3
.pin dio2 = ui4
.pin dio3 = ui5
.pin dio4 = ui6
.pin dio5 = ui7
.pin dio6 = uio0
.pin dio7 = uio1
.pin dio8 = uio2
.pin dav = uio3
.pin atn = uio4
.pin eoi = uio5
.pin ifc = uio6
.pin nrfd = uo2
.pin ndac = uo3
.idle uio0=z uio1=z uio2=z uio3=z uio4=z uio5=z uio6=z nrfd=1 ndac=1

.detect DAVF pin=dav edge=fall
.detect DAVR pin=dav edge=rise
.detect ATNF pin=atn edge=fall
.detect ATNR pin=atn edge=rise
.detect IFCF pin=ifc edge=fall
.class NA   out lane=0              ; ATN true: NDAC true (ATN response)
.class DT   out lane=0              ; DAV true: NRFD true (ACRS -> ACDS)
.class DF   out lane=0              ; DAV false: NDAC true (AWNS -> ANRS)
.class O    out lane=0              ; other line changes (no timing constraint)
.class S    smp lane=0              ; reads
.class AR   note lane=1             ; ATN went false
.class IF   note lane=2             ; IFC went true

.row NAB:  NA  band ref=ATNF lo=0 cond=ATNF since=prev mode=need     ; TMS9914A td14: NDAC true <= 195 ns after ATN true (IEEE 488: 200 ns)
.row DTB:  DT  band ref=DAVF lo=0 cond=DAVF since=prev mode=need     ; table 3-3: ACRS -> ACDS on DAV true
.row DFB:  DF  band ref=DAVR lo=0 cond=DAVR since=prev mode=need     ; table 3-3: AWNS -> ANRS on DAV false
.row ARB:  AR  band ref=ATNR lo=0 cond=ATNR since=prev mode=need     ; (lane 1)
.row IFB:  IF  band ref=IFCF lo=0 cond=IFCF since=prev mode=need     ; (lane 2) section 3.4: IFC unaddresses
.lane 0 start=main
.lane 1 start=l1
.lane 2 start=l2

main:   set coder, msb
        set yp, 0
idle:   unwatch
        ev O drv1 ndac              ; AIDS: RFD and DAC true (lines released)
        ev O drv1 nrfd
        ev NA drv0 ndac             ; ATN true
un:     watch AR, idle              ; taking part only while ATN is true
acrs:   ev O drv1 nrfd              ; ACRS: ready for data
        ev DT drv0 nrfd             ; DAV true: ACDS
        rxclr
        setn rxn, 8
        ev S smp dio8
        ev S smp dio7
        ev S smp dio6
        ev S smp dio5
        ev S smp dio4
        ev S smp dio3
        ev S smp dio2
        ev S smp dio1               ; byte complete: spilled to dmem
        ev S smp atn                ; (rxn = 0 now: only sets bit)
        br !bit, cmd
        ev S smp eoi
        capset 0
        br bit, tag
        capset 1                    ; EOI true with this byte
tag:    stc
        jmp acc
cmd:    capset 2
        stc
        cmp MLAI
        br !eq, cmd2
        watch IF, ifcu              ; MLA: addressed
        jmp acc
cmd2:   cmp UNLI
        br !eq, acc
        watch AR, idle              ; UNL: unaddressed
acc:    ev O drv1 ndac              ; AWNS: data accepted
        ev DF drv0 ndac             ; DAV false: ANRS
        jmp acrs
ifcu:   setn rxn, 0                 ; IFC while addressed
        ev S smp atn
        br bit, idle                ; ATN false: idle
        ev O drv0 ndac              ; ATN true: still taking part, not addressed
        jmp un

l1:     rep 1, forever
        ev AR note
        halt
l2:     rep 1, forever
        ev IF note
        halt
