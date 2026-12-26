# Handoff notes

State as of 2026-12-26. Read README.md first; this file covers what is known, what is
still a guess, and what to do next. Update it as things get confirmed.

This repo is **public**. Never commit USB captures, serial numbers, device addresses or
personal details. Captures belong outside this folder.

## Goal

Left, right and case battery levels for PULSE Explore on Linux, through a PS Link adapter
(054c:0ecc) on firmware 2.06. That firmware has no HID report 0xB0, so
`pulse-battery` connects over the serial channel instead (`pslink.py`).

## Established

- The first version of `adapter-test` completed the serial handshake in about 2 seconds and
  got battery replies (property 0x10), but one earbud went silent: the right one in one run,
  the left in another. The user's account suggests it stays silent until the adapter is
  replugged (not timed precisely). The adapter does not drop off USB meanwhile.
- Sony's Windows app shows left, right and case with only the adapter connected and both
  earbuds out of the case. So the case level reaches Windows via the adapter, though it
  may be a remembered value.

## Readings

| Source | Left / byte 1 | Right / byte 2 | Case / byte 3 |
|---|---|---|---|
| adapter-test, run 1 | 79 | 97 | 0 |
| Windows app, after charging in the case | 100% | 100% | 100% |
| Windows app, later | 80% | 100% | 100% |
| adapter-test, after that | 99 | 100 | 0 |

The columns were labelled before the captures below. Byte 1 is the level of whichever
earbud answered and byte 2 is the case. That explains why the last two rows seemed to
disagree: 99 was probably the right earbud, not the left.

Other values in that last run: property 0x16 = 0f (mic level, per Earshot), 0x1a = 00,
0x00 = 32 bytes. A later run reported 0x00 as "not a support list", so it is probably not a
plain bitmap of supported properties. Its meaning
is unknown.

## From two Windows captures (2026-12-26)

| Capture | App: case / left / right | Left earbud sent | Right earbud sent | Connected first |
|---|---|---|---|---|
| 1 | 100 / 60 / 80% | 59 then 60, case 98 | 77, case 98 | left |
| 2 | 86 / 66 / 80% | 67, case 87 | 81, case 84 | right |

The user heard music in both earbuds in capture 1; not recorded for capture 2.

- **The earbuds are two separate links**, each with its own address, `10 01` announcement and
  `18 82 03` offer. Sony's driver accepts both, one at a time.
- **Battery:** each earbud sends `<own level> <case level> 00`. The two can disagree on the
  case by a few percent.
- **Who sent it:** byte 3 of a property message gives the connection slot, not the side: `88`
  is slot `10`, `90` is slot `20`, `98` is slot `30`.
- **Side:** byte 12 of the offer (counting from 0) is `01` for left and `02` for right. Byte 7
  is the connection slot: `10` then `20` on a fresh start, but see the docking capture below.
- **Audio reply:** a fixed message for the first earbud and a longer one for the second,
  identical in both captures (more cases in the docking capture below). The old version copied the offer instead and got it wrong.
- **`00 05` on accepting** always carried the right earbud's address, also for the left. That
  is also the address in the adapter's own link record (`0b f0`), which `pslink.py` uses.
- Reads start `20 70`; once both are linked, both earbuds answer.

`pslink.py` does all this. Fed the adapter's side of both captures, it sent the same
connection messages as Sony's driver in the same order (checked before the code moved from
`adapter-test` to `pslink.py`). It leaves out what the driver does after linking: writing a
host record to the earbuds (`01 fe`), updating the link record (`0a f0`, `0b f0`) and the
authentication (`10 f0`, `11 f0`).

## Docking capture on Windows (2026-12-26, `explore-20993.pcap`)

The user reports sound came back normally each time. What the recording shows, which differs
a little from the planned rounds:

| Time | Event | Slot in offer | Sony's audio reply |
|---|---|---|---|
| 16:59:48 | left connects, alone | 10 | `e2`, codec bytes `02` and `00 80` |
| 17:00:05 | left docked | | |
| 17:00:39 | left returns, alone | 20 | `e2`, codec bytes `04` and `01 00` |
| 17:00:40 | right joins | 10 | `e3`, same as in the first two captures |
| 17:01:17 | both docked, 20 ms apart | | `00 10 f0 00`, 50 ms after the first left |
| 17:01:30 | left returns, alone | 30 | `e2`, codec bytes `06` and `01 80` |
| 17:02:06 | left docked | | |
| 17:02:25 | right returns, alone | 10 | `e2`, codec bytes `02` and `00 80` |
| 17:03:40 | left joins | 20 | `e3`, same as above |

- **The reply depends on how many earbuds are linked, not on the slot.** Alone: `e2`, with
  two values that follow the slot. Joining the other: `e3`, whichever slot came first.
- The audio part of the offer never changed; only the slot did. The old code failed on slot
  `30`, and would have sent the wrong reply to a lone earbud in slot `20`.
- **`10 06`** does carry the slot, in its first byte: `09` is `10`, `11` is `20`, `19` is `30`.
- `0c f0 .. 17 01` is sent when an earbud links alone, `0c f0 .. 17 03` when the last leaves.
- Last battery byte on docking: 3, 3 and 3, then 1 for the left.
- Sony's app about a minute after the last event: case 86%, left 53%, right 60%. The
  earbuds' last messages were left 55 / case 85 and right 62 / case 80.
- **Not recorded:** one earbud docking while the other stays linked, and a pair that includes
  slot `30`. For that pair `pslink.py` sends nothing and reconnects both, as before.

`tools/replay.py` finds the same connection messages in the same order as Sony's driver for
all three captures. On Linux hardware, see the retest below.

## On hardware, Linux (2026-12-26, adapter-test staying connected 20 seconds)

