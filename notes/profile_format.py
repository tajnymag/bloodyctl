"""Reference builder for the A4Tech Bloody "ProfileFlash" area (button map).

Reverse-engineered from BloodyWorkShop8.exe (compiler 0x61bdb8, assembler
0x60ec6c, writer 0x43b1e8). See PROFILE_FORMAT.md for what is validated and
what is a guess. Nothing here talks to the mouse except write_profile(), which
reuses bloodyctl.device.Device.

Words are 16-bit; addresses are word addresses. The profile area for the
V7M starts at 0x1b00 (opcode 0x05 info, bytes 6-7) and may extend to 0x2700.
"""

PROFILE_BASE = 0x1B00
PROFILE_LIMIT = 0x2700
NULL = 0x262E          # "null" - no function
A4A4 = 0xA4A4          # block commit marker / SLED "effect end"

# ---- single-instruction encodings (assembler 0x60ec6c) ---------------------
MOUSE_DOWN = {1: 0x2501, 2: 0x2502, 3: 0x2504, 4: 0x2508, 5: 0x2510}
MOUSE_UP   = {1: 0x2401, 2: 0x2402, 3: 0x2404, 4: 0x2408, 5: 0x2410}
# Buttons 6-8: the assembler has no mnemonic, but 0x25xx/0x24xx is a button
# bit-mask and the boot-mouse report has 8 button bits.  UNVERIFIED guess:
MOUSE_DOWN_GUESS = {6: 0x2520, 7: 0x2540, 8: 0x2580}
MOUSE_UP_GUESS   = {6: 0x2420, 7: 0x2440, 8: 0x2480}

WHEEL_UP, WHEEL_DOWN = 0x262B, 0x262C
DPI_UP, DPI_DOWN, DPI_PLUS, DPI_MINUS = 0x2626, 0x2624, 0x2627, 0x2625
SNIPER_IN, SNIPER_OUT = 0x2628, 0x2629          # "dpi accuratein/out"
PROFILE_CYCLE, PROFILE_UP, PROFILE_DOWN = 0x262A, 0x2622, 0x2623
LED_UP, LED_DOWN, LED_ROTATE = 0x2618, 0x2619, 0x261A
REPORT_RATE, SENSOR_LIFT = 0x260E, 0x260F
def SHOOT_INDEX(n): return 0x2610 + (n - 1)     # n = 1..8 (fire mode select)

def key_down(usage):
    """HID keyboard usage (page 7). Modifiers 0xe0-0xe7 use the mask form."""
    if 0xE0 <= usage <= 0xE7:
        return 0x2300 | (1 << (usage - 0xE0))
    assert 0 <= usage <= 0xFF
    return 0x2100 + usage

def key_up(usage):
    if 0xE0 <= usage <= 0xE7:
        return 0x2200 | (1 << (usage - 0xE0))
    return 0x2000 + usage

def consumer_down(usage): return 0x3400 + usage   # assembler: 0x3400+x
def consumer_up(usage):   return 0x3000 + usage   # assembler: 0x3000+x
def system_down(usage):   return 0x3900 + usage
def system_up(usage):     return 0x3800 + usage

# convenient (press, release) pairs
def button(n):
    if n in MOUSE_DOWN:
        return (MOUSE_DOWN[n], MOUSE_UP[n])
    return (MOUSE_DOWN_GUESS[n], MOUSE_UP_GUESS[n])

def key(usage): return (key_down(usage), key_up(usage))
def action(word): return (word, NULL)
DISABLED = (NULL, NULL)

# Default V7M trigger map as in DefaultLog/.../Mouse.xml (Trigger001..024).
# Which physical button each trigger index is must be confirmed on the
# device (use discovery_mapping()).
DEFAULT_MAPPING = {
    1: button(1), 2: button(2), 3: button(3), 4: button(4), 5: button(5),
    9: action(SHOOT_INDEX(1)), 10: action(SHOOT_INDEX(2)),
    11: action(SHOOT_INDEX(3)), 12: action(SHOOT_INDEX(4)),
    13: action(DPI_UP),                  # "Sensitivity Cycle" - guess (0x2626)
    14: (SNIPER_IN, SNIPER_OUT),         # "Sniper rifle 1"
}

def discovery_mapping():
    """Buttons 1-5 normal, every other trigger n -> F13+ (HID 0x68...)."""
    m = {i: button(i) for i in range(1, 6)}
    for t in range(6, 18):             # F13..F24 = HID 0x68..0x73
        m[t] = key(0x68 + (t - 6))
    for t in range(18, 25):            # keypad 1..7 = HID 0x59..0x5f
        m[t] = key(0x59 + (t - 18))
    return m


