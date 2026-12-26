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
- **Who sent it:** byte 3 of a property message is `88` for the first earbud to connect and
  `90` for the second. That is order, not side.
- **Side:** byte 12 of the offer (counting from 0) is `01` for left and `02` for right. Byte 7
  is the connection slot, `10` first and `20` second.
- **Audio reply:** a fixed message for the first earbud and a longer one for the second,
  identical in both captures. The old version copied the offer instead and got it wrong.
- **`00 05` on accepting** always carried the right earbud's address, also for the left. That
  is also the address in the adapter's own link record (`0b f0`), which `pslink.py` uses.
- Reads start `20 70`; once both are linked, both earbuds answer.

`pslink.py` does all this. Fed the adapter's side of both captures, it sent the same
connection messages as Sony's driver in the same order (checked before the code moved from
`adapter-test` to `pslink.py`). It leaves out what the driver does after linking: writing a
host record to the earbuds (`01 fe`), updating the link record (`0a f0`, `0b f0`) and the
authentication (`10 f0`, `11 f0`).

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

1. Accept a returning earbud without reconnecting both (background below). Do not guess the
   answer to its audio offer: a wrong one silences an earbud. **On Windows, capture it:**
   1. Earbuds out of the case, adapter unplugged. Run `tools/record.cmd` as administrator,
      then plug the adapter into the same port as for the earlier captures.
   2. Play music, wait 20 seconds, and note the levels in Sony's app.
   3. Dock both earbuds for 10 seconds, take them out, wait 20 seconds.
   4. The same with only the left, then with only the right. Note the time of each step and
      whether the other earbud kept playing. Ctrl+C to stop.
   5. `python -I tools/decode.py <capture> --all`, and find what follows each `10 06`: the
      `10 01`, the driver's accept messages, the `18 82 03` offer (byte 7 is the slot, byte 12
      the side, bytes 44 on the audio part), the `18 01` after it, and the `00 10` answer.
   6. Compare with `AUDIO_OFFER`, `AUDIO_TAIL` and `AUDIO_CONFIG` in `pslink.py`. Either the
      slot or the audio part must differ from what is known. Add the recorded answers, with
      tests, then have the user retest live levels on Linux.

   Later `live.log` files on the Linux PC also show the slot and audio part of the offer.
2. Check one earbud alone, and none connected, with plain `pulse-battery`.

### Live levels on hardware (2026-12-26)

Tested with music: both earbuds docked and undocked, then left alone, then right alone. The
user reports sound came back each time. What `live.log` showed:

- Every return, also of both together, made an audio offer that `audio_config` does not
  recognise. The session then ends and a new one links both earbuds, 5 to 7 seconds after the
  earbud announced itself. So it works through a full reconnect, not by rejoining.
- On docking, an earbud sends its battery with last byte 3, then the adapter sends `10 06` with
  `11 00`, or `09 00` when it was the second to leave. That is not the connection slot, so the
  code forgets both addresses, which is harmless.
- `10 08` always carried `10 02`.
- The adapter did not restart on USB while the connection was held open.
- A docked earbud's case level jumped (82 to 95), then disagreed with the other earbud's.

Sound continues in both earbuds after "Check now" in the tray (confirmed by the user).
Without live levels, the tray must not poll the adapter: every connection interrupts sound.

To record another capture on Windows, run `tools/record.cmd` as administrator with the adapter
unplugged, then plug it in. It uses USBPcap1, the adapter's root hub on this PC, and records
only devices plugged in after it starts. `tools/decode.py` prints a capture with identifiers
masked; `tools/replay.py` compares `pslink.py` with Sony's driver. The first two captures
are on the Windows PC in `C:\dev\pulse-capture`, not in this repo; `record.cmd` saves new
ones to `%USERPROFILE%\pulse-capture`.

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
