; Philips I2S transmitter, clock and word select from the receiver (hold-out #14, written
; after the isa-v1 freeze). Source: Philips "I2S bus specification" (1986, rev. June 1996).
; SCK ui3, WS ui4 (inputs, from the receiver/controller); SD uio1 (output).
;
; Data: two's complement, MSB first, WL bits per word, sent from the 96-byte data memory ring
; (xp wraps at 96): 16-bit words big-endian, left then right, so 24 stereo frames repeat
; until the host rewrites the ring (it may refill behind xp while the tone plays).
; Timing (spec, "Timing" and fig. 3): the transmitter changes SD on the falling edge of SCK
; and the receiver latches on the rising edge; WS changes one clock before the MSB, so the
; MSB goes out on the first SCK fall after the WS change. Bits after the LSB are 0 (the
; receiver may have a longer slot); if the slot is shorter than WL the word is cut (the
; spec's "LSB lost" rule for a transmitter with more bits than the receiver).
;
; One lane. WATCH WSE (both WS edges, filtered: seen 4 cycles after the pad edge, so the LSB
; of the old word, sent on the same SCK fall, has fired) restarts the word.
.param WL = 16                           ; bits per word
.param TSCK = 1000ns                     ; the receiver's SCK period (the clock rate is free)
.equ TDTR = 0.8 * $TSCK                  ; spec "Timing", transmitter: tdtr <= 0.8 T
.pin sck = ui3
.pin ws = ui4
.pin sd = uio1
.idle sd=0
.detect SCKF pin=sck edge=fall
.detect WSF  pin=ws edge=fall filter
.detect WSE  pin=ws edge=any filter
.class N0 note lane=0
.class N  note lane=0
.class D  out  lane=0
.row DOUT: D  band ref=SCKF lo=0 hi=TDTR cond=SCKF since=prev mode=if ; I2S spec timing: tdtr after the falling SCK edge, max 0.8 T
.row DFAL: D  band ref=SCKF lo=0 cond=SCKF since=prev mode=need   ; I2S spec fig. 3: the transmitter changes SD on the falling edge of SCK
.row SYNC: N0 band ref=WSF lo=0 cond=WSF since=prev mode=need     ; start at a left word (WS = 0, spec "Word select")
.row WORD: N  band ref=WSE lo=0 cond=WSE since=prev mode=need     ; WS changed: the next SCK fall carries the MSB
.lane 0 start=main
.dmem 0: 0x00, 0x00, 0x00, 0x00

main:   set coder, msb
        set xp, 0
        ev N0 note                       ; first WS fall: a left word starts
        watch WSE, word
        jmp go
word:   ev N note
go:     setn txn, $WL
        rep 1, txdone
        ev D sym sd
pad:    ev D drv0 sd
        jmp pad
