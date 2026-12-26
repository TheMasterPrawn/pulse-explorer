#!/usr/bin/env python3
"""Offline tests: no hardware needed, nothing is sent to any device."""
import contextlib
import importlib.machinery
import importlib.util
import io
import os
import random
import sys
import termios
import unittest
from unittest import mock

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))


def load(filename):
    loader = importlib.machinery.SourceFileLoader(filename.replace("-", "_"),
                                                  os.path.join(HERE, filename))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    loader.exec_module(module)
    return module


battery, adapter = load("pulse-battery"), load("adapter-test")
SERIAL = "00010203-0405-0607-0809-0a0b0c0d0e0f"   # made up


def report(model, levels, flags, linked=0):
    r = bytearray(64)
    r[0], r[29:31], r[39], r[55], r[56] = 0xB0, model, linked, levels, flags
    return bytes(r)


class BatteryTest(unittest.TestCase):
    def test_case(self):
        self.assertEqual(battery.describe(report(b"\x11\x01", 0xBF, 0x3F), battery.CASE),
                         (True, ["Left:  ~100% (full)", "Right: ~73% (charging)"]))

    def test_one_in_case(self):
        self.assertEqual(battery.describe(report(b"\x11\x01", 0x0F, 0x1F), battery.CASE),
                         (True, ["Left:  ~100% (full)", "Right: not in case"]))

    def test_adapter(self):
        self.assertEqual(battery.describe(report(b"\x11\x00", 0xDD, 0xFF, 1), battery.ADAPTER),
                         (True, ["Left:  ~87%", "Right: ~87%"]))

    def test_unknown_data_exits_1(self):
        for data in (bytes(64), report(b"\x12\x00", 0xFF, 0xFF), b"\xb0"):
            with mock.patch.object(battery, "find_devices", return_value=[("x", battery.CASE)]), \
                 mock.patch.object(battery, "read_report", return_value=data), \
                 mock.patch.object(sys, "argv", ["pulse-battery"]), \
                 contextlib.redirect_stdout(io.StringIO()), \
                 self.assertRaises(SystemExit) as stop:
                battery.main()
            self.assertEqual(stop.exception.code, 1)


class FakeSession(adapter.Session):
    def __init__(self):
        super().__init__(-1, adapter.Messages(SERIAL, b"\1\2\3\4"))
        self.sent = []

    def send(self, message):
        self.sent.append(message)

    def log(self, text):
        pass

    def queued(self):
        return [item[1] for item in self.queue]


LEFT, RIGHT = b"\xaa\xbb\xcc\xd1", b"\xaa\xbb\xcc\xd2"   # made up
RECORD = b"\x20\x20\x00\x23\x0a\xf0\x02\x03\x00\x0b\xf0\x25\x01" + bytes(4) + RIGHT[::-1] + bytes(28)


def offer(address, slot, side):
    return (b"\x18\x82\x03" + address + bytes((slot,)) + bytes(4) + bytes((side,)) + bytes(31)
            + adapter.AUDIO_OFFER)


