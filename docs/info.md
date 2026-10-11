<!---

This file is used to generate your project datasheet. Please fill in the information below and delete any unused
sections.

You can also include images in this folder and reference them in the markdown. Each image must be less than
512 kb in size, and the combined size of all images must be less than 1 MB.
-->

## How it works

Current revision is a flow-check design: a fixed 8N1 UART transmitter at 115200 baud from a 40 MHz clock.
It will be replaced by the reprogrammable protocol emulator.

All inputs pass through a two-flop synchronizer. A rising edge on START (uio[0]) latches DATA (ui[7:0]) and
sends one frame on TX (uo[0]): start bit, 8 data bits LSB first, stop bit. BUSY (uo[1]) is high for the frame.
START is ignored while BUSY.

## How to test

Set DATA, then raise START for at least 3 clock cycles. Read TX with a 115200 8N1 serial receiver.

## External hardware

A USB-serial adapter or the demo board microcontroller's UART RX on uo[0].
