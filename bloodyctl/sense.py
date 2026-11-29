"""Sensitivity ("SenseFlash") block: DPI levels, polling rate, sniper DPI.

128-word block in mouse flash (address from device info, 0x1a00 on V7M):
  w0..3   header: 0xa4a4, 0xffff, sum(w4..127), sum(i*w[i], i=4..127)
  w4      number of DPI levels - 1
  w5      current DPI level index
  w6..    per level 3 words: X scale, Y scale, sensor resolution register
  w30     report interval in ms (1000/rate; 0x11 for 2000 Hz)
  w31     flags (preserved; 0x40 | profile-dependent bits)
  w35     0
  w36     sniper ("accurate") CPI / 50 - 1
  w37..52 16-entry table for CPI 50..800: (resolution reg << 8) | X scale

Verified against the checksum stored in a stock V7M (P3305 sensor).
"""

# PixArt 3305: calibrated CPI for resolution registers 0x80..0x87.
P3305_STEPS = [388, 787, 1192, 1582, 1974, 2359, 2749, 3153]
P3305_MAX = 3200


def _scale(v, t):
    d = t >> 4
    return (v + d // 2) // d


def cpi_to_regs(cx, cy=None, steps=P3305_STEPS, cmax=P3305_MAX):
    """Return (x_scale, y_scale, res_reg) like the Windows app does."""
    cy = cx if cy is None else cy
    cx, cy = min(cx, cmax), min(cy, cmax)
    for i, t in enumerate(steps):
        if t == cx and t == cy:
            return (0x10, 0x10, 0x80 + i)
    for i, t in enumerate(steps):
        if t >= cx and t >= cy:
            return (_scale(cx, t), _scale(cy, t), 0x80 + i)
    t = steps[-1]
    return (_scale(cx, t), _scale(cy, t), 0x80 + len(steps) - 1)


def regs_to_cpi(regs, steps=P3305_STEPS):
    x, y, r = regs
    base = steps[r - 0x80]
    return round(base * x / 16), round(base * y / 16)


RATES = {125: 8, 250: 4, 500: 2, 1000: 1, 2000: 0x11}


class SenseConfig:
    def __init__(self, levels, current=0, rate=500, flags=0x4B, sniper=400):
        self.levels = [tuple(l) if isinstance(l, (tuple, list)) else (l, l)
                       for l in levels]
        if not 1 <= len(self.levels) <= 5:
            raise ValueError("1..5 DPI levels supported")
        if not 0 <= current < len(self.levels):
            raise ValueError("current level out of range")
        if rate not in RATES:
            raise ValueError(f"rate must be one of {sorted(RATES)}")
        if not 50 <= sniper <= 3200 or sniper % 50:
            raise ValueError("sniper CPI must be a multiple of 50 in 50..3200")
        self.current, self.rate, self.flags, self.sniper = current, rate, flags, sniper

    def words(self):
        w = [0] * 128
        w[4] = len(self.levels) - 1
        w[5] = self.current
        for i, (x, y) in enumerate(self.levels):
            w[6 + 3 * i : 9 + 3 * i] = cpi_to_regs(x, y)
        w[30] = RATES[self.rate]
        w[31] = self.flags
        w[36] = self.sniper // 50 - 1
        for i in range(16):
            xs, _, r = cpi_to_regs(50 + 50 * i)
            w[37 + i] = ((r << 8) | (xs & 0xFF)) & 0xFFFF
        return w

    def live_command(self, level=None):
        """8 data bytes of opcode 0x0d selecting `level` immediately."""
        level = self.current if level is None else level
        w = self.words()
        x, y, r = w[6 + 3 * level : 9 + 3 * level]
        return bytes([w[4] & 0xFF, level, x & 0xFF, y & 0xFF, r & 0xFF,
                      w[30] & 0xFF, x >> 8, y >> 8])

    def to_dict(self):
        return {"levels": [list(l) for l in self.levels], "current": self.current,
                "rate": self.rate, "flags": self.flags, "sniper": self.sniper}

    @classmethod
    def from_dict(cls, d):
        return cls(d["levels"], d["current"], d["rate"], d["flags"], d["sniper"])


DEFAULT_LEVELS = [800, 1000, 1200, 1600, 3200]


def identify(header, levels_candidates=(DEFAULT_LEVELS,)):
    """Try to recover the stored config from the block header checksum.

    Only works if the levels are known (e.g. factory defaults); searches the
    remaining small fields. Prefers solutions with common rate/sniper values.
    """
    from .device import block_checksum
    target = (header[2], header[3])
    hits = []
    # The checksum is linear in w5 (current), w30 (rate), w31 (flags) and
    # w36 (sniper), so compute a base once and add the field contributions.
    for levels in levels_candidates:
        base = SenseConfig(levels, 0, 500, 0, 50)
        s0, ws0 = block_checksum(base.words())
        s0 -= RATES[500]
        ws0 -= 30 * RATES[500]
        for cur in range(len(levels)):
            for rate, rv in RATES.items():
                for sv in range(64):
                    for flags in range(256):
                        s = (s0 + cur + rv + flags + sv) & 0xFFFF
                        ws = (ws0 + 5 * cur + 30 * rv + 31 * flags + 36 * sv) & 0xFFFF
                        if (s, ws) == target:
                            hits.append(SenseConfig(levels, cur, rate, flags,
                                                    (sv + 1) * 50))
    hits.sort(key=lambda c: (c.rate != 500, c.sniper != 400))
    return hits
