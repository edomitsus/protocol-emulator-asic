; One CAN 2.0A node on lane $L. Parameters: S (suffix), L (lane), TX, RX (pins), BASE (dmem frame).
; Host puts the frame's bit stream SOF..DATA (19 + 8*DLC bits, MSB first) at dmem[BASE..] and its
; length in bits at dmem[BASE+15]... (the length is passed as -D NBITS$S for this demo).
; Bit timing (pad level): BIT per bit, sample point SP after the bit start, SJW resync limit.
.detect FE$S pin=$RX edge=fall                      ; recessive -> dominant edge on the bus
.class SOF$S out lane=$L
.class TXB$S out lane=$L
.class SMP$S smp lane=$L
.row SOF$S band   ref=FE$S lo=11*BIT                              ; bus idle: no dominant edge for 11 bits
.row SOF$S follow ref=FE$S cond=FE$S since=prev                   ; someone else's SOF: hard sync, join
.row SMP$S band   ref=prev:out lo=SP-SJW hi=SP+SJW                 ; resynchronisation limit
.row SMP$S prefer ref=FE$S lo=SP cond=FE$S since=prev mode=if     ; edge in this bit: sample SP after it
.row SMP$S prefer ref=prev:out lo=SP cond=FE$S since=prev mode=unless ; no edge: SP after our bit start
.row TXB$S band   ref=SMP$S lo=BIT-SP hi=BIT-SP                   ; next bit starts phase-segment-2 after the sample
.lane $L start=node$S

node$S:  set coder, msb stuff k=5
         set ctrl, crcen crcrx append arb
         crci
         set xp, $BASE
         set yp, $BASE+32
         setn txn, $NBITS
         setn rxn, 19                ; header bits SOF..DLC
         ev SOF$S sym $TX t
         ev SMP$S smp $RX
         rep 2, txdone|arb
         ev TXB$S sym $TX
         ev SMP$S smp $RX
         br arb lost$S
         set coder, msb              ; delimiter, ACK and EOF are not stuffed
         ev TXB$S drv1 $TX           ; CRC delimiter
         ev SMP$S smp $RX
         ev TXB$S drv1 $TX           ; ACK slot: we send recessive...
         ev SMP$S smp $RX
         br bit noack$S              ; ...and someone must have pulled it dominant
         set x, 11                   ; ACK delimiter + EOF + intermission
         rep 2, x
         ev TXB$S drv1 $TX
         ev SMP$S smp $RX
         irq 1                       ; frame sent and acknowledged
         halt
noack$S: irq 4
         halt
lost$S:  rep 2, rxdone               ; finish receiving the header, staying recessive
         ev TXB$S drv1 $TX
         ev SMP$S smp $RX
         rxnib 15                    ; remaining data bits = 8*DLC + 15 CRC bits
         rep 2, rxdone
         ev TXB$S drv1 $TX
         ev SMP$S smp $RX
         br !crcok bad$S             ; CRC over SOF..CRC must leave a zero remainder
         set coder, msb
         ev TXB$S drv1 $TX           ; CRC delimiter
         ev SMP$S smp $RX
         ev TXB$S drv0 $TX           ; ACK the winner
         ev SMP$S smp $RX
         set x, 11
         rep 2, x
         ev TXB$S drv1 $TX
         ev SMP$S smp $RX
         irq 2                       ; lost arbitration, received and acknowledged the winner
         jmp node$S                  ; retry our own frame
bad$S:   irq 8
         halt
