#!/usr/bin/env python3
"""Offline tests: no hardware needed, nothing is sent to any device."""
import contextlib
import errno
import importlib.machinery
import importlib.util
import io
import json
import os
import pty
import random
import sys
import termios
import threading
import time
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


sys.path.insert(0, HERE)
import pslink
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


class FakeSession(pslink.Session):
    def __init__(self):
        super().__init__(-1, pslink.Messages(SERIAL, b"\1\2\3\4"))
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
            + pslink.AUDIO_OFFER)


class AdapterTest(unittest.TestCase):
    def test_cobs(self):
        rng = random.Random(1)
        for n in list(range(600)):
            for data in (bytes(rng.choice((0, 1, 255)) for _ in range(n)), b"\1" * n):
                frame = pslink.cobs_frame(data)
                self.assertEqual(frame.index(0), len(frame) - 1)
                self.assertEqual(pslink.cobs_decode(frame[:-1]), data)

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
        self.assertEqual(s.sent, [pslink.ACK_PROPERTY, b"\x10\x01\0", b"\x10\x06\0"])
        s.handle(b"\x10\x01" + LEFT)
        self.assertEqual(len(s.queue), len(startup) + 2)

    def test_disconnect_after_link_stops(self):
        s = FakeSession()
        s.handle(b"\x10\x08\x10\x02")
        s.handle(b"\x10\x06\x08\x10")
        self.assertEqual(s.error, "an earbud disconnected")

    def test_staying_connected_accepts_returning_earbud(self):
        for status, slots in ((b"\x10\x06\x09\0", {0x20}), (b"\x10\x06\x79\0", {0x10, 0x20})):
            s = FakeSession()
            s.stay = True
            s.handle(RECORD)
            for address, slot, side in ((LEFT, 0x10, 1), (RIGHT, 0x20, 2)):
                s.handle(offer(address, slot, side))
                s.handle(pslink.AUDIO_TAIL)
                s.handle(b"\x10\x08\x10\x02")
            s.handle(b"\x20\x20\x88\x23\x10\xfe\x03\x48\x55\x00")
            self.assertEqual(s.answered, {"Left"})
            s.queue.clear()
            s.handle(status)
            self.assertIsNone(s.error)
            self.assertEqual((s.links, s.answered, s.slots), (1, set(), slots))
            self.assertEqual(s.queued(), [pslink.read_property(pslink.BATTERY)])
            s.queue.clear()
            s.handle(b"\x10\x01" + LEFT)
            self.assertEqual(s.queued(), s.messages.accept(LEFT, RIGHT[::-1]))
            s.queue.clear()
            s.handle(offer(LEFT, 0x10, 1))
            s.handle(pslink.AUDIO_TAIL)
            if len(slots) == 1:
                self.assertEqual(s.queued(), s.messages.connected(False) + [pslink.AUDIO_BOTH])
            else:                         # unclear who is still linked: never guess
                self.assertIn("unfamiliar", s.error)

    def link(self, s, address, slot, side):
        """Offer and link one earbud; return what the session sends for the offer."""
        s.queue.clear()
        s.handle(offer(address, slot, side))
        s.handle(pslink.AUDIO_TAIL)
        answer = s.queued()
        if not s.error:
            s.handle(b"\x10\x08\x10\x02")
        return answer

    def test_returns_as_recorded(self):
        """The order of events in the docking capture of 2026-12-26."""
        s = FakeSession()
        s.stay = True
        alone, both = s.messages.connected(True), s.messages.connected(False)
        config = pslink.AUDIO_ALONE
        self.assertEqual(self.link(s, LEFT, 0x10, 1), alone + [config[0x10]])
        s.queue.clear()
        s.handle(b"\x10\x06\x09\0")
        self.assertEqual(s.queued(), s.messages.all_gone())
        self.assertEqual(self.link(s, LEFT, 0x20, 1), alone + [config[0x20]])
        self.assertEqual(self.link(s, RIGHT, 0x10, 2), both + [pslink.AUDIO_BOTH])
        s.queue.clear()
        s.handle(b"\x10\x06\x09\0")
        s.queue.clear()
        s.handle(b"\x10\x06\x11\0")
        self.assertEqual(s.queued(), s.messages.all_gone() + [pslink.AUDIO_NONE])
        self.assertEqual(self.link(s, LEFT, 0x30, 1), alone + [config[0x30]])
        s.handle(b"\x20\x20\x98\x23\x10\xfe\x03\x31\x51\x00")
        self.assertEqual(s.battery["Left"], (49, 81))
        s.queue.clear()
        s.handle(b"\x10\x06\x19\0")
        self.assertEqual((s.links, s.slots, s.queued()), (0, set(), s.messages.all_gone()))
        self.assertIsNone(s.error)

    def test_level_before_the_side_is_known_is_ignored(self):
        s = FakeSession()
        s.stay = True
        early = b"\x20\x20\x88\x23\x10\xfe\x03\x4f\x59\x00"
        s.handle(early)
        self.assertEqual((s.battery, s.answered, s.sent), ({}, set(), [pslink.ACK_PROPERTY]))
        self.link(s, LEFT, 0x10, 1)
        s.handle(early)
        self.assertEqual(s.battery, {"Left": (79, 89)})
        s.handle(b"\x10\x06\x09\0")            # left leaves; slot 10 may be right's next
        s.handle(b"\x20\x20\x88\x23\x10\xfe\x03\x0f\x59\x00")
        self.assertEqual(s.battery, {"Left": (79, 89)})

    def test_pair_with_slot_30_is_not_guessed(self):
        s = FakeSession()
        self.link(s, LEFT, 0x30, 1)
        self.assertFalse([m for m in self.link(s, RIGHT, 0x10, 2) if m[:2] == b"\0\x10"])
        self.assertIn("unfamiliar", s.error)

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
        s.handle(pslink.AUDIO_TAIL)
        self.assertIn("before any audio offer", s.error)
        s = FakeSession()
        self.assertEqual(self.link(s, LEFT, 0x10, 1),
                         s.messages.connected(True) + [pslink.AUDIO_ALONE[0x10]])
        self.assertEqual(self.link(s, RIGHT, 0x20, 2),
                         s.messages.connected(False) + [pslink.AUDIO_BOTH])
        self.assertIsNone(s.error)
        good = offer(LEFT, 0x10, 1)
        for bad, tail in ((good[:50], pslink.AUDIO_TAIL), (good[:-1] + b"\0", pslink.AUDIO_TAIL),
                          (offer(LEFT, 0x40, 1), pslink.AUDIO_TAIL), (good, b"\x18\x01\1\2\3\4")):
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
            self.assertEqual(s.battery, {pslink.SIDES[first]: (72, 85),
                                         pslink.SIDES[second]: (50, 85)})
            self.assertEqual(s.sent, [pslink.ACK_PROPERTY] * 2)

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
        self.assertEqual({m[8] for m in s.queued()}, {pslink.NAME, pslink.BATTERY})
        for m in s.queued():
            self.assertEqual(m, pslink.read_property(m[8]))

    def test_termios_error_becomes_oserror(self):
        with mock.patch.object(pslink.os, "open", return_value=99), \
             mock.patch.object(pslink.os, "close") as close, \
             mock.patch.object(pslink.fcntl, "ioctl"), \
             mock.patch.object(pslink.tty, "setraw", side_effect=termios.error(5, "I/O error")), \
             self.assertRaises(OSError):
            pslink.open_port("x")
        close.assert_called_once_with(99)

    def test_host_id_is_stable_and_nonzero(self):
        self.assertEqual(pslink.host_id(SERIAL), pslink.host_id(SERIAL))
        self.assertEqual(len(pslink.host_id(SERIAL)), 4)
        self.assertNotIn(0, pslink.host_id(SERIAL))


