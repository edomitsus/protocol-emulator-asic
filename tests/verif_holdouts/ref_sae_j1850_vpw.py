"""Reference chip side for the J1850 VPW self-tests: a second
:class:`verif.holdouts.sae_j1850_vpw.peer.J1850Node` (shared codec, as for
`pjdl` and `cec`).  Independence comes from the hand-built waveform test and
the known OBD-II request ``68 6A F1 01 00`` whose CRC byte 0x17 is widely
published (the CRC routine is also checked by the $C4 residue rule).
"""
from verif.holdouts.sae_j1850_vpw.peer import J1850Node


def RefNode(pin, script=(), **kw):
    return J1850Node(pin, script, **kw)
