# Handoff notes

State as of 2026-12-26. Read README.md first; this file covers what is known, what is
still a guess, and what to do next. Update it as things get confirmed.

This repo is **public**. Never commit USB captures, serial numbers, device addresses or
personal details. Captures belong outside this folder.

## Goal

Left, right and case battery levels for PULSE Explore on Linux, through a PS Link adapter
(054c:0ecc) on firmware 2.06. That firmware has no HID report 0xB0, so `pulse-battery`
only works there through the case on USB (054c:0ed0).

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
  is also the address in the adapter's own link record (`0b f0`), which `adapter-test` uses.
- Reads start `20 70`; once both are linked, both earbuds answer.

`adapter-test` now does all this. Fed the adapter's side of both captures, it sends the same
connection messages as Sony's driver in the same order. **It has not run on hardware yet.**
It leaves out what the driver does after linking: writing a host record to the earbuds
(`01 fe`), updating the link record (`0a f0`, `0b f0`) and the authentication (`10 f0`,
`11 f0`).

## Guesses, not confirmed

- The silent earbud came from accepting only the first one. The next run will show it.
- Sound carries on after `adapter-test` exits. Unknown; the adapter stays in driver mode.
- Byte 43 of the case's 0xB0 report is the case level. It read 0f in every raw sample on
  2026-12-26, in line with the app's 100%, but could be a constant.
- Case readings just after docking are unreliable: they rose from 80% to 93% in 90 seconds.

## Next steps

1. Run `adapter-test` on Linux with music playing. Note whether both earbuds play during the
   20 seconds it stays connected, and whether they still do after it exits.
2. If both keep playing: add 2.06 support to `pulse-battery`.
3. If not: compare with the messages left out above.

To record another capture on Windows, run `tools/record.cmd` as administrator with the adapter
unplugged, then plug it in. It uses USBPcap1, the adapter's root hub on this PC, and records
only devices plugged in after it starts. `tools/decode.py` prints a capture with identifiers
masked; `tools/replay.py` compares `adapter-test` with Sony's driver. The two captures are on
the Windows PC in `C:\dev\pulse-capture`, not in this repo.

## Rules for adapter-test

- Only send messages seen in a capture of Sony's driver, or property reads. Never send
  firmware, volume, EQ or other setting commands.
- Never send only part of the startup sequence: it silences the earbuds until a replug.
- Do not print addresses or serials. Values over 3 bytes are shown by length only.

## Working here

- The scripts and `tests.py` are Linux-only (`fcntl`, `termios`). On Windows, use WSL for
  the tests: `python3 tests.py`. They need no hardware.
- `adapter-test` needs sudo and a typed `yes`, so the user runs it.
- A fresh clone does not carry over the git identity. To keep a real name and email out of
  commits, set `user.name` to `TheMasterPrawn` and `user.email` to
  `7848415+TheMasterPrawn@users.noreply.github.com` for this repo.