class FakeAdapter(threading.Thread):
    """Plays the adapter on a pseudo-terminal: announces the given earbuds, answers reads."""

    def __init__(self, earbuds):
        super().__init__(daemon=True)
        self.fd, self.slave = pty.openpty()
        self.path, self.earbuds = os.ttyname(self.slave), earbuds
        self.got, self.linked = [], 0

    def tell(self, message):
        os.write(self.fd, pslink.cobs_frame(message))

    def announce(self):
        if self.linked < len(self.earbuds):
            self.tell(b"\x10\x01" + self.earbuds[self.linked][0])

    def run(self):
        rx = b""
        while True:
            try:
                rx += os.read(self.fd, 4096)
            except OSError:
                return
            while b"\0" in rx:
                frame, _, rx = rx.partition(b"\0")
                self.answer(pslink.cobs_decode(frame))

    def answer(self, m):
        self.got.append(m)
        if m == b"\0\1":
            self.tell(b"\0\1\0")
        elif m[4:7] == b"\x52\x0a\xf0":
            self.tell(RECORD)
        elif m == b"\0\x20":
            self.announce()
        elif m[:2] == b"\0\6":
            address, side, _ = self.earbuds[self.linked]
            self.tell(offer(address, 0x10 << self.linked, side))
            self.tell(pslink.AUDIO_TAIL)
        elif m[:2] == b"\0\x10" and m != pslink.AUDIO_NONE:
            self.linked += 1
            self.tell(b"\x10\x08\x10\x02")
            self.announce()
        elif m[:2] == b"\x20\x70" and m[8] == pslink.BATTERY:
            for source, (_, _, level) in zip((0x88, 0x90), self.earbuds[:self.linked]):
                self.tell(bytes((0x20, 0x20, source, 0x23, 0x10, 0xFE, 3, level, 96, 0)))


