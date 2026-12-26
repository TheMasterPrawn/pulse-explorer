"""Decode a USBPcap recording of the PS Link adapter, with identifiers masked.

usage: python -I decode.py capture.pcap [--all]
Prints a per-device summary (to spot unwanted devices), then the decoded control
channel, compared with what pslink would send. --all keeps repeated messages.
"""
import collections, importlib.machinery, importlib.util, os, struct, sys, types

REPO = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pslink.py")
XFER = {0: "iso", 1: "interrupt", 2: "control", 3: "bulk"}


def load_pslink():
    for name in ("fcntl", "termios", "tty"):      # Linux-only, unused here
        if importlib.util.find_spec(name) is None or sys.platform == "win32":
            sys.modules.setdefault(name, types.ModuleType(name))
    loader = importlib.machinery.SourceFileLoader("pslink", REPO)
    sys.dont_write_bytecode = True
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader("pslink", loader))
    loader.exec_module(module)
    return module


def packets(path):
    with open(path, "rb") as f:
        head = f.read(24)
        if head[:4] == b"\x0a\x0d\x0d\x0a":
            sys.exit("This is pcapng. Convert it first: editcap -F pcap in.pcapng out.pcap")
        if struct.unpack("<I", head[:4])[0] != 0xA1B2C3D4 or struct.unpack("<I", head[20:24])[0] != 249:
            sys.exit("Not a USBPcap .pcap file.")
        t0 = None
        while len(rec := f.read(16)) == 16:
            sec, usec, size, _ = struct.unpack("<IIII", rec)
            p = f.read(size)
            if len(p) < 27:
                break
            t = sec + usec / 1e6
            t0 = t if t0 is None else t0
            hlen, _, status, _, info, _, dev, ep, xfer, _ = struct.unpack("<HQIHBHHBBI", p[:27])
            yield t - t0, dev, ep, xfer, bool(info & 1), p[hlen:]


