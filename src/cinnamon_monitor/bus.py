"""Robust DDC/CI transfers on top of the shared i2c code.

Another process (for example the cinnamon-energy-extension daemon) may talk to
the same monitor at any time. A DDC read is write + wait + read, so replies can
get mixed up. Hence:

* every transaction holds an flock() on the i2c device. That is advisory and
  only helps against programs doing the same (ddcutil does), but it is the lock
  other tools can join;
* every reply is validated completely (sender, length, opcode, VCP code,
  checksum) and the request is repeated when anything is off.
"""

import contextlib
import fcntl
import logging
import os
import time

from .energy_shared import ddc

log = logging.getLogger(__name__)

DDCError = ddc.DDCError

READ_ATTEMPTS = 8
# One lost fragment would make the whole page fail, so be more patient there
CAPS_ATTEMPTS = 24
LOCK_TIMEOUT = 3.0
# Longest fragment of a capabilities reply: 32 bytes data + 6 bytes framing
CAPS_REPLY_SIZE = 38
CAPS_MAX_LENGTH = 8192
REPLY_ADDR = 0x6E
REPLY_CHECKSUM_SEED = 0x50
DELAY_BEFORE_CAPS_READ = 0.06
# Monitors may need a while to apply a value before they answer again
DELAY_AFTER_SET = 0.08

# VCP codes this project never writes, whatever the caller asks for: factory
# resets, save settings, power mode and everything that is about brightness.
FORBIDDEN_WRITES = frozenset([0x04, 0x05, 0x06, 0x08, 0x0A, 0xB0, 0xD6, 0x10, 0x13, 0x6B])
FIRST_MANUFACTURER_CODE = 0xE0


class UnsupportedVCP(DDCError):
    """The monitor answered that it does not know this VCP code."""


class VCPValue:
    """Reply to a Get VCP Feature request."""

    def __init__(self, vcp_type, mh, ml, sh, sl):
        self.vcp_type = vcp_type
        self.mh, self.ml, self.sh, self.sl = mh, ml, sh, sl

    @property
    def maximum(self):
        return (self.mh << 8) | self.ml

    @property
    def current(self):
        return (self.sh << 8) | self.sl

    def __repr__(self):
        return "VCPValue(cur=0x%04x max=0x%04x type=%d)" % (self.current, self.maximum, self.vcp_type)


def check_frame(reply):
    """Return the payload of a DDC/CI reply, raise DDCError if it is damaged."""
    if len(reply) < 3 or reply[0] != REPLY_ADDR or not reply[1] & 0x80:
        raise DDCError("unexpected reply %s" % bytes(reply).hex())
    length = reply[1] & 0x7F
    if length + 3 > len(reply):
        raise DDCError("truncated reply %s" % bytes(reply).hex())
    if reply[length + 2] != ddc.Bus._checksum(REPLY_CHECKSUM_SEED, reply[:length + 2]):
        raise DDCError("bad checksum %s" % bytes(reply).hex())
    return bytes(reply[2:length + 2])


def parse_vcp_reply(payload, code):
    if not payload:
        raise DDCError("null message")
    if len(payload) != 8 or payload[0] != 0x02 or payload[2] != code:
        raise DDCError("reply to something else: %s" % payload.hex())
    if payload[1] == 1:
        raise UnsupportedVCP("VCP 0x%02x not supported" % code)
    if payload[1] != 0:
        raise DDCError("result code %d" % payload[1])
    return VCPValue(*payload[3:8])


def parse_caps_reply(payload, offset):
    if not payload:
        raise DDCError("null message")
    if len(payload) < 3 or payload[0] != 0xE3 or (payload[1] << 8 | payload[2]) != offset:
        raise DDCError("reply to something else: %s" % payload.hex())
    return payload[3:]


class MonitorBus(ddc.Bus):
    """An i2c bus with cross-process locking and strict reply checks."""

    @contextlib.contextmanager
    def exclusive(self):
        with self.lock:
            deadline = time.monotonic() + LOCK_TIMEOUT
            while True:
                if self.fd < 0:
                    raise DDCError("i2c-%d: the bus has been closed" % self.number)
                try:
                    fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() > deadline:
                        raise DDCError("i2c-%d is in use by another program" % self.number)
                    time.sleep(0.02)
            try:
                yield
            finally:
                fcntl.flock(self.fd, fcntl.LOCK_UN)

    def _transaction(self, request, reply_size, delay, parse, attempts=READ_ATTEMPTS):
        """Send a request until it is answered properly and return parse(payload)."""
        error = None
        for attempt in range(attempts):
            try:
                with self.exclusive():
                    self._write_ddc(request)
                    time.sleep(delay)
                    reply = os.read(self.fd, reply_size)
                    time.sleep(ddc.DELAY_AFTER_WRITE)
                return parse(check_frame(reply))
            except UnsupportedVCP:
                raise
            except (OSError, DDCError) as e:
                error = e
                log.debug("i2c-%d: attempt %d: %s", self.number, attempt + 1, e)
                # Growing, uneven pauses so two programs do not collide in lockstep
                time.sleep(ddc.DELAY_AFTER_WRITE * (1 + 0.37 * (attempt % READ_ATTEMPTS)))
        raise DDCError("i2c-%d: %s" % (self.number, error))

    def read_vcp(self, code):
        return self._transaction([0x01, code], 11, ddc.DELAY_BEFORE_READ,
                                 lambda payload: parse_vcp_reply(payload, code))

    def read_capabilities(self):
        """The raw capabilities string of the monitor."""
        data = b""
        while len(data) < CAPS_MAX_LENGTH:
            offset = len(data)
            part = self._transaction([0xF3, offset >> 8, offset & 0xFF], CAPS_REPLY_SIZE,
                                     DELAY_BEFORE_CAPS_READ,
                                     lambda payload: parse_caps_reply(payload, offset), CAPS_ATTEMPTS)
            if not part:
                break
            data += part
        return data.split(b"\x00")[0].decode("ascii", errors="replace")

    def write_vcp(self, code, value):
        if code in FORBIDDEN_WRITES or code >= FIRST_MANUFACTURER_CODE:
            raise DDCError("refusing to write VCP 0x%02x" % code)
        error = None
        for attempt in range(ddc.RETRIES):
            try:
                with self.exclusive():
                    self._write_ddc([0x03, code, (value >> 8) & 0xFF, value & 0xFF])
                    time.sleep(DELAY_AFTER_SET)
                return
            except OSError as e:
                error = e
                time.sleep(ddc.DELAY_AFTER_WRITE * (attempt + 1))
        raise DDCError("i2c-%d: %s" % (self.number, error))
