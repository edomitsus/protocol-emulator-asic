# SPDX-License-Identifier: Apache-2.0
"""Fake UART peer, written from the async serial frame definition, not from our RTL.

Frame (8N1), as described e.g. in the TI PC16550D datasheet:
  - line idles at logic 1 (mark)
  - start bit: one bit time of logic 0
  - 8 data bits, least significant bit first
  - stop bit: at least one bit time of logic 1
A receiver detects the 1->0 start edge and samples each bit at its middle.

Timing is in simulation time derived from the baud rate, so a wrong clock
divider in the DUT shows up as sampling errors or a failed bit-period check.
"""

from cocotb.triggers import FallingEdge, Timer, with_timeout


class UartRx:
    def __init__(self, signal, baud):
        self.sig = signal
        self.bit_ps = 1e12 / baud

    async def _wait(self, bits):
        await Timer(round(bits * self.bit_ps), unit="ps")

    async def recv_byte(self, timeout_bits=40):
        """Wait for a start bit and return the decoded byte. Raises on framing error."""
        if int(self.sig.value) == 0:
            raise AssertionError("line not idle (low) when receive started")
        await with_timeout(FallingEdge(self.sig), round(timeout_bits * self.bit_ps), "ps")
        await self._wait(0.5)
        if int(self.sig.value) != 0:
            raise AssertionError("false start bit: line high at mid start bit")
        value = 0
        for i in range(8):
            await self._wait(1)
            value |= int(self.sig.value) << i
        await self._wait(1)
        if int(self.sig.value) != 1:
            raise AssertionError("framing error: stop bit is 0")
        return value
