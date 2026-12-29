"""Hold-out #3 sda2506: SDA 2506-5 EEPROM firmware (programs/holdouts/sda2506) on the golden model
against the independent host peer and checker in verif/holdouts/sda2506 (HOLDOUT-CHECKER)."""
import functools
from util_a import run, merged_trace, why_text, golden
from verif.holdouts.sda2506.peer import SDA2506Host
from verif.holdouts.sda2506.checker import check_sda2506

MEM = [(i * 37 + 11) & 0xFF for i in range(80)]        # words 0-79 are stored in dmem[0..79]
PULL = {'uio0': 'up', 'uio7': 'up'}
NETS = [('uio6', 'uio7')]                              # the LOOP board wire (wired AND)


def ee(script, host_kw=None, max_cycles=12_000_000):
    host = SDA2506Host('ui3', 'ui4', 'uio0', script, **(host_kw or {}))

    def setup(chip, img, sim):
        chip.dmem[0:80] = MEM                          # host preload of the memory image
    sim, chip, img, done, pr = run('sda2506', [host], pull=PULL, nets=NETS, lanes=0, max_cycles=0,
                                   probe=['uio0', 'uio6', 'uio7'], setup=setup)
    sim.run(until=lambda s: host.done, max_cycles=max_cycles)
    assert host.done
    tr = merged_trace(sim, pr, host)
    r = check_sda2506(tr, 'ui3', 'ui4', {'chip': 'chip_uio0', 'peer': 'ext_uio0'},
                      initial=dict(enumerate(MEM)))
    return sim, chip, img, host, r


def s_full(h):
    yield from h.read(5)
    yield from h.reprogram(5, 0x3C)          # erase, then write from the retained shift register
    yield from h.read(5)
    yield from h.read(79)
    yield from h.erase(9)
    yield from h.read(9)
    yield from h.write(9, 0xA5)
    yield from h.read(9)
    yield from h.write(2, 0x0F)              # write without erase: only clears bits (old AND new)
    yield from h.read(2)
    yield from h.read(0x3A)


@functools.lru_cache(maxsize=None)
def full():
    return ee(s_full)


def test_read_reprogram_erase_write_and():
    sim, chip, img, host, r = full()
    assert r.ok, r.summary()
    assert host.problems == [] and not chip.faults and chip.err == 0
    assert host.results == [('read', 5, MEM[5]), ('reprogram', 5, 0x3C), ('read', 5, 0x3C),
                            ('read', 79, MEM[79]), ('erase', 9, None), ('read', 9, 0xFF),
                            ('write', 9, 0xA5), ('read', 9, 0xA5), ('write', 2, 0x0F),
                            ('read', 2, MEM[2] & 0x0F), ('read', 0x3A, MEM[0x3A])]


def test_datasheet_minimum_host_timing():
    """Host at the datasheet minimums (tH 2.5, tL 5, tCE 5, delta-t 2.5, tHD 2.5 us): the read
    output still meets tDD (row DMAX would park the lane otherwise)."""
    def s(h):
        for a in (0, 15, 16, 47, 64, 77):
            yield from h.read(a)
    sim, chip, img, host, r = ee(s, dict(th_us=2.5, tl_us=5, tce_us=5, dt_us=2.5, hd_us=2.5))
    assert r.ok, r.summary()
    assert not chip.faults
    assert [v for (_, _, v) in host.results] == [MEM[a] for a in (0, 15, 16, 47, 64, 77)]


def test_addresses_beyond_data_memory_read_ff():
    """Honest limit: words 80-127 do not fit the 96-byte data memory."""
    def s(h):
        yield from h.read(100)
        yield from h.read(127)
    sim, chip, img, host, r = ee(s)
    assert [v for (_, _, v) in host.results] == [0xFF, 0xFF]


def test_why_golden():
    sim, chip, img, host, r = full()
    assert golden('sda2506', why_text(chip, img))
