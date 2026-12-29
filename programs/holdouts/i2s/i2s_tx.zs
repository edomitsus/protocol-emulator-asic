; Philips I2S transmitter, clock and word select from the receiver (hold-out #14, written
; after the isa-v1 freeze). Source: NXP UM11732 "I2S bus specification" Rev. 3.0, the reissue
; of the Philips specification (1986, rev. 1996).
; SCK ui3, WS ui4 (inputs, from the receiver = controller); SD uio1 (output).
;
; Data: two's complement, MSB first, WL bits per word, sent from the 96-byte data memory ring
; (xp wraps at 96): 16-bit words big-endian, left then right, so 24 stereo frames repeat
; until the host rewrites the ring (it may refill behind xp while the tone plays).
; Timing (UM11732 section 3.1, table 3): the receiver latches SD on the SCK rise; the
; transmitter may change SD on either edge, within 0.8 T of the rise and not in its cycle.
; Here SD changes 2 cycles after each rise (pad level), so it is valid for almost a whole
; clock. WS changes one clock before the MSB. Bits after the LSB are 0 (the
; receiver may have a longer slot). The slot must be at least WL clocks.
;
; One lane. The target latches WS on the SCK rise (spec section 3.2), so two detectors give
; "SCK rose with WS = 1" (RH) and "with WS = 0" (RL). In a left word WATCH RH is armed, in a
; right word WATCH RL: the first rise that latches the new WS level is the LSB slot of the old
; word (its bit went out after the rise before); the divert discards the event waiting for
; that rise (a divert beats a fire in the same cycle) and the new MSB goes out right after it.
; This works whether the controller changes WS on the SCK fall or just after the rise.
.param WL = 16                           ; bits per word
.param TSCK = 1000ns                     ; the controller's SCK period (the clock rate is free)
.equ TDTR = 0.8 * $TSCK                  ; table 3: tdtr <= 0.8 T from the rising edge
.pin sck = ui3
.pin ws = ui4
.pin sd = uio1
.idle sd=0
.detect SCKR pin=sck edge=rise
.detect RH   pin=sck edge=rise qual=ws:1
.detect RL   pin=sck edge=rise qual=ws:0
.class N0 note lane=0
.class D  out  lane=0
.row DMAX: D  band ref=SCKR lo=0 hi=TDTR cond=SCKR since=prev mode=if ; UM11732 table 3 note 5: SD valid within 0.8 T of the SCK rise, or the lane parks
.row DRIS: D  band ref=SCKR lo=0 cond=SCKR since=prev mode=need   ; UM11732 section 3.1: the transmitter may change SD on either edge; here just after the rise (thtr >= 0)
.row SYNC: N0 band ref=RH lo=0 cond=RH since=prev mode=need       ; start: a right-channel clock, so the first left word is whole
.lane 0 start=main

main:   set coder, msb
        set xp, 0
        setn txn, $WL                    ; armed ahead: drv0 does not consume transmit bits
        ev N0 note
        watch RL, left
pad:    ev D drv0 sd                     ; section 3.1: zeros after the LSB
        jmp pad
left:   watch RH, right                  ; (two copies of the word: 3 words from divert to MSB)
        rep 1, txdone
        ev D sym sd                      ; MSB first, one clock after the WS change
        setn txn, $WL
        jmp pad
right:  watch RL, left
        rep 1, txdone
        ev D sym sd
        setn txn, $WL
        jmp pad
