"""hw.py - STC ARGB MCU I2C access (LecooH810 / MaxSun "商科 H810M").

Protocol notes (detail in STC-ARGB-notes.md):
  - MCU: I2C address 0x43 on _SB.PC02.I2C2 (PCI 0000:80:15.2 -> /dev/i2c-N)
  - info block: write 1 byte 0x00 (sets sequential read pointer), read 64 bytes.
    byte 0..14 = "ISK0001FW0011AP"; byte 0x26/0x27 = zone1 / zone2 LED count.
  - SetEffect frame: [0x00, 0x53, 0x02, n1, n2] + (n1+n2) * (G, R, B).
    all-zero payload = lighting off; non-zero = static colour frame.
"""
from __future__ import annotations

import ctypes
import fcntl
import glob
import os
import time

I2C_RDWR = 0x0707
I2C_M_RD = 0x0001
MCU_ADDR = 0x43
DEFAULT_HINT = "0000:80:15.2"
INFO_LEN = 0x40


class DeviceError(RuntimeError):
    """Raised when the STC MCU cannot be reached or does not answer."""


class _I2cMsg(ctypes.Structure):
    _fields_ = [
        ("addr", ctypes.c_uint16),
        ("flags", ctypes.c_uint16),
        ("len", ctypes.c_uint16),
        ("buf", ctypes.c_void_p),
    ]


class _I2cRdwrData(ctypes.Structure):
    _fields_ = [
        ("msgs", ctypes.POINTER(_I2cMsg)),
        ("nmsgs", ctypes.c_uint32),
    ]


def find_bus(hint: str = DEFAULT_HINT) -> int:
    """Return the i2c-dev bus number whose sysfs path matches *hint*.

    Falls back to bus 2 (the value observed on this machine) when no match
    is found.  This keeps the daemon working if udev probes adapters in a
    different order on another kernel.
    """
    for path in sorted(glob.glob("/sys/class/i2c-dev/i2c-*")):
        real = os.path.realpath(os.path.join(path, "device"))
        if hint in real:
            name = os.path.basename(path)  # i2c-2
            suffix = name.split("-", 1)[1] if "-" in name else ""
            if suffix.isdigit():
                return int(suffix)
    return 2


def _xfer(fd: int, addr: int, wbuf: bytes | None = None, rlen: int = 0):
    """Run one I2C_RDWR ioctl.  wbuf and rlen can be combined (repeated start)."""
    msgs = []
    w = None
    r = None
    if wbuf is not None:
        w = ctypes.create_string_buffer(bytes(wbuf), len(wbuf))
        msgs.append(_I2cMsg(addr, 0, len(wbuf), ctypes.cast(w, ctypes.c_void_p)))
    if rlen:
        r = ctypes.create_string_buffer(rlen)
        msgs.append(_I2cMsg(addr, I2C_M_RD, rlen, ctypes.cast(r, ctypes.c_void_p)))
    if not msgs:
        raise DeviceError("empty i2c transfer")
    arr = (_I2cMsg * len(msgs))(*msgs)
    data = _I2cRdwrData(ctypes.cast(arr, ctypes.POINTER(_I2cMsg)), len(msgs))
    rc = fcntl.ioctl(fd, I2C_RDWR, bytearray(bytes(data)))
    if rc != len(msgs):
        raise DeviceError("i2c ioctl returned %d (expected %d)" % (rc, len(msgs)))
    return r.raw if r is not None else b""


class STCDevice:
    """Thin driver for the STC lighting MCU."""

    def __init__(self, hint: str = DEFAULT_HINT):
        self.hint = hint
        self.fd: int | None = None
        self.bus: int | None = None
        self.n1 = 64
        self.n2 = 64
        self.fw = ""
        self.signature = False
        self.raw_info = b""

    # -- lifecycle -------------------------------------------------------
    @property
    def is_open(self) -> bool:
        return self.fd is not None

    @property
    def n(self) -> int:
        return self.n1 + self.n2

    def open(self) -> "STCDevice":
        self.close()
        self.bus = find_bus(self.hint)
        path = "/dev/i2c-%d" % self.bus
        try:
            self.fd = os.open(path, os.O_RDWR)
        except OSError as exc:
            raise DeviceError("open %s: %s" % (path, exc)) from exc
        try:
            self._probe()
        except Exception:
            os.close(self.fd)
            self.fd = None
            raise
        return self

    def close(self) -> None:
        if self.fd is not None:
            try:
                os.close(self.fd)
            except OSError:
                pass
            self.fd = None

    # -- protocol --------------------------------------------------------
    def _read_info_raw(self) -> bytes:
        if self.fd is None:
            raise DeviceError("device not open")
        # S Addr W [0x00] Sr Addr R [64 bytes] P
        return _xfer(self.fd, MCU_ADDR, b"\x00", INFO_LEN)

    def _probe(self) -> None:
        info = self._read_info_raw()
        if len(info) != INFO_LEN:
            raise DeviceError("short info block (%d bytes)" % len(info))
        self.raw_info = info
        self.signature = (info[0:3] == b"ISK" and info[13:15] == b"AP")
        self.fw = info[9:13].decode("ascii", "replace").strip("\x00")
        if self.signature and (info[0x26] or info[0x27]):
            self.n1, self.n2 = info[0x26], info[0x27]
        else:
            self.n1, self.n2 = 64, 64
        if not self.signature:
            raise DeviceError(
                "STC MCU signature not found (got %r)" % info[:6]
            )

    def write_frame(self, pixels) -> float:
        """Send one SetEffect frame.

        *pixels* is an iterable of (r, g, b) tuples, each 0..255, with
        len(pixels) == self.n.  Returns the elapsed milliseconds.
        """
        if self.fd is None:
            raise DeviceError("device not open")
        pixels = list(pixels)
        if len(pixels) != self.n:
            raise ValueError("expected %d pixels, got %d" % (self.n, len(pixels)))
        buf = bytearray(5 + 3 * len(pixels))
        buf[0] = 0x00
        buf[1] = 0x53
        buf[2] = 0x02
        buf[3] = self.n1
        buf[4] = self.n2
        j = 5
        for r, g, b in pixels:
            ri = 0 if r < 0 else 255 if r > 255 else int(r)
            gi = 0 if g < 0 else 255 if g > 255 else int(g)
            bi = 0 if b < 0 else 255 if b > 255 else int(b)
            buf[j] = gi
            buf[j + 1] = ri
            buf[j + 2] = bi
            j += 3
        t0 = time.monotonic()
        _xfer(self.fd, MCU_ADDR, buf, 0)
        return (time.monotonic() - t0) * 1000.0