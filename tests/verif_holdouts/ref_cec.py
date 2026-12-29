"""Reference "chip side" for the CEC self-tests.

The chip side is a second :class:`verif.holdouts.cec.peer.CECDevice` (as in
the PJDL self-tests, peer and reference share the codec).  Independence comes
from the hand-built waveform tests in ``test_cec.py``, which pin the checker
to the figures of ST RM0041 §24 without using the device model, and from
sigrok's ``cec`` decoder.
"""
from verif.holdouts.cec.peer import CECDevice


def RefCEC(pin, addr, script=(), **kw):
    return CECDevice(pin, addr, script, **kw)
