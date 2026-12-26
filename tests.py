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
        startup = s.messages.startup()
        s.schedule(startup, 0.06, per_link=False)
        s.handle(b"\x10\x01\xaa\xbb\xcc\xdd")
        self.assertEqual(len(s.queue), len(startup) + 4)
        s.handle(b"\x10\x06\x08\x10")
        self.assertIsNone(s.error)
        self.assertEqual(s.queued(), startup)
        self.assertEqual(s.sent, [b"\x10\x01\0", b"\x10\x06\0"])
        s.handle(b"\x10\x01\xaa\xbb\xcc\xdd")
        self.assertEqual(len(s.queue), len(startup) + 4)

    def test_disconnect_after_link_stops(self):
        s = FakeSession()
        s.handle(b"\x10\x08\x10\x02")
        s.handle(b"\x10\x06\x08\x10")
        self.assertEqual(s.error, "earbuds disconnected")

    def test_audio_offer(self):
        tail = b"\x18\x01\1\2\3\4"
        s = FakeSession()
        s.handle(tail)
        self.assertIn("before any audio offer", s.error)
        offer = bytearray(range(62))
        offer[:3], offer[44] = b"\x18\x82\x03", 0xF1
        s = FakeSession()
        s.handle(bytes(offer))
        s.handle(tail)
        self.assertIsNone(s.error)
        self.assertEqual(s.queued()[-1], b"\0\x10\xe1" + bytes(range(45, 62)) + b"\1\2\3\4")
        s = FakeSession()
        s.handle(bytes(offer[:50]))
        s.handle(tail)
        self.assertIn("unfamiliar", s.error)

    def test_battery_reply(self):
        s = FakeSession()
        s.handle(b"\x20\x20\x88\x23\x10\xfe\x03\x48\x00\x00")
        self.assertEqual((s.battery, s.sent), ([b"\x48\0\0"], [adapter.ACK_PROPERTY]))

    def test_property_values_hidden_when_long(self):
        s, lines = FakeSession(), []
        s.log = lines.append
        s.handle(b"\x20\x20\x88\x23\x1a\xfe\x01\x64")
        s.handle(b"\x20\x20\x88\x23\x01\xfe\x04\xaa\xbb\xcc\xdd")
        self.assertEqual(lines, ["property 1a/fe, 1 bytes: 64", "property 01/fe, 4 bytes"])

    def test_supported_properties(self):
        props = [0x03, 0x10, 0x11, 0x14, 0x16, 0x1A, 0x21]
        for flip in (0, 7):
            data = bytearray(32)
            for p in props:
                data[p // 8] |= 1 << (p % 8 ^ flip)
            self.assertEqual(adapter.supported_properties(bytes(data)), props)
        for data in (bytes(32), b"\xff" * 32, bytes(31)):
            self.assertIsNone(adapter.supported_properties(data))

    def test_link_only_sends_reads(self):
        s = FakeSession()
        s.handle(b"\x10\x08\x10\x02")
        self.assertEqual({m[8] for m in s.queued()}, {0x00, 0x03, 0x10, 0x16, 0x1A})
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
