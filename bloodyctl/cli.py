"""bloodyctl - configure A4Tech Bloody (V7M and similar SN8/P3305) mice on Linux."""

import argparse
import json
import os
import sys

from .device import Device, BloodyError, block_checksum
from .sense import SenseConfig, identify, regs_to_cpi, RATES

STATE_DIR = os.path.join(os.environ.get("XDG_CONFIG_HOME",
                                        os.path.expanduser("~/.config")), "bloodyctl")
STATE_FILE = os.path.join(STATE_DIR, "state.json")


def load_state():
    try:
        with open(STATE_FILE) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_state(st):
    os.makedirs(STATE_DIR, exist_ok=True)
    tmp = STATE_FILE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(st, f, indent=2)
    os.replace(tmp, STATE_FILE)


def current_sense(dev, quiet=False):
    """Return the SenseConfig stored in the mouse, or None if unknown."""
    addr = dev.info()["sense_block"]
    hdr = dev.read_block_header(addr)
    if hdr[0] != 0xA4A4:
        return None
    st = load_state().get("sense")
    if st:
        cfg = SenseConfig.from_dict(st)
        if block_checksum(cfg.words()) == (hdr[2], hdr[3]):
            return cfg
    hits = identify(hdr)
    if hits:
        if not quiet and len(hits) > 1:
            print("note: config recovered from checksum; picked the most "
                  "plausible of several candidates", file=sys.stderr)
        return hits[0]
    return None


def parse_levels(s):
    out = []
    for part in s.split(","):
        if "x" in part:
            x, y = part.split("x")
            out.append((int(x), int(y)))
        else:
            out.append((int(part), int(part)))
    return out


def cmd_info(dev, a):
    i = dev.info()
    print(f"device:          {dev.path}")
    print(f"firmware:        id {i['fw_id']:#05x}, version {i['fw_version']:#04x}")
    print(f"sense block:     {i['sense_block']:#06x}")
    print(f"profile area:    {i['profile_block']:#06x}..{i['profile_end']:#06x}")
    print(f"backlight:       {dev.get_backlight()}")
    if a.verbose:
        print(f"raw 0x05:        {i['raw_info']}")
        print(f"raw 0x1f:        {i['raw_fw']}")


def cmd_backlight(dev, a):
    if a.level is None:
        print(dev.get_backlight())
    else:
        dev.set_backlight(a.level)


def show_sense(cfg):
    for i, (x, y) in enumerate(cfg.levels):
        mark = "*" if i == cfg.current else " "
        rx, ry = regs_to_cpi(cfg.words()[6 + 3 * i: 9 + 3 * i])
        xy = f"{x}" if x == y else f"{x}x{y}"
        print(f" {mark} level {i + 1}: {xy:>9} CPI   (sensor actual ~{rx}x{ry})")
    print(f"   polling rate: {cfg.rate} Hz")
    print(f"   sniper CPI:   {cfg.sniper}")


def cmd_dpi(dev, a):
    cfg = current_sense(dev)
    if a.action == "show":
        if cfg is None:
            print("unknown (block written by a configuration this tool does not "
                  "recognise); use 'dpi set' to define it")
            return 1
        show_sense(cfg)
        return 0

    if a.action == "live":
        if cfg is None:
            raise BloodyError("current config unknown; run 'dpi set' first")
        lvl = a.level - 1
        if not 0 <= lvl < len(cfg.levels):
            raise BloodyError(f"level must be 1..{len(cfg.levels)}")
        dev.set_live_sensitivity(cfg.live_command(lvl))
        return 0

    # set
    base = cfg or SenseConfig([800, 1000, 1200, 1600, 3200], 2)
    levels = parse_levels(a.levels) if a.levels else base.levels
    current = (a.current - 1) if a.current else min(base.current, len(levels) - 1)
    new = SenseConfig(levels, current,
                      a.rate or base.rate,
                      base.flags if a.flags is None else a.flags,
                      a.sniper or base.sniper)
    addr = dev.info()["sense_block"]
    dev.set_live_sensitivity(new.live_command())
    dev.write_block(addr, new.words())
    st = load_state()
    st["sense"] = new.to_dict()
    save_state(st)
    show_sense(new)
    return 0


