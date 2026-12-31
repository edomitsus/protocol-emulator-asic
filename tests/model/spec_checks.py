"""Minimal protocol checkers written from the protocol specifications.

They consume only the trace interface: a list of (cycle, {pin_name: 0|1|'z'}) samples
(step function, one sample per change) at the chip clock CLK_HZ (30 MHz, the guaranteed clock;
taken from verif.checkers.trace). They never import zsio.
If verif/checkers/ provides an independent checker for a protocol, tests prefer it.
"""
from verif.checkers.trace import DEFAULT_CLK_HZ as CLK_HZ

NS = 1e9 / CLK_HZ


def edges(trace, pin, z_as=1):
    """[(cycle, new_value)] for one pin, starting with its value at the first sample."""
    out, last = [], None
    for c, snap in trace:
        v = snap[pin]
        v = z_as if v == 'z' else v
        if v != last:
            out.append((c, v))
            last = v
    return out


def level_at(edge_list, cycle):
    v = edge_list[0][1]
    for c, x in edge_list:
        if c > cycle:
            break
        v = x
    return v


def merge(trace, pins, z_as=1):
    """[(cycle, {pin: v})] restricted to `pins`, only where one of them changes."""
    out, last = [], None
    for c, snap in trace:
        cur = tuple((z_as if snap[p] == 'z' else snap[p]) for p in pins)
        if cur != last:
            out.append((c, dict(zip(pins, cur))))
            last = cur
    return out


# ---------------------------------------------------------------- I2C (UM10204)
I2C_LIMITS = {
    'SM': dict(tLOW=4700, tHIGH=4000, tSU_DAT=250, tHD_STA=4000, tSU_STA=4700, tSU_STO=4000, tBUF=4700),
    'FM': dict(tLOW=1300, tHIGH=600, tSU_DAT=100, tHD_STA=600, tSU_STA=600, tSU_STO=600, tBUF=1300),
    'FMP': dict(tLOW=500, tHIGH=260, tSU_DAT=50, tHD_STA=260, tSU_STA=260, tSU_STO=260, tBUF=500),
}


def i2c_decode(trace, scl, sda, mode=None, high_limit_exempt=False):
    """Decode I2C traffic and check timing. Returns (transactions, violations).
    transactions: list of segments; each segment is a list of (byte, ack_bit) plus markers
    'S' (start), 'Sr' (repeated start), 'P' (stop)."""
    seq = merge(trace, [scl, sda])
    lim = I2C_LIMITS.get(mode) if mode else None
    viol = []
    items = []
    bits = []
    in_tx = False
    last_scl_fall = last_scl_rise = None
    last_sda_change = None
    last_start = last_stop = None
    prev = seq[0][1]
    for c, cur in seq[1:]:
        ps, pd = prev[scl], prev[sda]
        s, d = cur[scl], cur[sda]
        if s == ps and d != pd:
            if s == 1:                                   # SDA moves while SCL high: START/STOP
                if d == 0:
                    if lim and last_stop is not None and (c - last_stop) * NS < lim['tBUF'] and not in_tx:
                        viol.append(('tBUF', c, (c - last_stop) * NS))
                    if in_tx and lim and last_scl_rise is not None and (c - last_scl_rise) * NS < lim['tSU_STA']:
                        viol.append(('tSU;STA', c, (c - last_scl_rise) * NS))
                    if in_tx and len(bits) > 1:      # 1 = the SCL rise that sets up the repeated START
                        viol.append(('partial byte before repeated START', c, len(bits)))
                    items.append('Sr' if in_tx else 'S')
                    in_tx, bits, last_start = True, [], c
                else:
                    if lim and last_scl_rise is not None and (c - last_scl_rise) * NS < lim['tSU_STO']:
                        viol.append(('tSU;STO', c, (c - last_scl_rise) * NS))
                    if len(bits) > 1:                # 1 = the SCL rise that sets up the STOP
                        viol.append(('partial byte before STOP', c, len(bits)))
                    items.append('P')
                    in_tx, bits, last_stop = False, [], c
            else:
                last_sda_change = c
        elif s != ps:
            if s == 1:                                   # SCL rise: data valid
                if lim and in_tx and last_scl_fall is not None and (c - last_scl_fall) * NS < lim['tLOW']:
                    viol.append(('tLOW', c, (c - last_scl_fall) * NS))
                if lim and in_tx and last_sda_change is not None and last_scl_fall is not None \
                        and last_sda_change > last_scl_fall and (c - last_sda_change) * NS < lim['tSU_DAT']:
                    viol.append(('tSU;DAT', c, (c - last_sda_change) * NS))
                if d != pd:
                    viol.append(('SDA and SCL changed in the same cycle', c, None))
                last_scl_rise = c
                if in_tx:
                    bits.append(d)
                    if len(bits) == 9:
                        b = 0
                        for x in bits[:8]:
                            b = (b << 1) | x
                        items.append((b, bits[8]))
                        bits = []
            else:                                        # SCL fall
                if lim and in_tx and last_scl_rise is not None and not high_limit_exempt and \
                        (c - last_scl_rise) * NS < lim['tHIGH']:
                    viol.append(('tHIGH', c, (c - last_scl_rise) * NS))
                if lim and last_start is not None and last_scl_rise is not None and last_start > last_scl_rise \
                        and (c - last_start) * NS < lim['tHD_STA']:
                    viol.append(('tHD;STA', c, (c - last_start) * NS))
                last_scl_fall = c
                if d != pd:
                    last_sda_change = c
        prev = cur
    return items, viol


