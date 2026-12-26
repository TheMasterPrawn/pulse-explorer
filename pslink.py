"""Talk to a firmware 2.06 PS Link adapter over its serial channel.

NOT read-only: it takes the role of Sony's Windows driver, which interrupts sound briefly.
It sends only connection setup (which writes adapter connection state), acknowledgements
and property reads; never firmware, volume, EQ or other setting commands.
The messages follow USB recordings of Sony's driver with a PULSE Explore, whose two
earbuds connect separately.

Messages ported from Earshot (https://github.com/farazfarid/Earshot),
MIT License, Copyright (c) 2026 Fabian Faraz Farid. See THIRD_PARTY_NOTICES.md.
"""
import fcntl
import glob
import hashlib
import os
import re
import select
import termios
import time
import tty

ACCEPT_TIMEOUT = 2.1 # seconds before another announcement may be accepted
NAME, BATTERY = 0x03, 0x10
SIDES = {1: "Left", 2: "Right"}
# Audio setup as recorded. Only sent if the earbud's offer is exactly the recorded one.
AUDIO_OFFER = bytes.fromhex("f200442802010a0004508202040800804382")
AUDIO_TAIL = bytes.fromhex("180111340800")
AUDIO_ALONE = {    # no other earbud linked: by connection slot
    0x10: bytes.fromhex("0010e204042802010a004050820204080080438211340800"),
    0x20: bytes.fromhex("0010e204042804010a004050820204080100438211340800"),
    0x30: bytes.fromhex("0010e204042806010a004050820204080180438211340800"),
}
# The other earbud is linked: the same for either order, but only recorded for slots 10 and 20.
AUDIO_BOTH = bytes.fromhex("0010e304042802010a0040508202040800804382113408010042804010e0844d0200")
AUDIO_NONE = bytes.fromhex("0010f000")   # both earbuds left at once
AUDIO_DELAY = 0.05
ACK_PROPERTY = b"\x30\x01"


class LinkError(Exception):
    """The adapter cannot be used; nothing was sent."""


def cobs_frame(data):
    """COBS-encode a message and add the 00 terminator."""
    out, block = bytearray(), bytearray()
    for byte in data:
        if byte:
            block.append(byte)
        if not byte or len(block) == 254:
            out += bytes((len(block) + 1,)) + block
            block.clear()
    return bytes(out + bytes((len(block) + 1,)) + block + b"\0")


def cobs_decode(frame):
    """Decode one frame without its terminator; None if malformed."""
    out, i = bytearray(), 0
    while i < len(frame):
        code = frame[i]
        if code == 0 or i + code > len(frame):
            return None
        out += frame[i + 1:i + code]
        i += code
        if code < 255 and i < len(frame):
            out.append(0)
    return bytes(out)


class Messages:
    def __init__(self, serial, host):
        self.serial = bytes.fromhex(serial.replace("-", ""))
        self.host = host

    def record(self, state):
        return (self.serial[::-1] + self.host + bytes.fromhex("00004c05000000000002")
                + bytes((state,)))

    def startup(self):
        h = bytes.fromhex
        return [h("0001"), h("001810101010"), h("20000000520cf003001703"),
                h("20000000520af003020000"),
                h("001a") + self.serial[8:12],
                h("0002001f") + self.record(0),
                h("0005002300000000") + self.record(0),
                h("00030100"), h("0020")]

    def accept(self, address, stored):
        """stored: the address in the adapter's link record, sent for either earbud."""
        h = bytes.fromhex
        return [h("00050023") + stored + self.record(0), h("0006") + address + b"\0"]

    def connected(self, alone):
        """alone: no other earbud is linked."""
        return [bytes.fromhex("100300")] + ([bytes.fromhex("20000000520cf003001701")] if alone else [])

    def all_gone(self):
        return [bytes.fromhex("20000000520cf003001703")]


def audio_config(offer, tail, linked):
    """Recorded answer to an earbud's audio offer; None if there is no recording of it.

    linked: connection slots of the earbuds already linked, or None if not known."""
    if len(offer) != 62 or offer[44:] != AUDIO_OFFER or tail != AUDIO_TAIL or linked is None:
        return None
    if not linked:
        return AUDIO_ALONE.get(offer[7])
    return AUDIO_BOTH if sorted([*linked, offer[7]]) == [0x10, 0x20] else None


def dropped_slot(status):
    """Connection slot in a disconnect message's first byte: 09 is slot 10, 11 is 20, 19 is 30."""
    return (status & 0x7E) << 1


def properties(message):
    """Yield (property, group, data) for each entry in a property message."""
    i = 4
    while i + 3 <= len(message):
        prop, group, size = message[i:i + 3]
        yield prop, group, message[i + 3:i + 3 + size]
        i += 3 + size


def read_property(prop):
    return bytes((0x20, 0x70, 0, 0, 0x52, 0, 0xFE, 3, prop, 0xFE, 0))


