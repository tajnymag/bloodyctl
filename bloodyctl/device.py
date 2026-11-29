"""Low-level access to the A4Tech Bloody vendor HID interface.

All configuration goes through 72-byte HID *feature* reports with report ID 7
on the vendor interface (usage page 0xFF30). Byte 1 is the opcode. A command
is sent with SET_FEATURE and its reply is fetched with GET_FEATURE.

Protocol notes (reverse engineered from BloodyWorkShop8.exe):
  0x05            device info (block addresses, ids)
  0x0d            set live sensitivity (RAM only)
  0x11            backlight brightness, byte4=0x80 -> write, data[0]=0..3
  0x1f            firmware info (sensor id, fw version)
  0x20            flash-write mode on/off (byte7=1/0), poll until data[0]==0
  0x2f            flash data access: read header of a 128-word block /
                  write n words: [07 2f ((n-1)<<3)|1 hi lo flag 00 00] + data
"""

import fcntl
import glob
import os
import time

VENDOR_ID = 0x09DA
REPORT_ID = 7
REPORT_LEN = 72

_IOC_RW = 3


def _ioc(nr, size):
    return (_IOC_RW << 30) | (size << 16) | (ord("H") << 8) | nr


def HIDIOCSFEATURE(n):
    return _ioc(0x06, n)


def HIDIOCGFEATURE(n):
    return _ioc(0x07, n)


class BloodyError(Exception):
    pass


def find_hidraw():
    """Return /dev/hidrawN of the vendor config interface of a Bloody mouse."""
    for node in sorted(glob.glob("/sys/class/hidraw/hidraw*")):
        try:
            with open(os.path.join(node, "device/uevent")) as f:
                uevent = f.read()
            if f"{VENDOR_ID:08X}" not in uevent.upper():
                continue
            with open(os.path.join(node, "device/report_descriptor"), "rb") as f:
                rdesc = f.read()
        except OSError:
            continue
        # Feature report: Report Count 0x47 (71), Feature (Data,Var,Abs)
        if b"\x85\x07" in rdesc and b"\x95\x47\xb1\x02" in rdesc:
            return "/dev/" + os.path.basename(node)
    return None


class Device:
    def __init__(self, path=None):
        path = path or find_hidraw()
        if not path:
            raise BloodyError("No A4Tech Bloody mouse config interface found "
                              "(is the udev rule installed?)")
        self.path = path
        try:
            self.fd = os.open(path, os.O_RDWR)
        except PermissionError:
            raise BloodyError(f"Permission denied on {path}; install "
                              "udev/70-bloody.rules and replug the mouse")

    def close(self):
        os.close(self.fd)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()

    # -- raw transport -----------------------------------------------------
    def set_feature(self, data):
        buf = bytearray(REPORT_LEN)
        buf[: len(data)] = bytes(data)
        buf[0] = REPORT_ID
        fcntl.ioctl(self.fd, HIDIOCSFEATURE(REPORT_LEN), bytes(buf))

    def get_feature(self):
        buf = bytearray(REPORT_LEN)
        buf[0] = REPORT_ID
        fcntl.ioctl(self.fd, HIDIOCGFEATURE(REPORT_LEN), buf, True)
        return bytes(buf)

    def command(self, header, data=b"", reply=True):
        """Send an 8-byte header (+ payload at offset 8), return the reply."""
        pkt = bytearray(REPORT_LEN)
        pkt[0] = REPORT_ID
        pkt[1 : len(header)] = bytes(header[1:])
        pkt[8 : 8 + len(data)] = bytes(data)
        self.set_feature(pkt)
        if not reply:
            return None
        r = self.get_feature()
        if r[1] != pkt[1]:
            raise BloodyError(f"unexpected reply to opcode {pkt[1]:#04x}: {r[:8].hex()}")
        return r

    def read(self, opcode, b2=0, b3=0, b4=0, b5=0, b6=0, b7=0, length=64):
        return self.command([REPORT_ID, opcode, b2, b3, b4, b5, b6, b7])[8 : 8 + length]

    def write(self, opcode, data, b2=0, b3=0, b4=0x80, b5=0, b6=0, b7=0):
        self.command([REPORT_ID, opcode, b2, b3, b4, b5, b6, b7], data)

    # -- high level ----------------------------------------------------------
    def info(self):
        d = self.read(0x05, length=0x28)
        fw = self.read(0x1F, length=10)
        word = lambda b, o: b[o] | (b[o + 1] << 8)
        return {
            "sense_block": word(d, 4),
            "profile_block": word(d, 6),
            "profile_end": word(d, 8),
            "fw_id": word(fw, 6),
            "fw_version": fw[4],
            "raw_info": d.hex(" "),
            "raw_fw": fw.hex(" "),
        }

    def get_backlight(self):
        return self.read(0x11, length=1)[0]

    def set_backlight(self, level):
        if not 0 <= level <= 3:
            raise BloodyError("backlight level must be 0..3")
        self.write(0x11, bytes([level]), b4=0x80)

    def set_live_sensitivity(self, data8):
        """Opcode 0x0d: apply a DPI level immediately (not persisted)."""
        self.write(0x0D, bytes(data8), b4=0)

    # -- flash ---------------------------------------------------------------
    def flash_mode(self, on, timeout=2.0):
        end = time.time() + timeout
        while True:
            r = self.read(0x20, b7=1 if on else 0, length=1)
            time.sleep(0.003)
            if r[0] == 0:
                return
            if time.time() > end:
                raise BloodyError("mouse did not acknowledge flash mode")

    def read_block_header(self, addr):
        d = self.read(0x2F, b3=addr >> 8, b4=addr & 0xFF, length=8)
        return [d[i] | (d[i + 1] << 8) for i in range(0, 8, 2)]

    def write_words(self, addr, words, flag):
        n = len(words)
        assert 1 <= n <= 16
        data = b"".join(bytes([w & 0xFF, w >> 8]) for w in words)
        self.command([REPORT_ID, 0x2F, ((n - 1) << 3) | 1, addr >> 8,
                      addr & 0xFF, flag, 0, 0], data, reply=False)

    def write_block(self, addr, words):
        """Write a 128-word config block the way the Windows app does.

        Words 0..3 of `words` are ignored; the header (marker, sum, weighted
        sum) is computed here. The block is committed by writing 0xa4a4 to
        word 0 last, so an interrupted write leaves an invalid (ignored) block.
        """
        assert len(words) == 128
        w = list(words)
        s, ws = block_checksum(w)
        w[0:4] = [0xFFFF, 0xFFFF, s, ws]
        self.flash_mode(True)
        try:
            for off in range(0, 128, 16):
                self.write_words(addr + off, w[off : off + 16], 0x80)
            self.write_words(addr, [0xA4A4], 0x00)
        finally:
            self.flash_mode(False)
        hdr = self.read_block_header(addr)
        if hdr[0] != 0xA4A4 or hdr[2] != s or hdr[3] != ws:
            raise BloodyError(f"verify failed, header now {[hex(x) for x in hdr]}")


def block_checksum(words):
    s = sum(words[4:128]) & 0xFFFF
    ws = sum(i * words[i] for i in range(4, 128)) & 0xFFFF
    return s, ws
