; Two CAN nodes (500 kbit/s) on lanes 0 and 1, both on one bus through transceivers:
; node A: TX uo2 / RX ui3, frame at dmem[0..]; node B: TX uo3 / RX ui4, frame at dmem[16..].
; Both start at the same moment; the lower identifier wins arbitration bit by bit; the loser
; stays recessive, receives and ACKs the winner's frame, then retries and sends its own.
; Frames are given as packed bit streams (SOF..DATA, MSB first) by -D FA=.. FB=.. NA=.. NB=..
.idle uo2=1 uo3=1                ; transceiver TXD high = recessive while loading
.equ BIT = 2us
.equ SP = 1.5us
.equ SJW = 200ns
.include "tables/can_node.inc" S=_A L=0 TX=uo2 RX=ui3 BASE=0 NBITS=$NA
.include "tables/can_node.inc" S=_B L=1 TX=uo3 RX=ui4 BASE=16 NBITS=$NB
.crc 0 poly=0x4599 width=15 init=zeros residue=0
.crc 1 poly=0x4599 width=15 init=zeros residue=0
.dmem 0: $FA
.dmem 16: $FB
