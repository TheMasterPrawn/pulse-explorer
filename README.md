# PULSE Explore battery on Linux

Battery levels for Sony PULSE Explore earbuds. Python standard library only.

| | Status |
|---|---|
| Earbuds docked, case plugged in by USB | Works (case firmware 2.04) |
| Earbuds in use, adapter firmware 1.43 | Should work; reported by FerrisPulse, not tested here |
| Earbuds in use, adapter firmware 2.06 | Works, with a brief sound dropout; see "Firmware 2.06" |
| The case's own battery | Works through a 2.06 adapter; unconfirmed over USB, see "Case battery" |

## Everyday use

    ./setup.sh           # once: installs the udev rule, asks for sudo
    ./pulse-battery      # show levels
    ./pulse-tray &       # panel icon, see "Panel icon"
    ./pulse-battery --raw   # also dump the report, device ID bytes hidden
    ./pulse-battery --json  # for other programs; --case-only never touches the adapter

Through the case or older adapter firmware it only reads, and levels come in 16 steps, so
they are good to about 7%. They can be stale or too high just after docking or while charging.

## Firmware 2.06

This firmware only gives battery levels to a program acting as Sony's Windows driver.
`pulse-battery` connects that way, reads the levels in exact percentages and exits, in about
3 seconds. **This is not read-only, and it affects sound:**

- Each earbud drops out for under a second while it connects. Don't run it during a call,
  or on a timer.
- The next time you dock the earbuds and take them out, the adapter may restart itself. Sound
  moves to another output for about 2 seconds, then comes back.
- If sound does not come back, unplug the adapter and plug it back in.
- It sends connection setup, acknowledgements and reads. Setup writes connection state
  to the adapter. It never sends firmware, volume, EQ or other setting commands.
- Setup includes a 4-byte ID made from a hash of this PC's machine ID and the adapter's
  serial number. Whether the adapter stores it has not been checked.

The case level is what the earbuds last reported, so it can be out of date. The two earbuds
can disagree about it by several percent; the latest one is shown.

If both earbuds are docked and the case is plugged in by USB, the adapter is left alone.

`adapter-test` makes the same connection but stays on for 20 seconds and prints every step,
for finding problems. `./adapter-test --check` only checks access. Its output leaves out
serial numbers and device addresses, but shows the earbuds' name.

## Panel icon

`pulse-tray` puts an earbuds icon in the panel with both levels, such as `L47% R55%`. Click
it for all levels, "Show L/R levels in panel" (on by default) and "Start at login". Tested on
Cinnamon; it needs GTK 3 and XApp, which Linux Mint includes.

Readings are live: the tray keeps one connection to the adapter open, so sound drops out
briefly when it starts, and levels then update at least every minute. It shows `--` for an
earbud that is not connected. An earbud at 20% or less shows a notification.

- When an earbud comes back from the case the tray may reconnect both, so sound can stop for
  5 to 10 seconds. If it does not come back, quit the tray and replug the adapter.
- After repeated failed connections it stops trying, and "Reconnect" appears in the menu.
- While it runs, `pulse-battery` cannot use the adapter.
- Its log, without serials or addresses, is `~/.cache/pulse-explorer/live.log`.

## Case battery

Byte 43 of the case's `0xB0` report may be the case's own level (0-15). It went from 15 to
14 while charging the earbuds, which is not proof. To check, use the case unplugged for a
few days, plug it in and run `./pulse-battery --raw` straight away. In the row starting
`32:`, byte 43 is the 12th value. It should be clearly lower, then rise as the case charges.

## Files

- `pulse-battery`: the battery script
- `pulse-tray`, `icons/`: the panel icon; it runs `pulse-battery --json`
- `pslink.py`: the connection to a 2.06 adapter
- `setup.sh`, `70-pulse-explore.rules`: give the logged-in user read and
  write access to the devices
- `adapter-test`: the diagnostic above
- `tools/`: record and decode USB captures of Sony's Windows driver
- `CLAUDE.md`: findings so far, open questions and next steps
- `tests.py`: offline tests, no hardware needed: `python3 tests.py`

To undo the setup: `sudo rm /etc/udev/rules.d/70-pulse-explore.rules`, then replug.

## Credits

- [FerrisPulse](https://github.com/Ferris-echo/FerrisPulse): the `0xB0` report layout
- [Earshot](https://github.com/farazfarid/Earshot): the serial protocol. `pslink.py`
  ports its message code, MIT License; see `THIRD_PARTY_NOTICES.md`

## License

MIT, see `LICENSE`. Code ported from Earshot keeps its own MIT notice in
`THIRD_PARTY_NOTICES.md`. `docs/sony-app.png` is a screenshot of Sony's app, included for
reference only; the license does not cover it. This project is not affiliated with Sony.
