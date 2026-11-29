# bloodylinux

Linux tools for the A4Tech Bloody V7M (USB `09da:5936`, Sonix SN8 MCU, PixArt
3305 sensor). Should work on similar SN8-based Bloody mice. Everything was
worked out by reverse engineering BloodyWorkShop8 (V2026.1111).

`bloodyctl` configures the mouse's flash: DPI table, polling rate, sniper CPI,
backlight brightness, and the button map including working double/triple-click
fire modes. Everything is stored in the mouse; nothing runs in the background.

Pure Python 3.11+, no dependencies.

## Setup

```sh
sudo cp udev/70-bloody.rules /etc/udev/rules.d/
sudo udevadm control --reload && sudo udevadm trigger
ln -s "$PWD/bin/bloodyctl" ~/.local/bin/
```

## bloodyctl

```sh
bloodyctl info                         # firmware id, block addresses, brightness
bloodyctl backlight 2                  # brightness 0-3
bloodyctl dpi show                     # stored DPI levels
bloodyctl dpi set -l 400,800,1600,3200 -c 2 -r 1000 -s 400
bloodyctl dpi set -l 800x600,1600      # separate X/Y CPI
bloodyctl dpi live 3                   # switch level now, not persisted
bloodyctl buttons                      # flash the button map (buttons.toml)
bloodyctl buttons -n                   # dry run: show what would be written
```

### Button map and fire modes

`bloodyctl buttons` writes the button profile into the mouse. The default
matches the stock behaviour but actually works on Linux:

* the three top buttons select fire mode 1 / 2 / 3, and the wheel LED colour
  shows the active mode
* in mode 1 the left button is normal; in mode 2 a left click sends a double
  click, in mode 3 a triple click (and mode 4 a quad click, if mapped)

All of this runs in the mouse's firmware; no daemon is needed. Copy
`buttons.example.toml` to `~/.config/bloodyctl/buttons.toml` to change the
clicks per mode, the timing, or what each button does. Buttons can also be
mapped to single keys, buttons 1-5, DPI up/down or sniper. The profile format is
documented in `notes/PROFILE_FORMAT.md`.

The wheel colour itself can't be chosen. The firmware picks it from the fire
mode and ignores the profile's colour field.

The mouse can't read back the contents of a config block, only a checksum
header. `dpi show` therefore uses the last values written by this tool
(`~/.config/bloodyctl/state.json`) when they match the checksum. Otherwise it
recovers factory-default style settings from the checksum alone.

## Protocol summary

All configuration goes through 72-byte HID feature reports, report ID 7, on
interface 2 (vendor page 0xFF30). Byte 1 is the opcode. Write commands use
SET_FEATURE; replies come back via GET_FEATURE. See `bloodyctl/device.py` and
`bloodyctl/sense.py` for details.

| opcode | meaning |
|---|---|
| 0x05 | device info: sense block 0x1a00, profile area 0x1b00..0x2700 |
| 0x0d | apply DPI level live (RAM) |
| 0x11 | backlight brightness (byte4 0x80 = write) |
| 0x13 | sensor tuning (lift-off) |
| 0x1f | firmware info (id 0x010, version 0xF5 = `V_P3305_010_*_F5`) |
| 0x20 | flash-write mode on/off, poll until ready |
| 0x2f | flash: read 128-word block header / write up to 16 words |

Config blocks are 128 words long. Header: `a4a4 ffff sum wsum`, where `sum` is
the 16-bit sum of words 4..127 and `wsum` is Σ i·w[i] over the same range. A
block is written in 16-word chunks with flag 0x80. The `a4a4` commit marker is
written to word 0 last.
