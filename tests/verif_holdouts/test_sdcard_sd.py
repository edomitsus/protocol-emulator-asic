"""Self-tests for verif/holdouts/sdcard_sd: peer card + checker against a reference host."""
import functools

import pytest
from crc import Calculator, Crc16

from verif.checkers.crcbits import int_to_bits_msb
from verif.checkers.sigrok_oracle import run as sigrok_run, sigrok_cli
from verif.holdouts.common import Bench, line
from verif.holdouts.sdcard_sd import spec as S
from verif.holdouts.sdcard_sd.checker import check_sdcard_sd
from verif.holdouts.sdcard_sd.peer import SDCard

from .mutants import Mutant, assert_caught
from .ref_sdcard_sd import RefHost, init_flow, rw_flow

P = dict(clk="uo2", cmd="uio0", dat0="uio1")
CMD = {"chip": P["cmd"], "peer": "ext_" + P["cmd"]}
DAT = {"chip": P["dat0"], "peer": "ext_" + P["dat0"]}
DATA = bytes(range(0x30, 0x40))


def simulate(card_kw=None, host_kw=None, flow=None, data=DATA, max_cycles=3_000_000):
    card = SDCard(**P, **(card_kw or {}))
    host = RefHost(P["clk"], P["cmd"], P["dat0"], flow or rw_flow(data), **(host_kw or {}))
    b = Bench(host, card, list(P.values()), pullups=[P["cmd"], P["dat0"]])
    b.run(until=lambda b: host.done, max_cycles=max_cycles)
    assert host.done
    return b.trace(), card, host


@functools.lru_cache(maxsize=None)
def good():
    return simulate()


def check(tr):
    return check_sdcard_sd(tr, P["clk"], CMD, DAT)


# ------------------------------------------------------------------ CRCs
def test_crc7_spec_examples():
    # [S6] 4.5 "CRC7 Examples"
    assert S.command_bits(0, 0)[40:47] == [1, 0, 0, 1, 0, 1, 0]
    assert S.command_bits(17, 0)[40:47] == [0, 1, 0, 1, 0, 1, 0]
    assert S.command_bits(17, 0x00000900, host=False)[40:47] == [0, 1, 1, 0, 0, 1, 1]


def test_crc16_matches_crc_package():
    calc = Calculator(Crc16.XMODEM)     # poly 0x1021, init 0, no reflection = [S6] 4.5 CRC16
    for data in (DATA, bytes(512), bytes(range(256)) * 2):
        assert S.crc16(S.bytes_bits(data)) == calc.checksum(data)


# ------------------------------------------------------------------ good traces
def test_good_sdsc_v2_write_read():
    tr, card, host = good()
    r = check(tr)
    assert r.ok, r.summary()
    assert card.problems == []
    names = [t.name for t in r.transactions]
    assert names[:4] == ["CMD0", "CMD8", "CMD55", "ACMD41"]
    w = [t for t in r.transactions if t.index == 24][0]
    rd = [t for t in r.transactions if t.index == 17][0]
    assert w.data == DATA and w.crc_status == "accepted" and w.busy_clocks == 40
    assert rd.data == DATA and host.read_data == [DATA]
    assert card.mem[0x40:0x50] == DATA


def test_good_sdhc_512_byte_block():
    data = bytes((i * 13) & 0xFF for i in range(512))
    tr, card, host = simulate(card_kw=dict(sdhc=True, ncr=17, nac=90, busy_clocks=10), data=data,
                              flow=rw_flow(data, addr=3))
    r = check(tr)
    assert r.ok, r.summary()
    assert host.read_data == [data] and card.mem[3 * 512:4 * 512] == data


def test_good_v1_card_no_cmd8_response():
    def flow(h):
        yield from init_flow(h, fast=False)
        yield from h.acmd(51, 0, "R1", after=0)
        yield from h.read_block(8)
        yield from h.idle(8)
    tr, card, host = simulate(card_kw=dict(version=1, init_acmd41=3), flow=flow)
    r = check(tr)
    assert r.ok, r.summary()
    cmd8 = [t for t in r.transactions if t.index == 8][0]
    assert cmd8.resp is None
    assert host.read_data == [card.scr]
    acmd41 = [t for t in r.transactions if t.app and t.index == 41]
    assert all(not (t.arg >> 30) & 1 for t in acmd41)