def cmd_buttons(dev, a):
    from . import profile
    cfg = {}
    path = a.config or os.path.join(STATE_DIR, "buttons.toml")
    if os.path.exists(path):
        import tomllib
        with open(path, "rb") as f:
            cfg = tomllib.load(f)
    elif a.config:
        raise BloodyError(f"{path} not found")
    color = a.color or cfg.get("led", {}).get("color", "ff0000")
    try:
        color = int(str(color).lstrip("#"), 16)
        mapping = profile.mapping_from_config(cfg.get("buttons", {}))
        shoot = profile.shoot_from_config(cfg.get("firemode", {}))
    except ValueError as e:
        raise BloodyError(str(e))
    words, chunks = profile.build_profile(mapping, profiles=1, colors=[color],
                                          shoot=shoot)
    for name, slot in profile.BUTTONS.items():
        p, r = mapping.get(slot, profile.DISABLED)
        print(f"  {name:8} {p:#06x}/{r:#06x}")
    counts = cfg.get("firemode", {}).get("counts", [1, 2, 3, 4])
    print(f"  fire modes: clicks per mode {counts}; {len(words)} words")
    if a.dry_run:
        return 0
    info = dev.info()
    if info["profile_block"] != profile.PROFILE_BASE:
        raise BloodyError(f"unexpected profile address {info['profile_block']:#x}")
    bad = profile.write_profile(dev, words, chunks)
    if bad:
        raise BloodyError(f"verify failed: {bad}")
    print("written and verified")
    return 0


def cmd_raw(dev, a):
    hdr = [int(x, 16) for x in a.bytes.split(",")]
    hdr = ([7] + hdr + [0] * 8)[:8]
    r = dev.command(hdr)
    print(r.hex(" "))


def main(argv=None):
    p = argparse.ArgumentParser(prog="bloodyctl", description=__doc__)
    p.add_argument("--device", help="hidraw node (auto-detected by default)")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("info", help="show device information")
    s.add_argument("-v", "--verbose", action="store_true")
    s.set_defaults(fn=cmd_info)

    s = sub.add_parser("backlight", help="get/set LED brightness (0-3)")
    s.add_argument("level", type=int, nargs="?")
    s.set_defaults(fn=cmd_backlight)

    s = sub.add_parser("dpi", help="sensitivity levels / polling rate")
    dsub = s.add_subparsers(dest="action", required=True)
    dsub.add_parser("show", help="show stored DPI levels")
    d = dsub.add_parser("set", help="write DPI levels to the mouse (persistent)")
    d.add_argument("-l", "--levels",
                   help="comma-separated CPI per level (1-5 levels), e.g. "
                        "400,800,1600 or 800x600 for separate X/Y")
    d.add_argument("-c", "--current", type=int, help="active level (1-based)")
    d.add_argument("-r", "--rate", type=int, choices=sorted(RATES),
                   help="polling rate in Hz")
    d.add_argument("-s", "--sniper", type=int, help="sniper-button CPI")
    d.add_argument("--flags", type=lambda v: int(v, 0), help=argparse.SUPPRESS)
    d = dsub.add_parser("live", help="switch active level now (not persistent)")
    d.add_argument("level", type=int)
    s.set_defaults(fn=cmd_dpi)

    s = sub.add_parser("buttons", help="write the firmware button map + wheel "
                                       "LED colour (~/.config/bloodyctl/buttons.toml)")
    s.add_argument("-c", "--config", help="TOML file with [buttons] and [led]")
    s.add_argument("--color", help=argparse.SUPPRESS)  # no effect on V7M
    s.add_argument("-n", "--dry-run", action="store_true")
    s.set_defaults(fn=cmd_buttons)

    s = sub.add_parser("raw", help="debug: send header bytes (hex, after the "
                                   "report id) and print the reply")
    s.add_argument("bytes", help="e.g. 05 or 11,00,00,00")
    s.set_defaults(fn=cmd_raw)

    a = p.parse_args(argv)
    try:
        with Device(a.device) as dev:
            return a.fn(dev, a) or 0
    except BloodyError as e:
        print(f"bloodyctl: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
