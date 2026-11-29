"""A DDC/CI monitor in software, speaking the real byte protocol.

Replaces os.open/read/write, fcntl.ioctl/flock and the bus search of the shared
code, so everything above the i2c device runs unchanged. Faults can be injected
to simulate another program talking to the same monitor.
"""

import contextlib
import os
import random
from threading import local as thread_local
from unittest import mock

HOST_ADDR = 0x51
DDC_ADDR = 0x37
EDID_ADDR = 0x50


def checksum(seed, data):
    for byte in data:
        seed ^= byte
    return seed


def frame(payload):
    msg = bytes([0x6E, 0x80 | len(payload)]) + bytes(payload)
    return msg + bytes([checksum(0x50, msg)])


NULL_MESSAGE = bytes([0x6E, 0x80, 0xBE])


def make_edid(vendor="TST", name="Virtual 27"):
    block = bytearray(128)
    block[:8] = b"\x00\xff\xff\xff\xff\xff\xff\x00"
    code = 0
    for char in vendor:
        code = (code << 5) | (ord(char) - ord("A") + 1)
    block[8:10] = bytes([code >> 8, code & 0xFF])
    text = name.encode("ascii") + b"\x0a"
    block[54:72] = b"\x00\x00\x00\xfc\x00" + text.ljust(13, b" ")[:13]
    return bytes(block)


class VirtualMonitor:
    def __init__(self, bus, caps, values, name="Virtual 27", vendor="TST", vcp_types=None):
        self.bus = bus
        self.caps = caps.encode("ascii")
        self.values = dict(values)          # code -> [current, maximum]
        self.vcp_types = vcp_types or {}
        self.edid = make_edid(vendor, name)
        self.address = None
        self.pending = NULL_MESSAGE
        self.writes = []                    # (code, value) the monitor received
        self.faults = []                    # functions reply -> reply, used once each
        self.fault_rate = 0.0
        self.random = random.Random(1)
        self.dead = False
        self.silent = False
        self.locked_by_other = False

    # ---- i2c device ------------------------------------------------------

    def write(self, data):
        if self.address == EDID_ADDR:
            return len(data)
        if self.dead:
            raise OSError(121, "Remote I/O error")
        assert data[0] == HOST_ADDR and checksum(0x6E, data[:-1]) == data[-1], data.hex()
        payload = data[2:-1]
        if payload[0] == 0x01:
            self.pending = self._get(payload[1])
        elif payload[0] == 0x03:
            code, value = payload[1], payload[2] << 8 | payload[3]
            self.writes.append((code, value))
            self.on_set(code, value)
            self.pending = NULL_MESSAGE
        elif payload[0] == 0xF3:
            offset = payload[1] << 8 | payload[2]
            self.pending = frame(bytes([0xE3, offset >> 8, offset & 0xFF]) + self.caps[offset:offset + 32])
        return len(data)

    def read(self, size):
        if self.address == EDID_ADDR:
            return self.edid
        if self.dead:
            raise OSError(121, "Remote I/O error")
        reply = NULL_MESSAGE if self.silent else self.pending
        if self.faults:
            reply = self.faults.pop(0)(reply)
        elif self.random.random() < self.fault_rate:
            reply = self._disturbed(reply)
        return reply.ljust(size, b"\x00")[:size]

    def _get(self, code):
        if code not in self.values:
            return frame([0x02, 0x01, code, 0, 0, 0, 0, 0])
        current, maximum = self.values[code]
        return frame([0x02, 0x00, code, self.vcp_types.get(code, 0),
                      maximum >> 8, maximum & 0xFF, current >> 8, current & 0xFF])

    def on_set(self, code, value):
        if code in self.values:
            self.values[code][0] = value

    # ---- faults ------------------------------------------------------------

    def _disturbed(self, reply):
        return self.random.choice([
            lambda: NULL_MESSAGE,
            lambda: reply[:-1] + bytes([reply[-1] ^ 0x55]),
            lambda: frame([0x02, 0x00, 0x10, 0, 0, 100, 0, 77]),   # answer for somebody else
            lambda: b"\x00" * len(reply),
            lambda: reply[:4],
            lambda: self._raise(),
        ])()

    @staticmethod
    def _raise():
        raise OSError(5, "Input/output error")