class LinkBatteryTest(unittest.TestCase):
    def run_main(self, case_report=None, options=(), **patches):
        devices = [("hid", battery.ADAPTER)] + ([("case", battery.CASE)] if case_report else [])

        def read(dev):
            if dev == "case":
                return case_report
            raise OSError(errno.EPIPE, "Broken pipe")
        out = io.StringIO()
        with contextlib.ExitStack() as stack:
            for target, name, value in (
                    (battery, "find_devices", lambda: devices), (battery, "read_report", read),
                    (battery, "declares_report", lambda dev: False),
                    (sys, "argv", ["pulse-battery", *options]),
                    *((battery.pslink, name, value) for name, value in patches.items())):
                stack.enter_context(mock.patch.object(target, name, value))
            stack.enter_context(contextlib.redirect_stdout(out))
            with self.assertRaises(SystemExit) as stop:
                battery.main()
        return stop.exception.code, out.getvalue()

    def with_adapter(self, earbuds):
        fake = FakeAdapter(earbuds)
        fake.start()
        code, out = self.run_main(find_adapter=lambda: (fake.path, SERIAL))
        return code, out, fake

    def test_both_earbuds(self):
        code, out, fake = self.with_adapter([(RIGHT, 2, 76), (LEFT, 1, 61)])
        self.assertEqual(code, 0)
        self.assertIn("Left:  61%\n  Right: 76%\n  Case:  ~96%", out)
        self.assertNotIn("stopped early", out)
        self.assertEqual([m for m in fake.got if m[:2] == b"\0\x10"],
                         [pslink.AUDIO_ALONE[0x10], pslink.AUDIO_BOTH])

    def test_one_earbud(self):
        code, out, _ = self.with_adapter([(LEFT, 1, 61)])
        self.assertEqual(code, 0)
        self.assertIn("Left:  61%\n  Right: not connected\n", out)

    def test_no_earbuds(self):
        code, out, _ = self.with_adapter([])
        self.assertEqual(code, 1)
        self.assertIn("no earbuds connected", out)

    def test_not_opened_when_both_are_docked(self):
        code, out = self.run_main(report(b"\x11\x01", 0xFF, 0x3F),
                                  find_adapter=mock.Mock(side_effect=AssertionError))
        self.assertEqual(code, 0)
        self.assertIn("both earbuds are in the case", out)

    def watch(self, step, find=None, **constants):
        """Run watch(); step(states) runs after each state and returns True to stop."""
        states, stop = [], []

        def emit(state):
            states.append(state)
            if step(states):
                stop.append(True)
        deadline = time.monotonic() + 15
        with mock.patch.multiple(battery, RETRY=0.05, **constants), \
             mock.patch.object(battery.pslink, "find_adapter", find):
            result = battery.watch(emit, lambda: bool(stop) or time.monotonic() > deadline,
                                   lambda text: None)
        self.assertLess(time.monotonic(), deadline, states)
        return result, states

    def test_watch_survives_docking(self):
        fake = FakeAdapter([(RIGHT, 2, 76), (LEFT, 1, 61)])
        fake.start()
        docked = []

        def step(states):
            both = states[-1]["connected"] == ["Left", "Right"]
            if both and not docked:
                docked.append(len(states))
                fake.linked = 0
                fake.tell(b"\x10\x06\x09\0")
                fake.tell(b"\x10\x06\x11\0")
                fake.announce()
                return False
            return both and any(not s["connected"] for s in states[docked[0]:])
        result, states = self.watch(step, lambda: (fake.path, SERIAL))
        self.assertTrue(result)
        self.assertEqual((states[-1]["levels"], states[-1]["case"], states[-1]["status"]),
                         ({"Left": 61, "Right": 76}, 96, "live"))
        self.assertEqual(fake.got.count(b"\0\1"), 1)     # connected once only

    def test_watch_polls(self):
        fake = FakeAdapter([(RIGHT, 2, 76), (LEFT, 1, 61)])
        fake.start()

        def step(states):
            fake.earbuds[0] = (RIGHT, 2, 75)
            return states[-1]["levels"].get("Right") == 75
        self.watch(step, lambda: (fake.path, SERIAL), POLL=2)

    def test_watch_gives_up_on_repeated_failures(self):
        opened = []

        class Broken(FakeAdapter):
            def answer(self, m):
                self.tell(b"\x18\x82\x03\0")            # unfamiliar offer

        def find():
            opened.append(Broken([]))
            opened[-1].start()
            return opened[-1].path, SERIAL
        result, states = self.watch(lambda states: False, find)
        self.assertFalse(result)
        self.assertEqual((len(opened), states[-1]["status"]), (battery.MAX_FAILURES, "failed"))

    def test_watch_gives_up_when_good_connections_keep_dropping(self):
        opened = []

        class Flaky(FakeAdapter):
            def answer(self, m):
                super().answer(m)
                if self.linked == 2:
                    self.tell(b"\x18\x82\x03\0")        # breaks the working connection

        def find():
            opened.append(Flaky([(RIGHT, 2, 76), (LEFT, 1, 61)]))
            opened[-1].start()
            return opened[-1].path, SERIAL
        result, states = self.watch(lambda states: False, find, MAX_DROPS=2)
        self.assertEqual((result, len(opened), states[-1]["status"]), (False, 2, "failed"))

    def test_watch_keeps_going_when_steady_connections_end(self):
        opened = []

        class Rejoin(FakeAdapter):
            def answer(self, m):
                super().answer(m)
                if self.linked == 2:
                    self.tell(b"\x18\x82\x03\0")

        def find():
            opened.append(Rejoin([(RIGHT, 2, 76), (LEFT, 1, 61)]))
            opened[-1].start()
            return opened[-1].path, SERIAL
        result, _ = self.watch(lambda states: len(opened) > 3, find, MAX_DROPS=2, STEADY=0)
        self.assertTrue(result)

    def test_watch_forgets_levels_of_another_adapter(self):
        first = FakeAdapter([(RIGHT, 2, 76), (LEFT, 1, 61)])
        second = FakeAdapter([(LEFT, 1, 89)])
        first.start()
        second.start()
        other = SERIAL[:-1] + "e"
        swapped = []

        def step(states):
            if len(states[-1]["levels"]) == 2 and not swapped:
                swapped.append(len(states))
                first.tell(b"\x18\x82\x03\0")          # ends the first connection
            return states[-1]["levels"].get("Left") == 89
        _, states = self.watch(step, lambda: (second.path, other) if swapped else (first.path, SERIAL))
        self.assertEqual(states[-1]["levels"], {"Left": 89})

    def test_watch_waits_for_adapter(self):
        find = mock.Mock(side_effect=pslink.LinkError("none"))
        result, states = self.watch(lambda states: find.call_count >= 1, find)
        self.assertEqual((result, states[0]["status"]), (True, "waiting"))

    def test_case_only_never_touches_adapter(self):
        never = mock.Mock(side_effect=AssertionError)
        code, out = self.run_main(report(b"\x11\x01", 0x5F, 0x1F), ["--case-only", "--json"],
                                  find_adapter=never)
        self.assertEqual((code, json.loads(out)), (0, [
            {"device": "case", "ok": True, "levels": {"Left": 100}, "case": None,
             "message": ["Left:  ~100% (full)", "Right: not in case"]}]))
        code, out = self.run_main(None, ["--case-only", "--json"], find_adapter=never)
        self.assertEqual((code, json.loads(out)), (1, []))

    def test_json_from_adapter(self):
        fake = FakeAdapter([(RIGHT, 2, 76), (LEFT, 1, 61)])
        fake.start()
        code, out = self.run_main(None, ["--json"], find_adapter=lambda: (fake.path, SERIAL))
        result, = json.loads(out)
        self.assertEqual((code, result["levels"], result["case"]),
                         (0, {"Left": 61, "Right": 76}, 96))

    def test_open_failures(self):
        for error, text in ((PermissionError(errno.EACCES, "x", "/dev/x"), "run ./setup.sh"),
                            (OSError(errno.EBUSY, "x"), "in use by another program")):
            code, out = self.run_main(find_adapter=lambda: ("/dev/x", SERIAL),
                                      open_port=mock.Mock(side_effect=error))
            self.assertEqual(code, 1)
            self.assertIn(text, out)


