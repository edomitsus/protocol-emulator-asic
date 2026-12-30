# Hold-out #1: `sdcard_sd`, SD card host (SD bus mode, 1-bit)

Firmware only, written after the `isa-v1` freeze. Checked against the independent SD card peer
and checker in `verif/holdouts/sdcard_sd/` (HOLDOUT-CHECKER); test `tests/holdouts/test_sdcard_sd.py`.

- **Role / rate:** host. CLK on `uo2`, CMD on `uio0` (pull-up), DAT0 on `uio1` (pull-up).
  Identification clock 400 kHz by default (`-D F=...`, tested at 100, 300 and 400 kHz). The clock
  half period is rounded up to whole chip cycles (38 + 38 cycles = 395 kHz at 30 MHz), and the
  NCR maximum counts that real period.
- **Size:** 124 program words, 12 rows (2 with a maximum), 13 classes, lanes 0 and 1.
- **What works:** 74+ power-up clocks, CMD0, CMD8 (R7), CMD55 + ACMD41 polled until the OCR
  busy bit is set, CMD2 (R2, CID with CRC7 over CID[127:8] via `crcskip 7`), CMD3 (R6), CMD7
  with the card's RCA, CMD16 (block length 8), CMD17 with the data block on DAT0 checked by
  CRC16 on lane 1 (including a block whose start bit arrives while R1 is still on CMD: at the
  guaranteed 30 MHz clock this case needs F <= 300 kHz; at 400 kHz lane 1 starts sampling too late
  and flags a CRC16 error, irq 4, instead of reporting the block; it passed at 400 kHz with a
  40 MHz clock).
  CRC7 is appended by the chip on every command and checked on every R1/R6/R7/R2.
- **How:** the command script lives in data memory as `FF + 5 bytes` per command (the FF gives
  the 8 clocks NCC/NRC). Lane 0 samples its own CMD line while sending (loopback), so the
  header byte it just put on the wire selects the response type: no type table. The RCA in R6
  is received straight into CMD7's argument bytes. Lane 1 samples DAT0 at lane 0's clock rises
  (rows anchored on another lane's class). Timeouts are table rows: no response within NCR
  parks lane 0 at row `NCR`; no read data within NAC (`-D NACMS`, default 100 ms, a slow
  class) parks lane 1 at row `NAC`. STATUS names the row.
- **Limits (honest):** SDSC only: an SDHC card ignores CMD16 and sends 512 bytes, which do
  not fit the 96-byte data memory (C5). No busy wait after CMD7's R1b, no check of R1 status
  bits, NID (exactly 5 clocks for CMD2/ACMD41) is not separated from NCR (one row covers both),
  no ACMD41 1 s timeout (longer than the 419 ms slow-class span), no writes, no 4-bit bus.
  Version 1.x cards (no CMD8 response) park at `NCR` instead of falling back.
- **Spec sources:** SD Physical Layer Simplified Specification (formats, CRC7/CRC16,
  initialisation); timing names NCR/NID/NAC/NCC/NRC and tWL/tWH/tISU/tIH as in the SD
  physical layer specification's command-timing and bus-timing tables.
- **why.txt:** binding row of every fired event (clock edges summarised in the histogram).