@contextlib.contextmanager
def installed(monitors, connectors=None, outputs=None, skip_sleep=False):
    """Make the given monitors the only i2c devices this process can see."""
    import fcntl
    from cinnamon_monitor import bus as bus_mod, monitor as monitor_mod
    from cinnamon_monitor.energy_shared import ddc

    by_fd = {10000 + m.bus: m for m in monitors}
    by_path = {"/dev/i2c-%d" % m.bus: 10000 + m.bus for m in monitors}
    held = thread_local()
    real = {"open": os.open, "read": os.read, "write": os.write, "close": os.close,
            "ioctl": fcntl.ioctl, "flock": fcntl.flock}

    def fake_open(path, *args, **kwargs):
        return by_path[path] if path in by_path else real["open"](path, *args, **kwargs)

    def fake_read(fd, size):
        return by_fd[fd].read(size) if fd in by_fd else real["read"](fd, size)

    def fake_write(fd, data):
        if fd not in by_fd:
            return real["write"](fd, data)
        if by_fd[fd].address == DDC_ADDR:
            assert getattr(held, "fd", None) == fd, "DDC transfer without the lock"
        return by_fd[fd].write(bytes(data))

    def fake_close(fd):
        return None if fd in by_fd else real["close"](fd)

    def fake_ioctl(fd, request, arg=0, *rest):
        if fd not in by_fd:
            return real["ioctl"](fd, request, arg, *rest)
        by_fd[fd].address = arg
        return 0

    def fake_flock(fd, operation):
        if fd not in by_fd:
            return real["flock"](fd, operation)
        if operation & fcntl.LOCK_UN:
            held.fd = None
        elif by_fd[fd].locked_by_other:
            raise BlockingIOError(11, "Resource temporarily unavailable")
        else:
            held.fd = fd

    with contextlib.ExitStack() as stack:
        for target, name, value in [
                (os, "open", fake_open), (os, "read", fake_read), (os, "write", fake_write),
                (os, "close", fake_close), (fcntl, "ioctl", fake_ioctl), (fcntl, "flock", fake_flock),
                (ddc, "candidate_buses", lambda: sorted(m.bus for m in monitors)),
                (monitor_mod, "connector_of_bus", lambda: dict(connectors or {})),
                (monitor_mod, "x11_outputs", lambda: list(outputs or []))]:
            stack.enter_context(mock.patch.object(target, name, value))
        if skip_sleep:
            # Only the DDC code, unittest and GLib keep the real clock
            clock = FakeClock()
            stack.enter_context(mock.patch.object(bus_mod, "time", clock))
            stack.enter_context(mock.patch.object(ddc, "time", clock))
        yield


class FakeClock:
    def __init__(self):
        self.now = 0.0

    def sleep(self, seconds):
        self.now += seconds

    def monotonic(self):
        return self.now


FULL_CAPS = ("(prot(monitor)type(lcd)model(FULL)cmds(01 02 03 0C E3 F3)"
             "vcp(02 04 05 08 0B 0C 10 12 13 14(01 05 08 0B) 16 18 1A 59 5A 5B 5C 5D 5E 60(0F 11 12) "
             "62 64 6B 6C 6E 70 72(05 78 FB 50 64 78 8C A0) 86(01 02 08) 87 8A 8D(01 02) 8F 90 91 "
             "9B 9C 9D 9E 9F A0 B0 CA(01 02) CC(02 03 04 05) D6(01 04 05) DC(00 03 05 F0 7F) E0 E1 FD)"
             "mccs_ver(2.2))")


def full_monitor(bus=20, **kwargs):
    values = {code: [50, 100] for code in (
        0x10, 0x12, 0x13, 0x16, 0x18, 0x1A, 0x59, 0x5A, 0x5B, 0x5C, 0x5D, 0x5E, 0x62, 0x64, 0x6B,
        0x6C, 0x6E, 0x70, 0x8A, 0x8F, 0x90, 0x91, 0x9B, 0x9C, 0x9D, 0x9E, 0x9F, 0xA0, 0x52)}
    values.update({0x04: [0, 1], 0x05: [0, 1], 0x08: [0, 1], 0x0B: [100, 0], 0x0C: [35, 63],
                   0x14: [0x05, 0x0B], 0x60: [0x0F, 0x12], 0x72: [0x7805, 0xFFFF], 0x86: [2, 8],
                   0x87: [5, 10], 0x8D: [2, 2], 0xB0: [0, 2], 0xCA: [0x0102, 2], 0xCC: [4, 5],
                   0xD6: [1, 5], 0xDC: [0, 5], 0xDF: [0x0202, 0xFFFF], 0xE0: [1, 1]})
    return VirtualMonitor(bus, FULL_CAPS, values, name=kwargs.pop("name", "Full 27"), **kwargs)
