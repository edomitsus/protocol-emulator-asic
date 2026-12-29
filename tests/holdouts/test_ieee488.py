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
    assert r.ok, r.summary()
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
    assert r.ok, r.summary()
    assert got == [(b, i == len(data) - 1) for i, b in enumerate(data)] + [(3, True)]


def test_slow_talker_dav_hold():
    """The talker keeps DAV true 3 us after NDAC goes false: the listener must not re-assert NDAC
    until DAV is false (AWNS -> ANRS only on DAV false; checker check ndac-reassert)."""
    sim, chip, img, peer, lg, got, r = gpib([("cmd", [S.mla(ADDR)]), ("data", [0x12, 0x34, 0x56]),
                                             ("cmd", [S.UNL]), ("data", [0x99])], dav_hold_ns=3000)
    # (the trailing byte for nobody keeps the trace going past our idle release: the checker's idle
    # intervals are half-open and end at the last change, so a release that IS the last change reads
    # as ndac-early)
    assert r.ok, r.summary()
    assert got == [(0x12, False), (0x34, False), (0x56, True)]