def find_adapter():
    """Return (tty path, USB serial). Only ever matches the adapter, not the case."""
    found = []
    for path in glob.glob("/sys/class/tty/ttyACM*"):
        usb = os.path.dirname(os.path.realpath(f"{path}/device"))

        def attr(name):
            with open(f"{usb}/{name}", encoding="ascii") as f:
                return f.read().strip()
        if (attr("idVendor"), attr("idProduct")) == ("054c", "0ecc"):
            if attr("bcdDevice") != "0206":
                raise LinkError(f"Adapter firmware is {attr('bcdDevice')}, not 0206; not running.")
            found.append(("/dev/" + os.path.basename(path), attr("serial")))
    if len(found) != 1:
        raise LinkError(f"Expected one PS Link adapter serial port, found {len(found)}.")
    if not re.fullmatch(r"[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}", found[0][1]):
        raise LinkError("Unexpected adapter serial number format; not running.")
    return found[0]


def open_port(path):
    fd = os.open(path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    try:
        fcntl.ioctl(fd, termios.TIOCEXCL)
        tty.setraw(fd, termios.TCSANOW)
        attrs = termios.tcgetattr(fd)
        attrs[2] |= termios.CLOCAL | termios.CREAD
        termios.tcsetattr(fd, termios.TCSANOW, attrs)
        termios.tcflush(fd, termios.TCIOFLUSH)
    except termios.error as e:   # not an OSError
        os.close(fd)
        raise OSError(*e.args) from e
    except OSError:
        os.close(fd)
        raise
    return fd


class Session:
    def __init__(self, fd, messages, stay=False):
        """stay: keep going when earbuds disconnect, and accept them when they return."""
        self.stay = stay
        self.fd, self.messages = fd, messages
        self.start = time.monotonic()
        self.queue = []          # (due time, message, tied to the current earbud connection)
        self.rx = bytearray()
        self.stored = None       # address in the adapter's link record
        self.accepting_until = 0.0
        self.offer = None
        self.sides = {}          # connection slot -> side number
        self.offered = {}        # address -> connection slot, once it made an audio offer
        self.links = 0
        self.slots = set()       # connection slots of the linked earbuds
        self.unpaired_at = None  # when one of two linked earbuds left
        self.linked_at = None
        self.battery = {}        # side name -> (own level, case level)
        self.case = None         # latest case level from either earbud
        self.answered = set()    # side names heard from since the last disconnect
        self.replies = 0         # battery messages so far
        self.error = None

    def log(self, text):
        print(f"  {time.monotonic() - self.start:5.1f}s  {text}", flush=True)

    def schedule(self, messages, gap, delay=0.0, per_link=True):
        now = time.monotonic()
        self.queue += [(now + delay + gap * i, m, per_link) for i, m in enumerate(messages)]
        self.queue.sort(key=lambda item: item[0])

    def send(self, message):
        data = cobs_frame(message)
        while data:
            if not select.select([], [self.fd], [], 2)[1]:
                raise OSError("adapter stopped accepting data")
            data = data[os.write(self.fd, data):]

    def handle(self, m):
        """React to one decoded message. Identifying bytes are never logged."""
        if m == b"\x00\x01\x00":
            self.log("adapter answered")
        elif m[:1] == b"\x10" and len(m) >= 2:
            self.handle_status(m[1], m[2:])
        elif m[:3] == b"\x18\x82\x03":
            self.log(f"audio offer, {len(m)} bytes")
            self.offer = m
            self.accepting_until = 0.0
            if len(m) != 62:
                self.error = "unfamiliar audio offer"
                return
            self.offered[m[3:7]] = m[7]
            self.sides[m[7]] = m[12]
            self.schedule(self.messages.connected(not self.links), 0)
        elif m[:2] == b"\x18\x01":
            linked = self.slots if len(self.slots) == self.links else None
            config = audio_config(self.offer or b"", m, linked)
            if self.offer is None:
                self.error = "audio configuration arrived before any audio offer"
            elif config is None:
                self.error = "unfamiliar audio offer"
                self.log(f"offer: slot {self.offer[7]:02x}, linked "        # no identifiers here
                         f"{bytes(sorted(self.slots)).hex(' ') or 'none'}, audio part "
                         f"{self.offer[44:].hex()}, then {m.hex()}")
            else:
                self.schedule([config], 0, delay=AUDIO_DELAY)
        elif len(m) >= 7 and m[:2] == b"\x20\x20" and m[3] == 0x23:
            self.send(ACK_PROPERTY)
            for prop, group, data in properties(m):
                self.handle_property(m[2], prop, group, data)
        elif m[:2] != b"\x30\x01":
            self.log(f"other message, starts {m[:2].hex(' ')}, {len(m)} bytes")

    def handle_status(self, kind, payload):
        if kind in (0x00, 0x01, 0x04, 0x06, 0x08):
            self.send(bytes((0x10, kind, 0)))
        if kind == 0x00:
            self.log("no earbuds linked yet")
        elif kind == 0x01 and len(payload) >= 4:
            self.announced(payload[:4])
        elif kind == 0x04:
            self.log("an earbud was not ready, waiting for it to try again")
        elif kind == 0x06 and self.links and self.stay:
            self.dropped(payload)
        elif kind == 0x06 and self.links:
            self.error = "an earbud disconnected"
        elif kind == 0x06:
            # Normal while the adapter changes hosts: wait for a new announcement.
            self.log("earbuds disconnected before linking, still waiting")
            self.accepting_until, self.offer = 0.0, None
            self.offered.clear()
            self.sides.clear()
            self.queue = [item for item in self.queue if not item[2]]
        elif kind == 0x08:
            self.links += 1
            if self.offer:
                self.slots.add(self.offer[7])
            self.linked_at = time.monotonic()
            self.log(f"earbud {self.links} of 2 linked, status {payload[:2].hex(' ')}")
            self.schedule([read_property(NAME)] if self.links == 1 else [], 0)
            self.schedule([read_property(BATTERY)], 0, delay=0.1)
        elif kind != 0x01:
            self.log(f"unknown status {kind:02x}, not answered")

    def dropped(self, payload):
        """One linked earbud went away; be ready to accept it again."""
        now = time.monotonic()
        self.links -= 1
        self.log(f"earbud disconnected, {self.links} left, status {payload[:2].hex(' ')}")
        gone_slot = dropped_slot(payload[0]) if payload else None
        self.slots.discard(gone_slot)
        self.sides.pop(gone_slot, None)     # the slot may go to the other earbud next
        # If the slot is not known, forget both: an earbud that is still linked does not
        # announce itself, so that does no harm.
        gone = [a for a, slot in self.offered.items() if slot == gone_slot]
        for address in gone or list(self.offered):
            del self.offered[address]
        self.answered.clear()    # whoever is left answers the next read
        if self.links:
            self.unpaired_at = now
            self.schedule([read_property(BATTERY)], 0, delay=0.5)
            return
        # As Sony's driver does. What it sends when one earbud stays linked is not recorded.
        self.slots.clear()
        self.schedule(self.messages.all_gone(), 0)
        if self.unpaired_at is not None and now - self.unpaired_at < AUDIO_DELAY:
            self.schedule([AUDIO_NONE], 0, delay=self.unpaired_at + AUDIO_DELAY - now)
        self.unpaired_at = None

    def announced(self, address):
        """Accept each earbud, one at a time. They repeat this until connected."""
        now = time.monotonic()
        if address in self.offered or now < self.accepting_until:
            return
        if self.stored is None:
            self.error = "the adapter did not report its link record"
            return
        self.log("earbud announced, accepting")
        self.accepting_until = now + ACCEPT_TIMEOUT
        self.schedule(self.messages.accept(address, self.stored), 0.06, delay=0.06)

    def handle_property(self, source, prop, group, data):
        if (prop, group) == (BATTERY, 0xFE) and len(data) == 3:
            # Source 88 is connection slot 10, 90 is slot 20, 98 is slot 30.
            side = SIDES.get(self.sides.get((source & 0x7F) << 1))
            if side is None:     # sent before its offer; it is asked again once linked
                self.log(f"battery from {source:02x} ignored, side not known yet")
                return
            self.battery[side] = (data[0], data[1])
            self.case = data[1]
            self.answered.add(side)
            self.replies += 1
            self.log(f"BATTERY reply: {side} {data[0]}%, case {data[1]}%, last byte {data[2]}")
        elif (prop, group) == (NAME, 0xFE):
            self.log("name: " + data[1:].split(b"\0")[0].decode("utf-8", "replace"))
        else:
            if (prop, group) == (0x0B, 0xF0) and len(data) == 0x25 and any(data[5:9]):
                self.stored = data[5:9]
            # Longer values can hold device addresses (4 bytes) or serials: length only.
            shown = f": {data.hex(' ')}" if 0 < len(data) <= 3 else ""
            self.log(f"property {prop:02x}/{group:02x}, {len(data)} bytes{shown}")

    def run(self, finished):
        """Connect and handle messages until finished(session, now) is true or an error."""
        self.schedule(self.messages.startup(), 0.06, per_link=False)
        while not self.error:
            now = time.monotonic()
            if finished(self, now):
                break
            while self.queue and self.queue[0][0] <= now:
                self.send(self.queue.pop(0)[1])
            wait = min(0.2, max(0, self.queue[0][0] - now)) if self.queue else 0.2
            if not select.select([self.fd], [], [], wait)[0]:
                continue
            chunk = os.read(self.fd, 4096)
            if not chunk:
                raise OSError("adapter disconnected")
            self.rx += chunk
            while b"\0" in self.rx:
                frame, _, rest = self.rx.partition(b"\0")
                self.rx = bytearray(rest)
                message = cobs_decode(frame) if frame else None
                if message:
                    self.handle(message)


def host_id(serial):
    """Four non-zero bytes naming this PC to the adapter: the same on every run."""
    try:
        with open("/etc/machine-id", "rb") as f:
            machine = f.read().strip()
    except OSError:
        machine = b""
    digest = hashlib.sha256(b"pulse-explorer" + machine + serial.encode()).digest()
    return bytes(b % 255 + 1 for b in digest[:4])
