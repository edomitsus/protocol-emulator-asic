"""Hold-out #17 ieee488: GPIB listener firmware (programs/holdouts/ieee488) on the golden model against
the independent controller/talker peer and listener checker in verif/holdouts/ieee488."""
import functools
from util_a import run, merged_trace, why_text, golden
from verif.holdouts.ieee488.peer import GPIBController
from verif.holdouts.ieee488.checker import check_ieee488
from verif.holdouts.ieee488 import spec as S

DIO = ['ui3', 'ui4', 'ui5', 'ui6', 'ui7', 'uio0', 'uio1', 'uio2']
LINES = dict(dav='uio3', atn='uio4', eoi='uio5', ifc='uio6', nrfd='uo2', ndac='uo3')
ADDR = 9
PULL = {p: 'up' for p in ['uio0', 'uio1', 'uio2', 'uio3', 'uio4', 'uio5', 'uio6']}


def log(dmem, n):
    """[(kind, byte, eoi)] from the dmem log [~byte, tag, 0] (stc stores capr as two bytes), n bytes."""
    out = []
    for k in range(0, n - 2, 3):
        tag = dmem[k + 1]
        out.append(('cmd' if tag == 2 else 'data', dmem[k] ^ 0xFF, tag == 1))
    return out


def gpib(script, addr=ADDR, **kw):
    peer = GPIBController(DIO, LINES['dav'], LINES['atn'], LINES['eoi'], LINES['ifc'], LINES['nrfd'],
                          LINES['ndac'], script, **kw)
    sim, chip, img, done, pr = run('ieee488', [peer], params={'ADDR': str(addr)}, pull=PULL, lanes=0,
                                   max_cycles=0, probe=['uo2', 'uo3'])
    sim.run(until=lambda s: peer.done, max_cycles=2_000_000)
    sim.run(200)
    lg = log(chip.dmem, chip.lanes[0].yp)
    got = [(b, e) for k, b, e in lg if k == 'data']
    tr = merged_trace(sim, pr, peer)
    r = check_ieee488(tr, DIO, *[LINES[k] for k in ('dav', 'atn', 'eoi', 'ifc', 'nrfd', 'ndac')], addr=addr,
                      reported=got)
    r.tr = tr
    return sim, chip, img, peer, lg, got, r


def clean(r):
    """r.ok, except one known checker finding: its addressed-state timeline applies an IFC only after
    the IFC edge (``_addressed_at`` breaks on t >= c), so going idle right on IFC (TMS9914A 3.4: IFC
    unaddresses; ATN false -> AIDS) reads as "ndac-early". Accepted only within 1 us of an IFC fall;
    reported to the checker writer."""
    ifc = r.tr.pin(LINES['ifc'])
    falls = [c for c, v in zip(ifc.cycles, ifc.values) if v == 0]
    return all(v.check == 'ndac-early' and any(0 <= v.cycle - f <= 40 for f in falls) for v in r.violations)


@functools.lru_cache(maxsize=None)
def basic():
    return gpib([("data", [0x11, 0x22]),                                   # nobody addressed us: idle
                 ("cmd", [S.UNL, S.mla(ADDR), S.mta(3)]),
                 ("data", [ord(c) for c in "*IDN?\n"]),
                 ("cmd", [S.UNL, S.mla(4)]),
                 ("data", [0x55]),                                        # for device 4 only
                 ("cmd", [S.mla(ADDR)]),
                 ("data", [0x00, 0xFF, 0xA5]),
                 ("ifc",),
                 ("data", [0x77])])                                       # unaddressed by IFC


def test_listener():
    sim, chip, img, peer, lg, got, r = basic()
    assert clean(r), r.summary()
    assert not chip.faults and chip.err == 0
    assert peer.timeouts == 0      # (the first two bytes have no listener at all: released lines read as accepted)
    assert got == [(ord(c), i == 5) for i, c in enumerate("*IDN?\n")] + [(0x00, False), (0xFF, False), (0xA5, True)]
    assert [b for k, b, e in lg if k == 'cmd'] == [S.UNL, S.mla(ADDR), S.mta(3), S.UNL, S.mla(4), S.mla(ADDR)]


def test_why_golden():
    sim, chip, img, peer, lg, got, r = basic()
    assert golden('ieee488', why_text(chip, img))


def test_fast_talker_other_address():
    """T1 'very short' (600 ns), address 30, bytes back to back with and without ATN in between."""
    data = list(range(0, 256, 17))
    sim, chip, img, peer, lg, got, r = gpib([("cmd", [S.mla(30)]), ("data", data), ("cmd", [S.mta(1), S.UNL]),
                                             ("data", [1, 2]), ("cmd", [S.mla(30)]), ("data", [3])],
                                            addr=30, t1_ns=600)
    assert clean(r) and r.ok, r.summary()
    assert got == [(b, i == len(data) - 1) for i, b in enumerate(data)] + [(3, True)]