def build_profile(mapping=None, *, profiles=1, colors=None, effect=1,
                  option=0x0000, debounce=1, wheel=None, keyboard=None):
    """Return (words, chunks).

    words  : full profile image (list of 16-bit words, index 0 = 0x1b00)
    chunks : [(word_addr, [<=16 words])] in write order, exactly as the app
             writes them (16-word chunks from the base, last chunk zero-padded)

    mapping : {trigger 1..24: (press_word, release_word)}; missing -> NULL
    profiles: number of hardware profiles (all identical here)
    colors  : list of 0xRRGGBB per profile (wheel LED colour per profile)
    wheel   : (slot0, slot1) words; default (WHEEL_DOWN, WHEEL_UP) - order is
              a guess, swap if scrolling is inverted
    keyboard: list of 162 (press, release) pairs or None (all NULL)
    """
    mapping = DEFAULT_MAPPING if mapping is None else mapping
    P = profiles
    colors = colors or [0xFF0000, 0x00FF00, 0xFFFF00, 0x0000FF,
                        0x00FFFF, 0xFF00FF, 0xFFFFFF][:P]
    assert len(colors) == P and 1 <= P <= 7
    wheel = wheel or (WHEEL_DOWN, WHEEL_UP)

    w = [0] * 16                       # header, filled at the end
    # (no macros: the 84-word macro area of the stock profile is omitted)

    # shoot table: 22 words
    shoot_root = len(w)
    w += [NULL] * 8                    # shoot 1..8 press scripts
    w += [NULL] * 8                    # shoot 1..8 release scripts
    w += [0, 0x0064, 0x0064, 0x0064, 0, 0]   # params(1..4), unused, key9 flags

    # backlight: per profile (effect<<8 | R), (G<<8 | B)
    bl_root = len(w)
    for c in colors:
        r, g, b = (c >> 16) & 0xFF, (c >> 8) & 0xFF, c & 0xFF
        w += [(effect << 8) | r, (g << 8) | b]

    # mouse key table: 24 x (press, release), deduplicated across profiles
    mt = len(w)
    for t in range(1, 25):
        p, r = mapping.get(t, DISABLED)
        w += [p & 0xFFFF, r & 0xFFFF]
    mouse_root = len(w)
    w += [mt] * P

    # wheel table: 2 words per profile (NOT deduplicated)
    wt = []
    for _ in range(P):
        wt.append(len(w))
        w += list(wheel)
    wheel_root = len(w)
    w += wt

    # keyboard key table: 162 x (press, release), deduplicated
    kt = len(w)
    kb = keyboard or [DISABLED] * 162
    assert len(kb) == 162
    for p, r in kb:
        w += [p, r]
    kb_root = len(w)
    w += [kt] * P

    # SLED tail (no-norflash path): 5 modes of (content..., a4a4), then
    # root + 5 x (L=start, H=0).  Content left empty (guess, see spec).
    starts = []
    for _ in range(5):
        starts.append(len(w))
        w.append(A4A4)
    sled_root = len(w)
    for s in starts:
        w += [s, 0]

    # header
    w[0], w[1] = 0xFFFF, 0xFFFF
    w[4] = ((P - 1) << 8) | 0          # ValidCount-1 : current index
    w[5] = option                      # b7 swap L/R, b6 disable hw profile switch
    w[6] = debounce
    w[7], w[8], w[9] = mouse_root, wheel_root, kb_root
    w[10], w[11], w[12] = bl_root, shoot_root, 0xFFFF
    w[13], w[14], w[15] = sled_root, 0, 0
    w[2] = sum(w[4:]) & 0xFFFF
    w[3] = sum(i * x for i, x in enumerate(w) if i >= 4) & 0xFFFF

    assert PROFILE_BASE + len(w) <= PROFILE_LIMIT
    chunks = []
    for off in range(0, len(w), 16):
        c = w[off:off + 16]
        chunks.append((PROFILE_BASE + off, c + [0] * (16 - len(c))))
    return w, chunks


def write_profile(dev, words, chunks, commit_word1=False):
    """Write sequence used by the app (0x43b1e8, internal-flash branch)."""
    import time
    dev.flash_mode(True)
    time.sleep(0.003)
    try:
        for addr, c in chunks:
            dev.write_words(addr, c, 0x80)
        dev.write_words(PROFILE_BASE, [A4A4], 0x00)
        if commit_word1:               # current app also does this; stock
            dev.write_words(PROFILE_BASE + 1, [A4A4], 0x00)  # mouse had ffff
    finally:
        dev.flash_mode(False)
    return verify_profile(dev, words)


def verify_profile(dev, words):
    """Only the first 4 words of each 128-word block are readable (0x2f)."""
    bad = []
    for off in range(0, len(words), 128):
        hdr = dev.read_block_header(PROFILE_BASE + off)
        exp = list(words[off:off + 4])
        if off == 0:
            exp[0] = A4A4
            hdr[1] = exp[1]            # word1 may be ffff or a4a4
        n = min(4, len(words) - off)
        if hdr[:n] != exp[:n]:
            bad.append((hex(PROFILE_BASE + off), [hex(x) for x in hdr],
                        [hex(x) for x in exp]))
    return bad


def model_of_stock_profile(P=3, macro_words=84):
    """Offsets predicted for the stock profile; checked against live reads:
    0x1b80 -> 2501 2401 2502 2402 (mouse table @0x80), 0x1d00 -> 00bc x3
    (keyboard root @0x200), keyboard table @0xbc."""
    shoot = 16 + macro_words
    bl = shoot + 22
    mt = bl + 2 * P
    mroot = mt + 48
    wt = mroot + P
    wroot = wt + 2 * P
    kt = wroot + P
    kroot = kt + 324
    return dict(shoot=shoot, backlight=bl, mouse_table=mt, mouse_root=mroot,
                wheel=wt, wheel_root=wroot, kb_table=kt, kb_root=kroot)


if __name__ == "__main__":
    m = model_of_stock_profile()
    assert m["mouse_table"] == 0x80 and m["kb_table"] == 0xBC and m["kb_root"] == 0x200, m
    words, chunks = build_profile()
    print(f"{len(words)} words, {len(chunks)} chunks, header "
          f"{[hex(x) for x in words[:16]]}")
