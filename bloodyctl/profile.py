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

# ---- macro-only instructions ------------------------------------------------
MACRO_END = 0x262F     # "macroending" - last word of every app-generated macro
STOP = 0x262D
def DELAY(ms):         # "delay n", 1..999 ms (assembler clamps to 999; 0 -> no-op)
    assert 1 <= ms <= 999
    return 0x2800 + ms
def DELAYS(n):         # "delays n", 1..255 (unit unknown, probably 1 s or 100 ms)
    assert 1 <= n <= 255
    return 0x2700 + n
def RGOTO(rel):        # "rgoto rel": relative jump, 13-bit two's complement
    return rel & 0x1FFF  # (app uses "rgoto -3"/"-2" in core-3 loops; untested)
def GOTO_OFFSET(off):  # absolute jump to profile word offset (0x1b00-relative)
    assert 0 <= off < 0x1000
    return 0xC000 | off  # app writes 0xc010+N, N = index in macro stream @16

def burst_macro(clicks, press_ms=25, gap_ms=85, button_n=1):
    """Exactly what the app generates for 'A-Left key double/triple/four
    combos' on cores 1/2/4 (0x62aee4): LeftDown, delay 25, LeftUp, delay 85,
    ..., LeftUp, MacroEnding."""
    d, u = MOUSE_DOWN[button_n], MOUSE_UP[button_n]
    out = []
    for i in range(clicks):
        out += [d, DELAY(press_ms), u]
        if i != clicks - 1:
            out.append(DELAY(gap_ms))
    return out + [MACRO_END]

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


def _resolve(item, macros):
    """item: int word, or list/tuple of words (macro). Returns a key word."""
    if isinstance(item, int):
        return item & 0xFFFF
    seq = [x & 0xFFFF for x in item]
    if len(seq) == 1:                  # app: single instruction -> direct word
        return seq[0]
    key_ = tuple(seq)
    if key_ not in macros:             # app de-duplicates identical scripts
        macros[key_] = sum(len(m) for m in macros)
    return 0xC010 + macros[key_]


