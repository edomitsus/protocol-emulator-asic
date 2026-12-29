"""Host side of the AUD debugger (programs/holdouts/aud/aud.zs): turns the chip's capture in
data memory into branch destination addresses (SH7058 manual section 20.2.1 / 20.3.2).

The chip records only header and nibble cycles: dmem[0..47] holds AUDATA as two records per
byte (low nibble first), dmem[48..95] holds AUDSYNC for the same records in the same layout;
bit 0 of each record is AUDSYNC at the AUDCK rise (1 = high: a header), bits 1-3 are filler.
After each idle gap the chip adds one idle record
(AUDATA 0011 with AUDSYNC high) to flush its shift registers; they are skipped here.
"""
SIZES = {0: 1, 1: 2, 2: 4, 3: 8}


def records(dmem, n):
    nib = [(dmem[k // 2] >> (4 * (k & 1))) & 0xF for k in range(n)]
    syn = [(dmem[48 + k // 2] >> (4 * (k & 1))) & 1 for k in range(n)]
    return list(zip(syn, nib))


def decode(dmem, n=96):
    """(complete addresses, [(interrupted address so far, nibbles received)]) in order.
    n = recorded cycles to look at; trailing never-written records (all zero) are ignored."""
    last_full, full, cut = 0, [], []
    cur = None                                   # [cc, nibbles]

    def close():
        nonlocal last_full
        if cur is None:
            return
        cc, val = cur
        k = len(val)
        mask = (1 << (4 * k)) - 1 if k < 8 else 0xFFFFFFFF
        addr = ((last_full & ~mask) | sum(v << (4 * i) for i, v in enumerate(val))) & 0xFFFFFFFF
        if k == SIZES[cc]:
            last_full = addr
            full.append(addr)
        else:
            cut.append((addr, k))

    for s, v in records(dmem, n):
        if s == 1 and v == 0b0011:
            continue                             # idle record (flush)
        if s == 1:                               # header 10cc: a new address starts
            if v >> 2 != 0b10:
                break                            # not a header: end of the recorded data
            close()
            cur = [v & 3, []]
        elif cur is not None and len(cur[1]) < SIZES[cur[0]]:
            cur[1].append(v)
        else:
            break                                # unwritten memory (nibble 0 with sync bit 0)
    close()
    return full, cut
