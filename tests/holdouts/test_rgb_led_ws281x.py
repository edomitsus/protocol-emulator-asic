"""Hold-out #25 rgb_led_ws281x: WS2812B pixel firmware (programs/holdouts/rgb_led_ws281x) on the golden
model against the independent controller peer and LED checker in verif/holdouts/rgb_led_ws281x."""
import functools
import random
from util_a import run, merged_trace, why_text, golden
from verif.holdouts.rgb_led_ws281x.peer import WS281xController
from verif.holdouts.rgb_led_ws281x.checker import check_ws281x


def led(frames, **kw):
    peer = WS281xController('ui3', 'uo2', frames, **kw)
    sim, chip, img, done, pr = run('rgb_led_ws281x', [peer], lanes=0, max_cycles=0, probe=['uo2'])
    reps, last = [], [0]

    def watch(s):
        yp = chip.lanes[0].yp
        if yp != last[0] and yp % 3 == 0:          # third byte of a frame spilled: the latch is set
            reps.append((chip.cycle, yp))
        last[0] = yp
        return peer.done
    sim.run(until=watch, max_cycles=5_000_000)
    d = chip.dmem
    reported = [(c, d[y - 3] << 16 | d[y - 2] << 8 | d[y - 1]) for c, y in reps]
    tr = merged_trace(sim, pr, peer)
    r = check_ws281x(tr, 'ui3', 'uo2', reported=reported)
    return sim, chip, img, peer, reported, r


FR = [[0x102030, 0xFF0000, 0x00FF00, 0x0000FF], [0xA5A5A5], [0x000000, 0xFFFFFF, 0x123456]]


@functools.lru_cache(maxsize=None)
def basic():
    return led(FR)


def test_frames():
    sim, chip, img, peer, reported, r = basic()
    assert r.ok, r.summary()
    assert not chip.faults and chip.err == 0
    assert [v for c, v in reported] == [f[0] for f in FR]
    assert peer.forwarded == [[b for w in f[1:] for b in [(w >> (23 - i)) & 1 for i in range(24)]] for f in FR if len(f) > 1]


@functools.lru_cache(maxsize=None)
def _jit(j):
    rnd = random.Random(281 + int(j))
    frames = [[rnd.randrange(1 << 24) for _ in range(rnd.randrange(1, 5))] for _ in range(4)]
    return frames, led(frames, jitter_ns=j)


def test_jitter():
    for j in (100.0, 140.0):
        frames, (sim, chip, img, peer, reported, r) = _jit(j)
        assert r.ok, (j, r.summary())
        assert [v for c, v in reported] == [f[0] for f in frames]


def test_why_golden():
    sim, chip, img, peer, reported, r = basic()
    assert golden('rgb_led_ws281x', why_text(chip, img))


def test_window_corners():
    """Controller at the edges of the data-transfer-time windows (long 1 / short low, short highs)."""
    for kw in (dict(t1h=940.0, t1l=310.0), dict(t1h=660.0, t0h=260.0, t0l=990.0, t1l=590.0)):
        sim, chip, img, peer, reported, r = led(FR, **kw)
        assert r.ok, (kw, r.summary())
        assert [v for c, v in reported] == [f[0] for f in FR]