def build_profile(mapping=None, *, profiles=1, colors=None, effect=1,
                  option=0x0000, debounce=1, wheel=None, keyboard=None,
                  shoot=None, shoot_params=(0, 0x0064, 0x0064, 0x0064),
                  shoot_flags=0):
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
    shoot   : {n (2..8): (press, release)} fire-mode scripts run in place of
              the left button while SHOOT_INDEX(n) is active. press/release
              (also mapping entries) may be an int word or a list of words;
              lists become macros (stream at offset 16, key word 0xc010+N).
    """
    mapping = DEFAULT_MAPPING if mapping is None else mapping
    P = profiles
    colors = colors or [0xFF0000, 0x00FF00, 0xFFFF00, 0x0000FF,
                        0x00FFFF, 0xFF00FF, 0xFFFFFF][:P]
    assert len(colors) == P and 1 <= P <= 7
    wheel = wheel or (WHEEL_DOWN, WHEEL_UP)

    # resolve scripts first (compile order in the app: per-profile triggers,
    # wheel, keyboard, then shoot scripts; only matters for macro placement)
    macros = {}
    keys = []
    for t in range(1, 25):
        p, r = mapping.get(t, DISABLED)
        keys.append((_resolve(p, macros), _resolve(r, macros)))
    shoot = shoot or {}
    sp, sr = [NULL] * 8, [NULL] * 8    # shoot 1 is fixed "no function"
    for n, (p, r) in shoot.items():
        assert 2 <= n <= 8, "shoot 1 is fixed (normal left button)"
        sp[n - 1], sr[n - 1] = _resolve(p, macros), _resolve(r, macros)

    w = [0] * 16                       # header, filled at the end
    for m in macros:                   # macro stream (MCU internal program)
        w += list(m)

    # shoot table: 22 words
    shoot_root = len(w)
    w += sp + sr
    w += list(shoot_params) + [0, shoot_flags]  # params(1..4), unused, flags

    # backlight: per profile (effect<<8 | R), (G<<8 | B)
    bl_root = len(w)
    for c in colors:
        r, g, b = (c >> 16) & 0xFF, (c >> 8) & 0xFF, c & 0xFF
        w += [(effect << 8) | r, (g << 8) | b]

    # mouse key table: 24 x (press, release), deduplicated across profiles
    mt = len(w)
    for p, r in keys:
        w += [p, r]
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


def firemode_profile(counts=(1, 2, 3), interval_ms=85, press_ms=25,
                     base_mapping=None, top_triggers=(9, 10, 11), **kw):
    """Stock-like fire modes: top button k selects SHOOT_INDEX(k); in mode n
    a left click sends counts[n-1] clicks. Mode 1 is fixed by the firmware
    (shoot 1 = normal left button), so counts[0] must be 1."""
    assert counts[0] == 1, "mode 1 is always a normal click"
    mapping = dict(DEFAULT_MAPPING if base_mapping is None else base_mapping)
    shoot = {}
    for k, trig in enumerate(top_triggers[:len(counts)], start=1):
        mapping[trig] = action(SHOOT_INDEX(k))
        if k >= 2:
            c = counts[k - 1]
            shoot[k] = (burst_macro(c, press_ms, interval_ms) if c > 1
                        else MOUSE_DOWN[1],        # 1 click: plain down/up
                        NULL if c > 1 else MOUSE_UP[1])
    return build_profile(mapping, shoot=shoot, **kw)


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


# ---- user-facing config ------------------------------------------------------
# Physical button -> trigger slot, confirmed on a V7M with discovery_mapping().
BUTTONS = {"left": 1, "right": 2, "middle": 3, "back": 4, "forward": 5,
           "top1": 9, "top2": 10, "top3": 11}   # top1 = front-most top button

def _hid_keys():
    k = {}
    for i, c in enumerate("abcdefghijklmnopqrstuvwxyz"):
        k[c] = 0x04 + i
    for i, c in enumerate("1234567890"):
        k[c] = 0x1E + i
    for i in range(1, 13):
        k[f"f{i}"] = 0x3A + i - 1
    for i in range(13, 25):
        k[f"f{i}"] = 0x68 + i - 13
    k.update({"enter": 0x28, "esc": 0x29, "backspace": 0x2A, "tab": 0x2B,
              "space": 0x2C, "minus": 0x2D, "equal": 0x2E, "leftbrace": 0x2F,
              "rightbrace": 0x30, "backslash": 0x31, "semicolon": 0x33,
              "apostrophe": 0x34, "grave": 0x35, "comma": 0x36, "dot": 0x37,
              "slash": 0x38, "capslock": 0x39, "sysrq": 0x46, "scrolllock": 0x47,
              "pause": 0x48, "insert": 0x49, "home": 0x4A, "pageup": 0x4B,
              "delete": 0x4C, "end": 0x4D, "pagedown": 0x4E, "right": 0x4F,
              "left": 0x50, "down": 0x51, "up": 0x52, "numlock": 0x53,
              "compose": 0x65, "mute": 0x7F, "volumeup": 0x80, "volumedown": 0x81,
              "leftctrl": 0xE0, "leftshift": 0xE1, "leftalt": 0xE2, "leftmeta": 0xE3,
              "rightctrl": 0xE4, "rightshift": 0xE5, "rightalt": 0xE6,
              "rightmeta": 0xE7})
    for i in range(1, 10):
        k[f"kp{i}"] = 0x59 + i - 1
    k["kp0"] = 0x62
    return k

HID_KEYS = _hid_keys()

SPECIAL = {"disabled": DISABLED, "dpi-up": action(DPI_UP),
           "dpi-down": action(DPI_DOWN), "dpi-cycle": action(DPI_UP),
           "sniper": (SNIPER_IN, SNIPER_OUT), "profile-cycle": action(PROFILE_CYCLE),
           "wheel-up": action(WHEEL_UP), "wheel-down": action(WHEEL_DOWN)}

def parse_action(s):
    """'button:1'..'button:5', 'key:f13', 'fire:1'..'fire:8', or a SPECIAL name.

    Only single keys are exposed here (combos would be possible as firmware
    macros, but are not implemented in the config).
    """
    s = s.strip().lower()
    if s in SPECIAL:
        return SPECIAL[s]
    kind, _, arg = s.partition(":")
    if kind == "button" and arg.isdigit() and 1 <= int(arg) <= 5:
        return button(int(arg))
    if kind == "key" and arg.removeprefix("key_") in HID_KEYS:
        return key(HID_KEYS[arg.removeprefix("key_")])
    if kind == "fire" and arg.isdigit() and 1 <= int(arg) <= 8:
        return action(SHOOT_INDEX(int(arg)))
    raise ValueError(f"unknown action {s!r}")

# Default: stock-like. Top buttons select fire mode 1/2/3 (wheel colour shows
# the mode); in mode n a left click is sent as counts[n-1] clicks.
DEFAULT_CONFIG = {"left": "button:1", "right": "button:2", "middle": "button:3",
                  "back": "button:4", "forward": "button:5",
                  "top1": "fire:1", "top2": "fire:2", "top3": "fire:3"}


def shoot_from_config(fm):
    """[firemode] counts = [1, 2, 3, 4], interval_ms, press_ms -> shoot dict."""
    counts = fm.get("counts", [1, 2, 3, 4])
    interval, press = fm.get("interval_ms", 85), fm.get("press_ms", 25)
    if not (1 <= len(counts) <= 8 and all(isinstance(c, int) and 1 <= c <= 20
                                          for c in counts)):
        raise ValueError("firemode counts: list of 1..8 integers in 1..20")
    if counts[0] != 1:
        raise ValueError("firemode: mode 1 is always a normal click (counts[0] = 1)")
    if not (10 <= press <= 999 and 10 <= interval <= 999):
        raise ValueError("firemode press_ms/interval_ms must be 10..999")
    shoot = {}
    for n, c in enumerate(counts, start=1):
        if n >= 2:
            shoot[n] = ((burst_macro(c, press, interval), NULL) if c > 1
                        else (MOUSE_DOWN[1], MOUSE_UP[1]))
    return shoot

def mapping_from_config(cfg):
    m = {}
    for name, act in {**DEFAULT_CONFIG, **cfg}.items():
        if name not in BUTTONS:
            raise ValueError(f"unknown button {name!r}; known: {', '.join(BUTTONS)}")
        m[BUTTONS[name]] = parse_action(act)
    return m
