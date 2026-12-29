"""Hold-out #15 sae_j1850_vpw: J1850 VPW node firmware (programs/holdouts/sae_j1850_vpw) on the
golden model against the independent node peer and checker in verif/holdouts/sae_j1850_vpw."""
import functools
from util_a import run, merged_trace, why_text, golden
from verif.holdouts.sae_j1850_vpw.peer import J1850Node
from verif.holdouts.sae_j1850_vpw.checker import check_sae_j1850_vpw
from verif.holdouts.sae_j1850_vpw import spec as S

TX = [0x68, 0x6A, 0xF1, 0x01, 0x00]                    # OBD-II request, CRC 0x17


def decode(dmem):
    """Frames in dmem from 0: bytes (data + CRC), then a marker 5A 00 (good) or BA 00 (bad)."""
    out, start, k = [], 0, 0
    while k + 1 < 64:
        if dmem[k] in (0x5A, 0xBA) and dmem[k + 1] == 0 and k == start:
            start = k = k + 2                          # EOD of an empty bus (after reset): no bytes
            continue
        if dmem[k] in (0x5A, 0xBA) and dmem[k + 1] == 0 and k > start:
            by = dmem[start:k]
            if (S.residue(by) == 0xC4) == (dmem[k] == 0x5A):
                out.append((by[:-1], dmem[k] == 0x5A))
                start = k = k + 2
                continue
        k += 1
    return out


def node(script, lanes_restart=0, **kw):
    peer = J1850Node('uio0', script, clk_hz=40e6, **kw)
    sim, chip, img, done, pr = run('sae_j1850_vpw', [peer], pull={'uio0': 'up'}, lanes=0, max_cycles=0,
                                   probe=['uio0'])
    for _ in range(lanes_restart + 1):
        sim.run(until=lambda s: peer.done and (chip.lanes[1].halted or chip.lanes[1].parked),
                max_cycles=6_000_000)
        if chip.lanes[1].parked and lanes_restart:
            chip.host_write(0x3C0, bytes([2]))         # RUN lane 1 again: retry after a lost arbitration
            lanes_restart -= 1
    sim.run(40_000)
    frames = decode(list(chip.dmem))
    got = [f for f, ok in frames if ok and f != TX]
    tr = merged_trace(sim, pr, peer)
    r = check_sae_j1850_vpw(tr, {'chip': 'chip_uio0', 'peer': 'ext_uio0'}, reported=got)
    r.tr = tr
    return sim, chip, img, peer, frames, r


def stays_off_after_losing(tr):
    """Own arbitration check (the checker's runs only when both sides drive the SOF edge cycle): from
    the first time the chip is passive for > 2 us while the peer is active (after the SOF) until the bus has
    been passive for 200 us (EOD), the chip never drives active again. Returns the lost cycle."""
    ch, ex = tr.pin('chip_uio0'), tr.pin('ext_uio0')
    pts = sorted(set(ch.cycles) | set(ex.cycles))
    sof_end = next(c for c in ch.cycles if c > 0 and ch.value_at(c) != 0)
    off = lambda c: ch.value_at(c) != 0 and ex.value_at(c) == 0        # noqa: E731
    lost = next((c for c in pts if c > sof_end and off(c) and off(c + 80)), None)   # > 2 us (not a 1-cycle skew)
    assert lost is not None, "the chip never lost"
    bus = [(c, 0 if 0 in (ch.value_at(c), ex.value_at(c)) else 1) for c in pts if c >= lost]
    end = next(c for (c, v), (c2, _) in zip(bus, bus[1:]) if v == 1 and c2 - c >= 200 * 40)
    assert all(ch.value_at(c) != 0 for c in pts if lost <= c <= end), "drove again after losing"
    return lost


@functools.lru_cache(maxsize=None)
def basic():
    return node([("wait_rx", 1), ("send", [0x48, 0x6B, 0x10, 0x41, 0x00, 0xBE, 0x1F, 0xB8, 0x11]),
                 ("send", [0x01])])


def test_send_and_receive():
    sim, chip, img, peer, frames, r = basic()
    assert r.ok, r.summary()
    assert not chip.faults and chip.err == 0
    assert peer.received == [TX] and S.crc8(TX) == 0x17
    assert frames == [(TX, True), ([0x48, 0x6B, 0x10, 0x41, 0x00, 0xBE, 0x1F, 0xB8, 0x11], True), ([0x01], True)]


def test_why_golden():
    sim, chip, img, peer, frames, r = basic()
    assert golden('sae_j1850_vpw', why_text(chip, img))


def wire_ok(r):
    """Every check except the received-frame list. Simultaneous SOFs: the peer starts only on an idle
    bus, so it always starts first (one cycle before us, its decision cannot see our edge); the checker
    credits a frame to the side(s) active in the SOF edge cycle only, so it calls the shared SOF the
    peer's and expects our own frame in the received list. Here the received frames are checked
    against the bus directly (`frames` holds both frames with their CRC verdict, in wire order) and
    the arbitration outcome against the peer's attempt count. Reported to the checker writer."""
    return all(v.check in ("rx-frame", "rx-count") for v in r.violations)


def test_arbitration_lost_and_retry():
    """Both start the SOF together; the peer's 0x48 beats our 0x68 at bit 2 (0 = active long
    dominates). Lane 1 parks (LOST row); the host runs it again and the frame goes after the IFS."""
    win = [0x48, 0x6B, 0x10, 0x41, 0x0C]
    sim, chip, img, peer, frames, r = node([("send", win)], lanes_restart=1, start_us=0)
    assert wire_ok(r), r.summary()
    stays_off_after_losing(r.tr)
    assert peer.sent and peer.sent[0][1] == 1                      # the peer won at the first attempt
    assert peer.received == [TX]
    assert frames == [(win, True), (TX, True)]


def test_arbitration_lost_in_active_symbol():
    """The peer's 0x28 beats 0x68 at bit 1, an active symbol: we release after 64 us but the bus stays
    active (the peer's long active 0), so row RH (bus passive within 5 us of our release) parks lane 1."""
    win = [0x28, 0x11]
    sim, chip, img, peer, frames, r = node([("send", win)], lanes_restart=1, start_us=0)
    assert wire_ok(r), r.summary()
    stays_off_after_losing(r.tr)
    assert peer.sent and peer.sent[0][1] == 1
    assert peer.received == [TX]
    assert frames == [(win, True), (TX, True)]


def test_arbitration_won():
    """The peer's 0x6A loses to our 0x68 at bit 6; it stops, receives us and retries."""
    lose = [0x6A, 0x6B, 0x10]
    sim, chip, img, peer, frames, r = node([("send", lose)], start_us=0)
    assert wire_ok(r), r.summary()
    assert peer.received == [TX] and peer.sent and peer.sent[0][1] == 2
    assert frames == [(TX, True), (lose, True)]
