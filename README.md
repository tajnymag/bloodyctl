# bloodylinux

Configure the A4Tech Bloody V7M mouse on Linux. The official software is
Windows-only, and without it the double/triple-click modes on the top buttons
do nothing.

`bloodyctl` sets DPI levels, polling rate, LED brightness and the button
layout, including working fire modes. Settings are saved in the mouse, so
nothing runs in the background.

Unofficial, made by reverse engineering A4Tech's Bloody Workshop. Tested only
on a V7M (`09da:5936`, firmware F5).

## Install

Requires Python 3.11+. The udev rule lets your user access the mouse:

```sh
sudo cp udev/70-bloody.rules /etc/udev/rules.d/
sudo udevadm control --reload && sudo udevadm trigger
ln -s "$PWD/bin/bloodyctl" ~/.local/bin/
bloodyctl info
```

## Usage

```sh
bloodyctl dpi show
bloodyctl dpi set -l 400,800,1600,3200 -c 2   # levels, active level
bloodyctl dpi set -r 1000 -s 400              # polling rate (Hz), sniper DPI
bloodyctl dpi live 3                          # switch level without saving
bloodyctl backlight 2                         # brightness 0-3
bloodyctl buttons                             # write button layout
```

By default, `bloodyctl buttons` makes the top buttons switch between normal,
double-click and triple-click mode, with the wheel colour showing the mode.
To change clicks per mode or remap buttons to other buttons or single keys,
copy `buttons.example.toml` to `~/.config/bloodyctl/buttons.toml` and edit it.

## Caveats

- Writing a button layout replaces the factory one. It can't be backed up;
  restore it with Bloody Workshop on Windows.
- The wheel colour is fixed per mode, and key combos aren't supported. Use
  input-remapper or keyd for combos.
- The mouse can't report its settings, so `dpi show` shows the values last
  written by this tool.

Protocol notes for developers are in `notes/PROFILE_FORMAT.md` and
`bloodyctl/sense.py`.