class AdapterTest(unittest.TestCase):
    def test_cobs(self):
        rng = random.Random(1)
        for n in list(range(600)):
            for data in (bytes(rng.choice((0, 1, 255)) for _ in range(n)), b"\1" * n):
                frame = adapter.cobs_frame(data)
                self.assertEqual(frame.index(0), len(frame) - 1)
                self.assertEqual(adapter.cobs_decode(frame[:-1]), data)

    def test_disconnect_before_link_keeps_startup_and_waits(self):
        s = FakeSession()
        s.handle(RECORD)
        startup = s.messages.startup()
        s.schedule(startup, 0.06, per_link=False)
        s.handle(b"\x10\x01" + LEFT)
        self.assertEqual(len(s.queue), len(startup) + 2)
        s.handle(b"\x10\x06\x08\x10")
        self.assertIsNone(s.error)
        self.assertEqual(s.queued(), startup)
        self.assertEqual(s.sent, [adapter.ACK_PROPERTY, b"\x10\x01\0", b"\x10\x06\0"])
        s.handle(b"\x10\x01" + LEFT)
        self.assertEqual(len(s.queue), len(startup) + 2)

    def test_disconnect_after_link_stops(self):
        s = FakeSession()
        s.handle(b"\x10\x08\x10\x02")
        s.handle(b"\x10\x06\x08\x10")
        self.assertEqual(s.error, "an earbud disconnected")

    def test_no_link_record_stops(self):
        s = FakeSession()
        s.handle(b"\x10\x01" + LEFT)
        self.assertIn("link record", s.error)
        self.assertEqual(s.queue, [])

    def test_both_earbuds_accepted_one_at_a_time(self):
        s = FakeSession()
        s.handle(RECORD)
        s.handle(b"\x10\x01" + RIGHT)
        s.handle(b"\x10\x01" + LEFT)          # ignored: still accepting the other
        self.assertEqual(s.queued(), s.messages.accept(RIGHT, RIGHT[::-1]))
        s.queue.clear()
        s.handle(offer(RIGHT, 0x10, 2))
        s.handle(b"\x10\x01" + RIGHT)         # ignored: already connecting
        s.queue.clear()
        s.handle(b"\x10\x01" + LEFT)
        self.assertEqual(s.queued(), s.messages.accept(LEFT, RIGHT[::-1]))

    def test_audio_offer(self):
        s = FakeSession()
        s.handle(adapter.AUDIO_TAIL)
        self.assertIn("before any audio offer", s.error)
        s = FakeSession()
        for address, slot, side in ((LEFT, 0x10, 1), (RIGHT, 0x20, 2)):
            s.queue.clear()
            s.handle(offer(address, slot, side))
            s.handle(adapter.AUDIO_TAIL)
            self.assertIsNone(s.error)
            self.assertEqual(s.queued(), s.messages.connected(slot) + [adapter.AUDIO_CONFIG[slot]])
        good = offer(LEFT, 0x10, 1)
        for bad, tail in ((good[:50], adapter.AUDIO_TAIL), (good[:-1] + b"\0", adapter.AUDIO_TAIL),
                          (offer(LEFT, 0x30, 1), adapter.AUDIO_TAIL), (good, b"\x18\x01\1\2\3\4")):
            s = FakeSession()
            s.handle(bad)
            s.handle(tail)
            self.assertIn("unfamiliar", s.error)
            self.assertFalse([m for m in s.queued() if m[:2] == b"\0\x10"])

    def test_battery_side_follows_offer_not_order(self):
        for first, second in ((1, 2), (2, 1)):
            s = FakeSession()
            s.handle(offer(LEFT, 0x10, first))
            s.handle(offer(RIGHT, 0x20, second))
            s.handle(b"\x20\x20\x88\x23\x10\xfe\x03\x48\x55\x00")
            s.handle(b"\x20\x20\x90\x23\x10\xfe\x03\x32\x55\x00")
            self.assertEqual(s.battery, {adapter.SIDES[first]: (72, 85),
                                         adapter.SIDES[second]: (50, 85)})
            self.assertEqual(s.sent, [adapter.ACK_PROPERTY] * 2)

    def test_property_values_hidden_when_long(self):
        s, lines = FakeSession(), []
        s.log = lines.append
        s.handle(b"\x20\x20\x88\x23\x1a\xfe\x01\x64")
        s.handle(b"\x20\x20\x88\x23\x01\xfe\x04\xaa\xbb\xcc\xdd")
        s.handle(RECORD)
        self.assertEqual(lines, ["property 1a/fe, 1 bytes: 64", "property 01/fe, 4 bytes",
                                 "property 0a/f0, 2 bytes: 03 00", "property 0b/f0, 37 bytes"])

    def test_link_only_sends_reads(self):
        s = FakeSession()
        s.handle(b"\x10\x08\x10\x02")
        s.handle(b"\x10\x08\x10\x02")
        self.assertEqual({m[8] for m in s.queued()}, {adapter.NAME, adapter.BATTERY})
        for m in s.queued():
            self.assertEqual(m, adapter.read_property(m[8]))

    def test_termios_error_is_reported(self):
        out = io.StringIO()
        with mock.patch.object(adapter, "find_adapter", return_value=("/dev/null", SERIAL)), \
             mock.patch.object(adapter, "open_port", side_effect=termios.error(5, "I/O error")), \
             mock.patch("builtins.input", return_value="yes"), \
             mock.patch.object(sys, "argv", ["adapter-test"]), \
             contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as stop:
            adapter.main()
        self.assertEqual(stop.exception.code, 1)
        self.assertIn("plug it back in", out.getvalue())


if __name__ == "__main__":
    unittest.main()
