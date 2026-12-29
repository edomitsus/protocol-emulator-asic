# Hold-out #4: DALI control gear (IEC 62386-101/102 subset)

Written after the ISA freeze (tag `isa-v1`) as firmware and a timing table only: no ISA, spec
or model change. Program: `dali_gear.zs` (127 of 128 words, 9 of 20 rows, 1 lane).

## Role and pins

Control gear (the lamp-side slave) with short address 0 (`-D ADDR=n` for 0..63).
`uio0` is the bus at logic level, open drain: released for idle and for "high", pulled low to
transmit (a real bus needs the usual opto/transistor interface for the 16 V levels).
`uio7` is a scratch loopback pin and must be left unconnected (see below).

## What it does

- **Receive**: 1200 bit/s bi-phase (TE = 416.67 us), start bit, address byte, data byte, MSB
  first, stop condition (no edge for 2 TE). Frames with a bad start bit, too few bits or a 17th
  bit are ignored, and the receiver waits for 2.5 TE of quiet before listening again.
- **Addressing**: its short address (`0AAAAAAS`), broadcast (`0xFE/0xFF`) and the special
  command `0xA3` (DATA TRANSFER REGISTER).
- **Commands**: DAPC (direct arc power, `0xFF` = MASK = no change, `0` = lamp off), OFF (0x00),
  RECALL MAX (0x05), RECALL MIN (0x06), STORE DTR AS MAX LEVEL (0x2A, send-twice: the second
  copy must start within 100 ms, any other frame in between cancels it).
- **Queries** answered with a backward frame 5.5-10.5 ms after the forward frame (DALI-2
  settling window): QUERY CONTROL GEAR PRESENT (0x91, YES = 0xFF), QUERY STATUS (0x90 is not
  decoded; 0x98 QUERY CONTENT DTR answers from the DTR), QUERY LAMP POWER ON (0x93: YES when on,
  silence = NO), QUERY ACTUAL LEVEL (0xA0), QUERY MAX LEVEL (0xA1), QUERY MIN LEVEL (0xA2).
  Every other command or query: no answer.

## How the ISA does it

- **No durations in code.** After each sample a note waits 0.9 TE (past the bit boundary), then
  `watch RXE` races a timeout note `TO` (1.6 TE): an edge first is the next mid-bit edge (the
  sample row fires 0.5 TE after it, the second half of the bit); the timeout first is the stop
  condition. The bit value is the sampled second half.
- `TO` is a **slow class** (256-cycle units), so it also anchors the two windows longer than a
  16-bit age: the backward-frame settling time (row `BSET`, band 5.5-10.5 ms measured from the
  frame end, so a late reply parks instead of violating it) and the 100 ms send-twice window
  (`TWIN`).
- **Backward frame**: `set coder, manch` and a `rep` of `symod` half bits on the open-drain pin;
  row `BHALF` is an exact TE band.
- **State** lives in data memory, laid out so that the state bytes are their own query answers:
  query `0x9n` reads `dmem[64+n]` and `0xAn` reads `dmem[80+n]` through `ptrx`.
- **Byte copy without a copy instruction**: the ISA has no load/store between data memory
  bytes, so DTR -> MAX, data -> level etc. are done by sending the byte out on the scratch pin
  `uio7` (`sym`) and sampling it straight back (`smp`) into the target address.
- Lamp on/off is held in `capr` (5 / 1) and the "first copy of STORE DTR AS MAX seen" flag is
  the compare `gt` flag (`cmpc 0` sets it, since `capr` is never 0).

## Limits (what does not work)

- A subset of IEC 62386-102: no fade, no scenes, groups, power-on/failure levels, no
  INITIALISE/RANDOMISE addressing, no 24-bit (part 103) frames, no collision detection while
  transmitting. QUERY STATUS bits are not computed.
- DAPC and RECALL do not clamp to MIN/MAX, and the MAX level stored is not checked against MIN.
- QUERY LAMP POWER ON follows DAPC/OFF only (no lamp failure input).
- Needs the spare pin `uio7` for byte copies (an ISA limit: no data-memory copy instruction).
- 127 of 128 program words are used: there is no room for more commands.

## Evidence

`tests/holdouts/test_dali.py`, against the independent control-device peer, gear model and
checker in `verif/holdouts/dali/` (written by a different agent from the protocol documents):

- Short script (default): QUERY CONTROL GEAR PRESENT -> YES, DAPC 100, QUERY ACTUAL LEVEL ->
  100, a query to another address -> no answer; the checker passes (frame format, timing,
  settling window, replies against its own gear model).
- `ZS_SLOW=1`: the checker's full 14-command default script (DTR, send-twice STORE DTR AS MAX,
  RECALL MAX, OFF, broadcast, lamp power queries); all replies match the checker's gear model.
- Why-trace golden `why.txt` for one QUERY CONTROL GEAR PRESENT.

## Spec sources

Microchip DALI library documentation ("Bus Communication"), Microchip AN1465 (command tables),
Silicon Labs AN1220 and TI material quoting IEC 62386-101 timing (half bit, settling window).
IEC 62386 itself (paywalled) was not read. Row comments cite the clause they implement.
