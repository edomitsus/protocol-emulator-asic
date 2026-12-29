"""Reference GPIB listener (chip side) for the self-tests.

Acceptor handshake states and messages as in the TMS9914A manual (table
3-3): AIDS (NRFD, NDAC released), ANRS (both true), ACRS (NRFD released),
ACDS (both true, byte taken), AWNS (NDAC released) -> ANRS on DAV false.
Active when ATN is true or addressed (MLA; UNL and IFC unaddress).

Knobs (defects): ``atn_delay`` (cycles before leaving AIDS), ``ready_cyc``,
``accept_cyc``, ``ready_early`` (releases NRFD while DAV is true),
``ndac_first`` (releases NDAC without asserting NRFD), ``no_unl``,
``never_accept``, ``skip_ndac`` (leaves NDAC released when ready),
``reassert_ndac`` (pulls NDAC true again in AWNS while DAV is still true).
"""
from verif.holdouts.common import Peer
from verif.holdouts.ieee488 import spec as S


class RefListener(Peer):
    def __init__(self, dio, dav, atn, eoi, ifc, nrfd, ndac, *, addr, atn_delay=2, ready_cyc=8, accept_cyc=8,
                 ready_early=False, ndac_first=False, no_unl=False, never_accept=False, skip_ndac=False, ignore_ifc=False,
                 reassert_ndac=False):
        super().__init__([nrfd, ndac])
        self.dio, self.dav, self.atn, self.eoi, self.ifc, self.nrfd, self.ndac = dio, dav, atn, eoi, ifc, nrfd, ndac
        self.addr = addr
        self.k = dict(atn_delay=atn_delay, ready=ready_cyc, accept=accept_cyc)
        self.ready_early, self.ndac_first, self.no_unl = ready_early, ndac_first, no_unl
        self.never_accept, self.skip_ndac = never_accept, skip_ndac
        self.ignore_ifc = ignore_ifc
        self.reassert_ndac = reassert_ndac
        self.state, self.t, self.addressed = "AIDS", 0, False
        self.received = []
        self.out = (1, 1)

    def step(self, n, rd):
        if n == 0:
            return {self.nrfd: 1, self.ndac: 1}
        if rd(self.ifc) == 0 and not self.ignore_ifc:
            self.addressed = False
        atn = rd(self.atn) == 0
        dav = rd(self.dav) == 0
        active = atn or self.addressed
        self.t += 1
        st = self.state
        if not active and st not in ("ACDS",):
            self.state, self.t = "AIDS", 0
        elif st == "AIDS" and active:
            if self.t >= self.k["atn_delay"]:
                self.state, self.t = "ANRS", 0
        elif st == "ANRS" and self.t >= self.k["ready"] and not dav:
            self.state, self.t = "ACRS", 0
        elif st == "ACRS" and dav:
            self.state, self.t = "ACDS", 0
            byte = sum((1 - rd(p)) << i for i, p in enumerate(self.dio))
            eoi = rd(self.eoi) == 0
            if atn:
                if byte == S.mla(self.addr):
                    self.addressed = True
                elif byte == S.UNL and not self.no_unl:
                    self.addressed = False
            else:
                self.received.append((byte, eoi))
        elif st == "ACDS" and self.t >= self.k["accept"] and not self.never_accept:
            self.state, self.t = "AWNS", 0
        elif st == "AWNS" and not dav:
            self.state, self.t = "ANRS", 0
        nr, nd = {"AIDS": (1, 1), "ANRS": (0, 0), "ACRS": (1, 0), "ACDS": (0, 0), "AWNS": (0, 1)}[self.state]
        if self.state == "ACRS" and self.skip_ndac:
            nd = 1
        if self.state == "ACDS" and self.ready_early and self.t > 2:
            nr = 1
        if self.state == "ACDS" and self.ndac_first and self.t > 2:
            nr, nd = 1, 1
        if self.state == "AWNS" and self.reassert_ndac and self.t >= 1 and dav:
            nd = 0
        return {self.nrfd: nr, self.ndac: nd}