def main():
    path, keep = sys.argv[1], "--all" in sys.argv
    at = load_pslink()
    count, rx, messages = collections.Counter(), collections.defaultdict(bytearray), []
    for t, dev, ep, xfer, completed, data in packets(path):
        count[dev, XFER.get(xfer, xfer), ep] += 1
        # Data travels on the request for OUT endpoints, on the completion for IN.
        if xfer == 3 and ep in (0x0B, 0x8B) and data and completed == bool(ep & 0x80):
            buf = rx[dev, ep]
            buf += data
            while b"\0" in buf:
                frame, _, rest = bytes(buf).partition(b"\0")
                rx[dev, ep] = buf = bytearray(rest)
                if frame:
                    messages.append((t, dev, ep == 0x0B, at.cobs_decode(frame)))
    adapters = {m[1] for m in messages}
    print("== devices recorded")
    for (dev, kind, ep), n in sorted(count.items(), key=str):
        flag = "" if dev in adapters else "   <-- NOT the adapter's control channel"
        print(f"  dev {dev:3} {kind:9} ep {ep:02x}  {n:7} packets{flag}")

    # Learn identifiers, so they are shown as labels instead of values.
    masks = {}
    def learn(value, label):
        if len(value) >= 4 and any(value) and value not in masks:
            n = len({v for v in masks.values() if v.startswith(label)}) // 2 + 1
            masks[value], masks[value[::-1]] = f"{label}{n}", f"{label}{n}r"
    serial = host = None
    for _, _, out, m in messages:
        if m and out and m[:4] == b"\x00\x02\x00\x1f" and len(m) >= 24:
            serial, host = m[4:20][::-1], m[20:24]
            learn(serial, "SERIAL"); learn(serial[8:12], "PARTSERIAL"); learn(host, "HOST")
        if m and not out and m[:2] == b"\x10\x01":
            learn(m[2:6], "ADDR"); learn(m[6:10], "PEER"); learn(m[13:29], "HEADSET")
        if m and not out and m[:2] == b"\x20\x20" and m[4:6] == b"\x0b\xf0" and len(m) >= 28:
            learn(m[20:24], "LINKID")
    for _, _, out, m in messages:                 # after the announcements, which name these better
        if m and out and m[:4] == b"\x00\x05\x00\x23":
            learn(m[4:8], "ADDR")
        if m and not out and m[:2] == b"\x20\x20":
            for prop, group, value in at.properties(m):
                if (prop, group) == (0x0B, 0xF0):  # link records: addresses even with no earbud
                    for i in (1, 5, 13, 17, 21, 33):
                        learn(value[i:i + 4], "LINKADDR")
    def show(m):
        parts = [m]
        for value, label in sorted(masks.items(), key=lambda kv: -len(kv[0])):
            new = []
            for part in parts:
                if isinstance(part, str):
                    new.append(part); continue
                pieces = part.split(value)
                for i, piece in enumerate(pieces):
                    new += [f"<{label}>"] * (i > 0) + [piece]
            parts = new
        text = " ".join(p if isinstance(p, str) else p.hex(" ") for p in parts if p)
        return text if len(m) <= 90 else text[:240] + f" ... ({len(m)} bytes)"

    known = {}
    if serial:
        stored = next((e[2][5:9] for _, _, o, m in messages if m and not o and m[:2] == b"\x20\x20"
                       for e in at.properties(m) if e[:2] == (0x0B, 0xF0) and len(e[2]) == 0x25), b"")
        ours = at.Messages(serial.hex(), host)
        for label, group in (("startup", ours.startup()), ("connected", ours.connected(True))):
            for i, m in enumerate(group):
                known.setdefault(m, f"{label}[{i}]")
        for value, label in list(masks.items()):
            if label.startswith("ADDR") and not label.endswith("r"):
                for i, m in enumerate(ours.accept(value, stored)):
                    known.setdefault(m, f"accept[{i}] for {label}")

    print("\n== control channel (> to adapter, < from adapter)")
    offer, last, battery, linked = None, collections.Counter(), [], set()
    sent = set()
    for t, dev, out, m in messages:
        if m is None:
            print(f"{t:9.3f} {'>' if out else '<'} malformed frame"); continue
        note = ""
        if out:
            sent.add(m)
            if m in known: note = "same as pslink " + known[m]
            elif m[:2] == b"\x00\x10": note = "AUDIO CONFIG"
            elif m[:2] not in (b"\x30\x01", b"\x10\x01", b"\x10\x00", b"\x10\x08", b"\x10\x06"):
                note = "not sent by pslink"
        elif m[:3] == b"\x18\x82\x03": offer, note = m, f"AUDIO OFFER, {len(m)} bytes"
        elif m[:2] == b"\x18\x01":
            want = at.audio_config(offer or b"", m, linked)
            note = "AUDIO TAIL; pslink would answer: " + (show(want) if want else "nothing (unfamiliar)")
        elif m[:2] == b"\x10\x08" and offer: linked.add(offer[7])
        elif m[:2] == b"\x10\x06" and len(m) > 2: linked.discard(at.dropped_slot(m[2]))
        elif len(m) >= 7 and m[:2] == b"\x20\x20" and m[3] == 0x23:
            value = m[7:7 + m[6]]
            note = f"property {m[4]:02x}/{m[5]:02x} = {show(value)}"
            if (m[4], m[5]) == (0x10, 0xFE):
                note = f"BATTERY {list(value)}"; battery.append((t, list(value)))
        last[out, m] += 1
        if keep or last[out, m] == 1:
            print(f"{t:9.3f} {'>' if out else '<'} {show(m)}" + (f"   # {note}" if note else ""))
    print("\n== battery replies"); [print(f"  {t:8.3f}  {v}") for t, v in battery] or print("  none")
    print("\n== pslink messages Sony's driver never sent")
    missing = [label for m, label in known.items() if m not in sent]
    print("  " + (", ".join(missing) if missing else "none"))


if __name__ == "__main__":
    main()
