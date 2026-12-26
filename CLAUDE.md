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

- `adapter-test` completes the serial handshake with the Explore in about 2 seconds and
  gets battery replies (property 0x10).
- Taking over the adapter disturbs sound: one earbud goes silent. It was the right one in
  one run and the left in another. The user's account suggests it stays silent until the
  adapter is replugged (not timed precisely). The adapter does not drop off USB meanwhile.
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

The last two disagree on the left earbud. Unexplained: the app may have been showing an old
reading, or the earbud may have been charged in between.

Other values in that last run: property 0x16 = 0f (mic level, per Earshot), 0x1a = 00,
0x00 = 32 bytes. A later run reported 0x00 as "not a support list", so it is probably not a
plain bitmap of supported properties. Not fully ruled out: the check in
`supported_properties` also requires 0x11 and 0x14, which the Explore has not been seen to
answer. Its meaning is unknown.

## Guesses, not confirmed

- Battery bytes 1 and 2 are left and right, in that order.
- Byte 3 is not a plain case percentage (0 while the app said 100%). Meaning unknown.
- The silent earbud comes from connection setup or the audio reply (`audio_config`) being
  modelled on the PULSE Elite, a single headset.
- Byte 43 of the case's 0xB0 report is the case level. It read 0f in every raw sample on
  2026-12-26, in line with the app's 100%, but could be a constant.
- Case readings just after docking are unreliable: they rose from 80% to 93% in 90 seconds.

## Next step: a USB capture on Windows

One USBPcap recording of Sony's driver and app should answer all the open questions.

1. Install Wireshark with the USBPcap option, and Sony's PlayStation Link driver and app.
2. Unplug keyboards and other devices from the root hub being recorded: a capture can
   include what is typed.
3. With the adapter unplugged and the earbuds out of the case, start recording that hub.
4. Plug in the adapter, open Sony's app, and write down all three levels. Uneven left and
   right levels are best.
5. Play a few seconds of music in both ears, stop, and save outside this folder.

Then decode it. Control traffic is on bulk endpoints 0x0B (to adapter) and 0x8B (from
adapter), COBS-encoded and ended by 00. Earshot's `Tools/usbpcap.py` parses such captures and
its `PROTOCOL.md` describes the messages. Look for:

- **Audio:** differences between what Sony's driver sends and `Messages` / `audio_config`,
  especially the answer to the `18 82 03` offer and the `18 01` message.
- **Case level:** which property the app reads, or the adapter sends, for the case.
- **Left/right:** property 0x10 replies against the levels noted in step 4.

Fix the silent earbud before adding 2.06 support to `pulse-battery` or building anything
that keeps the connection open.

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