def test_peer_rejects_bad_crc_and_reports_it():
    tr, card, host = simulate(host_kw=dict(cmd_crc_bad={13}))
    assert any("CRC7" in p for _, p in card.problems)
    r = check(tr)
    assert "cmd-crc" in r.checks_failed()


@pytest.mark.skipif(sigrok_cli() is None, reason="sigrok-cli not installed")
def test_sigrok_decodes_same_commands():
    tr, _, _ = good()
    sig = {"clk": line(tr, P["clk"], pull=0), "cmd": line(tr, CMD)}
    out = sigrok_run(sig, tr.clk_hz, "sdcard_sd:cmd=cmd:clk=clk", "sdcard_sd=cmd")
    theirs = [ln.split()[0] for ln in out if ln.startswith(("CMD", "ACMD"))]
    ours = [t.name for t in check(tr).transactions]
    assert theirs == ours


# ------------------------------------------------------------------ mutants
def run_host(**kw):
    return lambda: check(simulate(host_kw=kw)[0])


def run_card(**kw):
    return lambda: check(simulate(card_kw=kw)[0])


MUTANTS = [
    Mutant("sdcard_sd", "fOD", "identification clock 500 kHz (period 2.0 us)", run_host(half_od=40), "fOD"),
    Mutant("sdcard_sd", "fast-early", "host switches to 5 MHz before CMD3", run_host(fast_before_cmd3=True), "fOD"),
    Mutant("sdcard_sd", "setup-hold", "host changes CMD on the CLK rising edge", run_host(tdrive=50), "setup-hold"),
    Mutant("sdcard_sd", "init-clocks", "60 init clocks before CMD0", run_host(init_clocks=60), "init-clocks"),
    Mutant("sdcard_sd", "ncc", "4 clocks between CMD0 and CMD8", run_host(ncc=4), "ncc"),
    Mutant("sdcard_sd", "ncr-abandon", "host gives up on CMD8's response after 20 clocks (v1 card)",
           lambda: check(simulate(card_kw=dict(version=1), host_kw=dict(timeout_ncr=20))[0]), "ncr-abandon"),
    Mutant("sdcard_sd", "cmd-crc", "CMD13 sent with a wrong CRC7", run_host(cmd_crc_bad={13}), "cmd-crc"),
    Mutant("sdcard_sd", "nwr", "write block starts 1 clock after the CMD24 response", run_host(nwr=1), "nwr"),
    Mutant("sdcard_sd", "block-len", "host writes 12 bytes, block length is 16", run_host(write_len=12), "block-len"),
    Mutant("sdcard_sd", "busy-cmd", "host ignores busy and sends CMD17 while the card programs",
           lambda: check(simulate(card_kw=dict(busy_clocks=400), host_kw=dict(skip_busy_wait=True))[0]), "busy-cmd"),
    Mutant("sdcard_sd", "trailing-clocks", "clock stops 2 clocks after the last read block",
           lambda: check(simulate(host_kw=dict(trailing=0), flow=rw_flow(DATA, tail=2))[0]), "trailing-clocks"),
    Mutant("sdcard_sd", "hcs", "ACMD41 with HCS=1 after CMD8 got no response",
           lambda: check(simulate(card_kw=dict(version=1), host_kw=dict(hcs_always="force"))[0]), "hcs"),
    Mutant("sdcard_sd", "contention", "host keeps driving CMD high after its command", run_host(release=False), "contention"),
    Mutant("sdcard_sd", "ncr", "card answers 70 clocks after the command (peer defect)", run_card(ncr=70), "ncr"),
    Mutant("sdcard_sd", "nid", "card answers CMD2/ACMD41 after 3 clocks (peer defect)", run_card(nid=3), "nid"),
    Mutant("sdcard_sd", "resp-crc", "card response CRC7 bit flipped (peer defect)", run_card(bad_resp_crc=True), "resp-crc"),
    Mutant("sdcard_sd", "crc-status", "CRC status token 3 clocks after the block (peer defect)", run_card(crc_status_gap=3), "crc-status"),
    Mutant("sdcard_sd", "nac", "read data 1 clock after the command (peer defect)", run_card(nac=1), "nac"),
    Mutant("sdcard_sd", "data-crc", "read block CRC16 flipped (peer defect)", run_card(bad_data_crc=True), "data-crc"),
]


@pytest.mark.parametrize("m", MUTANTS, ids=lambda m: m.name)
def test_mutant_caught(m):
    assert_caught(m)