def segments(items):
    """Split decoded items into transactions [[('S'|'Sr'), bytes...], ...]."""
    out, cur = [], None
    for it in items:
        if it in ('S', 'Sr'):
            if cur is not None and it == 'S':
                out.append(cur)
            cur = (cur or []) if it == 'Sr' else []
            cur.append(it)
        elif it == 'P':
            if cur is not None:
                cur.append('P')
                out.append(cur)
            cur = None
        else:
            if cur is not None:
                cur.append(it)
    if cur:
        out.append(cur)
    return out


# ---------------------------------------------------------------- UART (8N1, LSB first)
def uart_decode(trace, pin, baud, idle=1, max_err=0.03):
    """Decode 8N1 frames by sampling at bit centres from each start edge. Returns
    (bytes, problems). Also checks every edge lands within max_err bit of a bit boundary."""
    e = edges(trace, pin)
    bit = CLK_HZ / baud
    out, probs = [], []
    t_end = trace[-1][0]
    i = 0
    cycles = [c for c, _ in e]
    while i < len(e):
        c, v = e[i]
        if v == 0 and (i == 0 or e[i - 1][1] == 1) and c > 0:
            start = c
            if start + 10 * bit > t_end + 1 and e[-1][1] != idle:
                probs.append(('truncated frame', start))
                break
            vals = [level_at(e, int(start + (k + 0.5) * bit)) for k in range(10)]
            if vals[0] != 0:
                probs.append(('bad start', start))
            if vals[9] != 1:
                probs.append(('framing (stop bit)', start))
            b = sum(vals[1 + k] << k for k in range(8))
            out.append(b)
            # edges inside the frame must sit on bit boundaries
            for cc in cycles:
                if start < cc < start + 9.5 * bit:
                    k = (cc - start) / bit
                    if abs(k - round(k)) > max_err:
                        probs.append(('edge off boundary', cc, k))
            # skip to after the stop bit centre
            stop_c = start + 9.5 * bit
            while i < len(e) and e[i][0] <= stop_c:
                i += 1
            continue
        i += 1
    return out, probs


# ---------------------------------------------------------------- SPI
def spi_decode(trace, sck, mosi, miso, cs, mode, msb_first=True):
    """Sample MOSI/MISO on the sampling edge of each SPI mode while CS is low.
    Returns (list of (mosi_byte, miso_byte) per CS frame..., problems)."""
    cpol, cpha = mode >> 1, mode & 1
    seq = merge(trace, [sck, mosi, miso, cs])
    frames, probs = [], []
    cur = None
    prev = seq[0][1]
    for c, v in seq[1:]:
        if prev[cs] == 1 and v[cs] == 0:
            cur = ([], [])
            if v[sck] != cpol:
                probs.append(('SCK not idle at CS fall', c))
        if prev[cs] == 0 and v[cs] == 1 and cur is not None:
            frames.append(cur)
            cur = None
        if cur is not None and v[cs] == 0 and prev[sck] != v[sck]:
            leading = (v[sck] != cpol)
            sample = leading if cpha == 0 else not leading
            if sample:
                cur[0].append(v[mosi] if prev[mosi] == v[mosi] else prev[mosi])
                cur[1].append(v[miso] if prev[miso] == v[miso] else prev[miso])
                if prev[mosi] != v[mosi] or prev[miso] != v[miso]:
                    probs.append(('data changed on the sampling edge', c))
        prev = v

    def pack(bits):
        out = []
        for k in range(0, len(bits) - len(bits) % 8, 8):
            b = 0
            chunk = bits[k:k + 8] if msb_first else bits[k:k + 8][::-1]
            for x in chunk:
                b = (b << 1) | x
            out.append(b)
        return out
    return [(pack(m), pack(s)) for m, s in frames], probs
