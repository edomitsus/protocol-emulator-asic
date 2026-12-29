"""Hold-out #13 cec: HDMI-CEC follower firmware (programs/holdouts/cec) on the golden model against
the independent CEC device peer and checker in verif/holdouts/cec."""
import functools
from util_a import run, merged_trace, why_text, golden
from verif.holdouts.cec.peer import CECDevice
from verif.holdouts.cec.checker import check_cec

ADDR = 4


def decode(dmem, own=ADDR):
    """dmem from 0: per block the data byte, then EOM read eight times (0x00 / 0xFF)."""
    frames, cur, k = [], [], 0
    while k + 1 < len(dmem):
        b, e = dmem[k], dmem[k + 1]
        if e not in (0, 0xFF):
            break
        cur.append(b)
        k += 2
        if e == 0xFF:
            frames.append(cur)
            cur = []
        if k >= 96 or (b == 0 and e == 0 and dmem[k:k + 2] == [0, 0] and not any(dmem[k:])):
            break
    return [(f[0] >> 4, f[0] & 0xF, f[1:]) for f in frames if f[0] & 0xF in (own, 0xF)]


def cec(script, peer_addr=0, params=None, **kw):
    dev = CECDevice('uio0', peer_addr, script, **kw)
    p = {'ADDR': str(ADDR)}
    p.update(params or {})
    sim, chip, img, done, pr = run('cec', [dev], params=p, pull={'uio0': 'up'}, lanes=0, max_cycles=0,
                                   probe=['uio0'])
    sim.run(until=lambda s: dev.done, max_cycles=60_000_000)
    sim.run(200_000)
    assert dev.done
    got = decode(list(chip.dmem))
    tr = merged_trace(sim, pr, dev)
    r = check_cec(tr, {'chip': 'chip_uio0', 'peer': 'ext_uio0'}, chip_addrs=[ADDR], peer_addrs=[peer_addr],
                  reported=got)
    return sim, chip, img, dev, got, r


@functools.lru_cache(maxsize=None)
def basic():
    return cec([("send", ADDR, [0x8F]), ("send", 0xF, [0x36]), ("send", ADDR, []),
                ("send", ADDR, [0x47, 0x54, 0x56])])


def test_follower_ack_and_frames():
    sim, chip, img, dev, got, r = basic()
    assert r.ok, r.summary()
    assert not chip.faults and chip.err == 0
    assert got == [(0, ADDR, [0x8F]), (0, 0xF, [0x36]), (0, ADDR, []), (0, ADDR, [0x47, 0x54, 0x56])]
    ok = [s[3] for s in dev.sent]
    assert ok == [True, True, True, True]


def test_why_golden():
    sim, chip, img, dev, got, r = basic()
    assert golden('cec', why_text(chip, img))
