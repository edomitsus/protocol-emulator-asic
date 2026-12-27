; Contention guard demo: the lane drives uio3 low and parks there. If something else drives the
; pin high (a push-pull output wired to it by mistake), the guard sees the pad disagree with
; what the chip drives and releases the pin within a few cycles; uo1 (IRQ) goes high and the
; tripped mask (host address 0x3E4) says which pin. The lane itself does not need to know.
.pin p = uio3
.guard uio3
.class D out lane=0
.lane 0 start=main
main:   ev D drv0 p
        halt