- Both earbuds link in about 2.5 seconds. Each loses sound for under a second, then both keep
  playing, also after the script exits.
- A second run without replugging works.
- After a run, docking both earbuds and taking them out made the adapter restart itself on USB
  (gone 1.2 seconds, 28 seconds after the script ended). Sound came back in both. Seen once.
- Levels: left 63, right 77, case 96; a few minutes later 61, 76, 96.
- When docked, the earbuds sent battery messages unasked: right 76/96 with last byte 3, left
  61/88 with last byte 1. Otherwise the last byte is 0.

## Guesses, not confirmed

- The last battery byte shows docked or charging status.
- Byte 43 of the case's 0xB0 report is the case level. It read 0f in every raw sample on
  2026-12-26, in line with the app's 100%, but could be a constant.
- Case readings just after docking are unreliable: they rose from 80% to 93% in 90 seconds.

## Next steps

1. **Capture pairs that include slot `30` on Windows.** On Linux this is what happens on every
   return, so both earbuds still get reconnected (see the retest below). Do not guess the
   audio reply: a wrong one silences an earbud. With music playing and 20 seconds between steps:
   1. Start `tools/record.cmd`, plug in the adapter, and have **both** earbuds out and playing.
   2. Dock only the left for 10 seconds while the right **stays out and playing**. Take it out.
   3. The same with only the right, while the left stays out and playing.
   4. Dock both for 10 seconds, then take both out together. Repeat this once.
   5. In `tools/decode.py <capture> --all`, find Sony's `00 10` reply for each pair (10+30 and
      20+30, in either order), and anything it sends when one earbud leaves and the other stays.
2. Add those replies to `audio_config` with tests, and retest on Linux.
3. The tray always uses live readings, without a menu option, at the user's request. That makes
   steps 1 and 2 matter: every returning earbud now costs 5 to 10 seconds of sound.
4. The tray's menu follows the layout of Sony's app (`docs/sony-app.png`) with our own icons;
   keep it that way, without Sony's artwork or the PS Link logo. Cinnamon shows no icon for a
   symbolic SVG given by path, so `icons/pulse-tray.svg` is a normal one.
5. Check one earbud alone, and none connected, with plain `pulse-battery`.

### Live levels on hardware (2026-12-26)

Tested with music: both earbuds docked and undocked, then left alone, then right alone. The
user reports sound came back each time. What `live.log` showed:

- Every return, also of both together, made an audio offer that `audio_config` does not
  recognise. The session then ends and a new one links both earbuds, 5 to 7 seconds after the
  earbud announced itself. So it works through a full reconnect, not by rejoining.
- On docking, an earbud sends its battery with last byte 3, then the adapter sends `10 06` with
  `11 00`, or `09 00` when it was the second to leave. The first byte is the
  connection slot (see the docking capture).
- `10 08` always carried `10 02`.
- The adapter did not restart on USB while the connection was held open.
- A docked earbud's case level jumped (82 to 95), then disagreed with the other earbud's.

### Retest with the docking-capture replies (2026-12-26, 17:11)

Sound came back each time, but all three returns still ended in a full reconnect of about 5
seconds. The user heard both earbuds stop, then come back one shortly after the other.

| Step | Returning earbud's slot | Slot already linked |
|---|---|---|
| Both docked, both out | 10 (the second one out) | 30 |
| Left docked, left out | 30 | 20 |
| Right docked, right out | 30 | 10 |

A lone earbud in slot `30` linked with its recorded reply. The audio part of the offer was the
known one each time; only the pairing has no recorded reply.

### Second set (2026-12-26, 17:16)

A different 2.06 adapter with its own PULSE Explore earbuds, swapped in while the tray had live
levels on. The tray connected by itself, both earbuds linked in about 3 seconds without retries,
and the user hears sound. Its audio offer is the recorded one. Levels were 89 / 89 / 92, so left
and right could not be told apart yet.

Docking left, then right, showed the correct side leaving. Both returns got slot `30` and
reconnected both earbuds, in 8 to 11 seconds: the adapter answered `10 04` (not ready) three
times. This set is years old and fell from 89 / 89 to 76 / 73 in under 4 minutes; the new set
lost 2 to 3 points in about the same time.

The user compared the levels with Sony's Windows app and found them "spot on".

Sound continues in both earbuds after "Check now" in the tray (confirmed by the user).
Never poll the adapter with new connections: each one interrupts sound.

To record another capture on Windows, run `tools/record.cmd` as administrator with the adapter
unplugged, then plug it in. It uses USBPcap1, the adapter's root hub on this PC, and records
only devices plugged in after it starts. `tools/decode.py` prints a capture with identifiers
masked; `tools/replay.py` compares `pslink.py` with Sony's driver. The three captures
are on the Windows PC in `C:\dev\pulse-capture`, not in this repo; `tools/record.cmd` saves
new ones to `%USERPROFILE%\pulse-capture`.

## Rules for the serial channel

- Only send messages seen in a capture of Sony's driver, or property reads. Never send
  firmware, volume, EQ or other setting commands.
- Never send only part of the startup sequence: it silences the earbuds until a replug.
- Do not print addresses or serials. Values over 3 bytes are shown by length only.

## Working here

- The scripts and `tests.py` are Linux-only (`fcntl`, `termios`). On Windows, use WSL for
  the tests: `python3 tests.py`. They need no hardware.
- `pulse-battery` and `adapter-test` interrupt sound, so let the user run them. `adapter-test
  --check` sends nothing.
- A fresh clone does not carry over the git identity. To keep a real name and email out of
  commits, set `user.name` to `TheMasterPrawn` and `user.email` to
  `7848415+TheMasterPrawn@users.noreply.github.com` for this repo.
