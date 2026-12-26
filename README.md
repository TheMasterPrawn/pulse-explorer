# PULSE Explore battery on Linux

See the battery levels of your Sony PULSE Explore earbuds in the Linux panel: left, right
and case.

![The panel icon showing L47% R55%, and its menu with case, left and right levels](docs/tray.png)

## Install

**You need** PULSE Explore earbuds, their PlayStation Link USB adapter with firmware 2.06, and
Linux Mint with the Cinnamon desktop. Ubuntu or Debian with Cinnamon, MATE or Xfce may work
too, but has not been tried. The adapter's firmware is checked for you.

1. **[Download the ZIP file](https://github.com/TheMasterPrawn/pulse-explorer/archive/refs/heads/main.zip)**
   and extract it: right-click it in your Downloads folder and choose *Extract Here*.
2. Open the new `pulse-explorer-main` folder, right-click an empty space and choose
   *Open in Terminal*.
3. Type this, press Enter, and give your password when asked. You may not see the
   password as you type; that is normal.

       bash install.sh

4. Plug in the adapter and take both earbuds out of the case.
5. Open **PULSE Explore battery** from your applications menu. The earbuds icon appears in the
   panel, and the levels follow within about 10 seconds. Sound drops out briefly.
6. To have it there every time, click the icon and tick **Start at login**.

**To update,** choose *Quit* in the icon's menu, then download and install it again the same way.

**To remove it,** download it again if you deleted the folder, and run
`bash install.sh --uninstall` in step 3.

### If something is wrong

| What you see | What to do |
|---|---|
| `L-- R--` and "Waiting for the earbuds" | Take the earbuds out of the case and check that they play sound |
| "Expected one PS Link adapter serial port, found 0" | Plug in the adapter, or try another USB port |
| "Adapter firmware is ..., not 0206" | The panel icon only works with firmware 2.06. Sony's PlayStation Link app for Windows may offer an update |
| "No permission to open the adapter" | Unplug the adapter and plug it back in. If that does not help, run the installer again |
| "Gave up" and a *Reconnect* item | Unplug the adapter, plug it back in, then choose *Reconnect* |
| No sound in one or both earbuds | Choose *Quit*, then unplug the adapter and plug it back in |

Still stuck? Open an [issue](https://github.com/TheMasterPrawn/pulse-explorer/issues) and include
the file `.cache/pulse-explorer/live.log` from your home folder
(press Ctrl+H to see hidden folders). It leaves out serial numbers and
device addresses, but includes the earbuds' name.

## What works

| | Status |
|---|---|
| Earbuds docked, case plugged in by USB | Works (case firmware 2.04) |
| Earbuds in use, adapter firmware 1.43 | Should work; reported by FerrisPulse, not tested here |
| Earbuds in use, adapter firmware 2.06 | Works, with a brief sound dropout; see "Firmware 2.06" |
| The case's own battery | Works through a 2.06 adapter; unconfirmed over USB, see "Case battery" |

## In a terminal

Run these in the downloaded folder, after installing:

    ./pulse-battery         # show levels once
    ./pulse-battery --raw   # also dump the report, device ID bytes hidden
    ./pulse-battery --json  # for other programs; --case-only never touches the adapter
    ./pulse-tray &          # the panel icon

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
- `pulse-tray`, `icons/`: the panel icon; it runs `pulse-battery --watch`
- `pslink.py`: the connection to a 2.06 adapter
- `install.sh`: installs or removes the app
- `70-pulse-explore.rules`: gives the logged-in user read and
  write access to the devices
- `adapter-test`: the diagnostic above
- `tools/`: record and decode USB captures of Sony's Windows driver
- `CLAUDE.md`: findings so far, open questions and next steps
- `tests.py`: offline tests, no hardware needed: `python3 tests.py`

## Credits

- [FerrisPulse](https://github.com/Ferris-echo/FerrisPulse): the `0xB0` report layout
- [Earshot](https://github.com/farazfarid/Earshot): the serial protocol. `pslink.py`
  ports its message code, MIT License; see `THIRD_PARTY_NOTICES.md`

## License

MIT, see `LICENSE`. Code ported from Earshot keeps its own MIT notice in
`THIRD_PARTY_NOTICES.md`. This project is not affiliated with Sony.
