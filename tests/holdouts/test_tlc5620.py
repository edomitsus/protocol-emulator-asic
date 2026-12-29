"""Hold-out #23 tlc5620: TLC5620 DAC firmware (programs/holdouts/tlc5620) on the golden model against the
independent host peer and DAC checker in verif/holdouts/tlc5620. The DAC outputs are data-memory
registers [code, RNG] per DAC; the test watches them every cycle and reports each change."""
import functools
import random
from util_a import run, merged_trace, why_text, golden
from verif.holdouts.tlc5620.peer import TLC5620Host
from verif.holdouts.tlc5620.checker import check_tlc5620

PINS = ('ui3', 'ui4', 'ui5', 'ui6')            # CLK DATA LOAD LDAC (LDAC not read: tied low)


def dac(script, **kw):
    host = TLC5620Host(*PINS, script, **kw)
    sim, chip, img, done, pr = run('tlc5620', [host], lanes=0, max_cycles=0, probe=['uio3', 'uio4', 'uio5'])
    seen, ch = list(chip.dmem[:8]), []

    def watch(s):
        now = list(chip.dmem[:8])
        for i in range(8):
            if now[i] != seen[i]:
                ch.append((chip.cycle, i // 2, now[2 * (i // 2)], now[2 * (i // 2) + 1]))
        seen[:] = now
        return host.done
    sim.run(until=watch, max_cycles=3_000_000)
    sim.run(until=lambda s: (watch(s), chip.cycle >= ch[-1][0] + 400 if ch else True)[1], max_cycles=1000)
    # a register pair is written as a burst (code, then RNG a few cycles later): one report per
    # burst, at its last write, with the pair's final value
    reported = []
    for k in range(4):
        cs = [x for x in ch if x[1] == k]
        for j, x in enumerate(cs):
            if j + 1 == len(cs) or cs[j + 1][0] - x[0] > 40:
                reported.append(x)
    reported.sort()
    tr = merged_trace(sim, pr, host)
    r = check_tlc5620(tr, *PINS, reported)
    return sim, chip, img, host, reported, r


@functools.lru_cache(maxsize=None)
def basic():
    return dac([("write", 0, 0x12, 0), ("write", 1, 0xFF, 1), ("write16", 2, 0x80, 0), ("write", 3, 0x01, 1),
                ("write16", 0, 0x5A, 1), ("write", 2, 0x7F, 1), ("write16", 3, 0x00, 0)])


def test_writes():
    sim, chip, img, host, reported, r = basic()
    assert r.ok, r.summary()
    assert not chip.faults and chip.err == 0
    assert [x[1:] for x in reported] == [(0, 0x12, 0), (1, 0xFF, 1), (2, 0x80, 0), (3, 0x01, 1), (0, 0x5A, 1),
                                         (2, 0x7F, 1), (3, 0x00, 0)]


def test_random():
    rnd = random.Random(5620)
    script = [(rnd.choice(["write", "write16"]), rnd.randrange(4), rnd.randrange(256), rnd.randrange(2))
              for _ in range(24)]
    sim, chip, img, host, reported, r = dac(script, half=21)
    assert r.ok, r.summary()


def test_why_golden():
    sim, chip, img, host, reported, r = basic()
    assert golden('tlc5620', why_text(chip, img))


def test_timing_corners():
    """Host at the datasheet minimums: LOAD 50 ns after the last CLK fall, CLK 50 ns after LOAD rises,
    LOAD low 250 ns, DATA set up 50 ns before the fall."""
    script = [("write", 1, 0xA5, 1), ("write16", 2, 0x3C, 0), ("write", 3, 0x99, 0), ("write16", 1, 0x11, 1)]
    for kw in (dict(clk_load=2), dict(load_clk=2, load_w=10), dict(lead=2)):
        sim, chip, img, host, reported, r = dac(script, **kw)
        assert r.ok, (kw, r.summary())
        assert [x[1:] for x in reported] == [(1, 0xA5, 1), (2, 0x3C, 0), (3, 0x99, 0), (1, 0x11, 1)]
