"""Hold-out #1 sdcard_sd: SD host firmware (programs/holdouts/sdcard_sd) on the golden model
against the independent SD card peer and checker in verif/holdouts/sdcard_sd (HOLDOUT-CHECKER)."""
import functools
import pytest
from util_a import run, merged_trace, why_text, golden
from verif.holdouts.sdcard_sd.peer import SDCard
from verif.holdouts.sdcard_sd.checker import check_sdcard_sd

PULL = {'uio0': 'up', 'uio1': 'up'}
CMD = {'chip': 'chip_uio0', 'peer': 'ext_uio0'}
DAT = {'chip': 'chip_uio1', 'peer': 'ext_uio1'}
CID, DATA, CMD7 = 61, 78, 36


def sd(card_kw=None, params=None, lanes=3, max_cycles=1_500_000):
    card = SDCard(clk='uo2', cmd='uio0', dat0='uio1', **(card_kw or {}))
    sim, chip, img, done, pr = run('sdcard_sd', [card], params, pull=PULL, lanes=lanes,
                                   probe=['uo2', 'uio0', 'uio1'], max_cycles=max_cycles)
    tr = merged_trace(sim, pr, card)
    return sim, chip, img, done, card, check_sdcard_sd(tr, 'uo2', CMD, DAT)


def parked_row(chip, img, lane):
    L = chip.lanes[lane]
    assert L.parked
    rows = img['symbols']['rows']
    return rows.get(L.cause_row, rows.get(str(L.cause_row)))


@functools.lru_cache(maxsize=None)
def good():
    return sd()


@pytest.mark.parametrize('card_kw,params', [
    ({}, {}),
    ({}, {'F': '100000'}),
    ({'ncr': 64}, {}),
    ({'init_acmd41': 0, 'odly': 1}, {}),
    ({'init_acmd41': 6, 'rca': 0xBEEF}, {}),
    ({'nac': 300, 'busy_clocks': 0}, {}),
    ({'nac': 2}, {'F': '300000'}),       # data start bit while the R1 response is still on CMD (300 kHz: see below)
])
def test_init_and_read_block(card_kw, params):
    sim, chip, img, done, card, r = good() if not (card_kw or params) else sd(card_kw, params)
    assert done and not chip.faults
    assert r.ok, r.summary()
    assert card.problems == []
    assert chip.lanes[0].irq == 1 and chip.lanes[1].irq == 1
    names = [(c[1], c[3]) for c in card.commands]          # (index, app)
    assert names[:2] == [(0, False), (8, False)]
    assert names[-5:] == [(2, False), (3, False), (7, False), (16, False), (17, False)]
    assert (41, True) in names and names[-6] == (41, True)                 # polled until ready
    assert bytes(chip.dmem[CID + 1:CID + 16]) == bytes(card.cid[:15])      # CID[127:8]
    assert bytes(chip.dmem[DATA:DATA + 8]) == bytes(card.mem[0:8])
    rca = card.rca
    assert chip.dmem[CMD7 + 2:CMD7 + 4] == [rca >> 8, rca & 0xFF]           # RCA from R6 into CMD7


def test_why_golden():
    sim, chip, img, done, card, r = good()
    assert golden('sdcard_sd', why_text(chip, img, skip=('CLKF', 'CLKR')))


def test_missing_response_parks_at_ncr_row():
    sim, chip, img, done, card, r = sd({'ncr': 65}, lanes=1)
    assert parked_row(chip, img, 0) == 'NCR'


def test_no_card_parks_at_ncr_row():
    sim, chip, img, done, pr = run('sdcard_sd', [], pull=PULL, lanes=1, max_cycles=200_000)
    assert parked_row(chip, img, 0) == 'NCR'


def test_bad_response_crc_flagged():
    sim, chip, img, done, card, r = sd({'bad_resp_crc': True}, lanes=1)
    assert chip.lanes[0].irq == 4


def test_bad_data_crc_flagged():
    sim, chip, img, done, card, r = sd({'bad_data_crc': True})
    assert chip.lanes[1].irq == 4


def test_late_read_data_parks_at_nac_row():
    # NAC limit given as 1 ms (a table parameter); the card answers after 1000 clocks = 2.5 ms
    sim, chip, img, done, card, r = sd({'nac': 1000}, {'NACMS': '1'}, lanes=2)
    assert parked_row(chip, img, 1) == 'NAC'


def test_early_data_at_400khz_is_flagged_not_lost_silently():
    """Stated limit at the guaranteed 30 MHz clock: with the data start bit 2 clocks after CMD17
    (NAC = 2, while R1 is still on CMD) at 400 kHz, lane 1 is not sampling yet (2 clocks = 152 chip
    cycles; at 40 MHz it was 200) and the block fails its CRC16: lane 1 raises irq 4, the error
    bit, instead of reporting a good block. At 300 kHz the same case passes (parametrized above)."""
    sim, chip, img, done, card, r = sd({'nac': 2}, {})
    assert done and not chip.faults
    assert chip.lanes[0].irq == 1 and chip.lanes[1].irq == 4