try:
    tray = load("pulse-tray")
except (ImportError, ValueError):   # GTK or XApp not installed
    tray = None


@unittest.skipIf(tray is None, "GTK or XApp not installed")
class TrayTest(unittest.TestCase):
    ADAPTER = {"device": "adapter", "ok": True, "levels": {"Left": 61, "Right": 76}, "case": 96,
               "message": []}
    DOCKED = {"device": "case", "ok": True, "levels": {"Left": 93}, "case": None, "message": []}

    def test_reading_from_adapter(self):
        reading = tray.Reading.from_results([self.ADAPTER], 0)
        self.assertEqual(reading.lines(), ["Left: 61%", "Right: 76%", "Case: ~96%"])
        self.assertEqual(reading.panel(), "L61% R76%")

    def test_adapter_wins_unless_both_docked(self):
        self.assertEqual(tray.Reading.from_results([self.DOCKED, self.ADAPTER], 0).source, "adapter")
        failed = dict(self.ADAPTER, ok=False, levels={}, case=None)
        reading = tray.Reading.from_results([self.DOCKED, failed], 0)
        self.assertEqual(reading.lines(), ["Left: ~93% in case", "Right: no reading"])

    def test_no_reading(self):
        self.assertIsNone(tray.Reading.from_results([], 0))
        failed = dict(self.ADAPTER, ok=False, levels={}, message=["connecting...", "no earbuds connected"])
        self.assertIsNone(tray.Reading.from_results([failed], 0))

    def test_old_reading_leaves_the_panel(self):
        reading = tray.Reading.from_results([self.ADAPTER], 1000)
        self.assertTrue(reading.fresh(1000 + tray.STALE - 1))
        self.assertFalse(reading.fresh(1000 + tray.STALE))

    def test_one_docked_earbud_keeps_adapter_reading(self):
        full = tray.Reading.from_results([self.ADAPTER], 0)
        one = tray.Reading.from_results([self.DOCKED], 60)
        self.assertFalse(one.replaces(full))
        self.assertTrue(one.replaces(None))
        self.assertTrue(tray.Reading({"Left": 9, "Right": 9}, None, "case", 60).replaces(full))
        one.when = tray.STALE
        self.assertTrue(one.replaces(full))

    def test_menu_cells(self):
        reading = tray.Reading({"Left": 61}, 96, "adapter", 0, [])
        self.assertEqual([reading.cell(n) for n in ("Case", "Left", "Right")],
                         [(96, "~96%", True), (61, "61%", False), (None, "--", False)])
        docked = tray.Reading.from_results([self.DOCKED], 0)
        self.assertEqual([docked.cell(n) for n in ("Case", "Left")],
                         [(None, "--", False), (93, "~93%", True)])
        self.assertEqual([tray.battery_look(n)[0] for n in (None, 0, 50, 100)], [0, 0, 0.5, 1])
        self.assertNotEqual(tray.battery_look(20)[1], tray.battery_look(21)[1])

    def test_live_with_one_or_no_earbud(self):
        reading = tray.Reading({"Left": 61, "Right": 76}, 96, "adapter", 0, ["Right"])
        self.assertEqual(reading.panel(), "L-- R76%")
        self.assertEqual(reading.lines()[0], "Left: 61% (not connected)")
        reading.connected = []
        self.assertEqual(reading.panel(), "")

    def test_low_sides(self):
        reading = tray.Reading({"Left": 20, "Right": 21}, None, "adapter", 0)
        self.assertEqual(reading.low(), ["Left"])


class AdapterTestScript(unittest.TestCase):
    def test_open_error_is_reported(self):
        out = io.StringIO()
        with mock.patch.object(adapter, "find_adapter", return_value=("/dev/null", SERIAL)), \
             mock.patch.object(adapter, "open_port", side_effect=OSError(5, "I/O error")), \
             mock.patch("builtins.input", return_value="yes"), \
             mock.patch.object(sys, "argv", ["adapter-test"]), \
             contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as stop:
            adapter.main()
        self.assertEqual(stop.exception.code, 1)
        self.assertIn("plug it back in", out.getvalue())


if __name__ == "__main__":
    unittest.main()
