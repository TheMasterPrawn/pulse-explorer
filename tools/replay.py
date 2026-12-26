"""Feed a recording's adapter messages to adapter-test's Session; compare what it sends
with what Sony's driver sent. usage: python -I replay.py capture.pcap   (nothing is sent)"""
import collections, os, sys
sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import decode
at = decode.load_adapter_test()
rx, msgs = collections.defaultdict(bytearray), []
for t, dev, ep, x, comp, data in decode.packets(sys.argv[1]):
    if x == 3 and ep in (0x0B, 0x8B) and data and comp == bool(ep & 0x80):
        rx[ep] += data
        while b"\0" in rx[ep]:
            f, _, r = bytes(rx[ep]).partition(b"\0"); rx[ep] = bytearray(r)
            if f: msgs.append((t, ep == 0x0B, at.cobs_decode(f)))
rec = next(m for _, o, m in msgs if o and m[:4] == b"\0\2\0\x1f")
clock = [0.0]; at.time.monotonic = lambda: clock[0]
sent = []
class S(at.Session):
    def send(self, m): sent.append((clock[0], m))
s = S(-1, at.Messages(rec[4:20][::-1].hex(), rec[20:24]))
clock[0] = msgs[0][0]; s.start = clock[0]
s.schedule(s.messages.startup(), 0.06, per_link=False)
def run(until):
    while s.queue and s.queue[0][0] <= until:
        due, m, _ = s.queue.pop(0); clock[0] = max(clock[0], due); s.send(m)
    clock[0] = max(clock[0], until)
for t, out, m in msgs:
    if not out and not s.error: run(t); s.handle(m)
if not s.error: run(clock[0] + 1)
setup = lambda m: m[:1] in (b"\0", b"\x10") or m[4:7] == b"\x52\x0c\xf0"
ours = [m for _, m in sent if setup(m)]; sony = [m for _, o, m in msgs if o and setup(m)]
key = lambda m: m[:2] not in (b"\x10\x01", b"\x10\0", b"\x10\x04", b"\x10\x08", b"\x10\x03")
print("error:", s.error, "| links:", s.links, "| battery:", s.battery)
print("setup messages: ours", len(ours), "Sony", len(sony), "| same order, all:", ours == sony,
      "| without acks:", list(filter(key, ours)) == list(filter(key, sony)))
print("setup messages Sony never sent:", len(set(ours) - set(sony)), "| missing from ours:", len(set(sony) - set(ours)))
