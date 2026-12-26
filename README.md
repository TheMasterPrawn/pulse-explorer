# PULSE Explore battery on Linux

Battery levels for Sony PULSE Explore earbuds. Python standard library only.

| | Status |
|---|---|
| Earbuds docked, case plugged in by USB | Works (case firmware 2.04) |
| Earbuds in use, adapter firmware 1.43 | Should work; reported by FerrisPulse, not tested here |
| Earbuds in use, adapter firmware 2.06 | Experiment only, disturbs sound; see "Adapter test" |
| The case's own battery | Unconfirmed; see "Case battery" |

## Everyday use

    ./setup.sh           # once: installs the udev rule, asks for sudo
    ./pulse-battery      # show levels
    ./pulse-battery --raw   # also dump the report, device ID bytes hidden

`pulse-battery` only reads. Levels come in 16 steps, so they are good to about 7%.
They can be stale or too high just after docking or while charging.

## Adapter test

Adapter firmware 2.06 dropped the report `pulse-battery` uses. Battery data moved to a
serial channel, which only answers a program acting as Sony's Windows driver.
`adapter-test` does that once and prints the battery reply. It is an experiment.

**It is not read-only.** Before running it, know that:

- One earbud, or both, may go silent until you unplug and replug the adapter. An earlier
  version did this. The current one copies Sony's connection messages for both earbuds, but
  has not been tried on hardware yet. Don't run it during a call.
- It sends connection setup, acknowledgements and reads. Setup writes connection state
  to the adapter. It never sends firmware, volume, EQ or other setting commands.
- Setup includes a host record with a random ID. No lasting effect is known, but
  whether the adapter stores it has not been checked.

Steps:

1. Take both earbuds out of the case, play music and check that you hear it in both.
2. Check access without sending anything: `sudo ./adapter-test --check`
3. Run it: `sudo ./adapter-test`, then type `yes`. It takes up to about a minute.
4. Unplug the adapter and plug it back in. Check that sound works again.

It stays connected for 20 seconds once both earbuds are linked. Note whether both keep
playing, then and after it ends. It finishes with the left, right and case levels.
The output leaves out serial numbers and device addresses. It does show the earbuds'
name, so check that line before sharing if you have given them a personal name.

## Case battery

Byte 43 of the case's `0xB0` report may be the case's own level (0-15). It went from 15 to
14 while charging the earbuds, which is not proof. To check, use the case unplugged for a
few days, plug it in and run `./pulse-battery --raw` straight away. In the row starting
`32:`, byte 43 is the 12th value. It should be clearly lower, then rise as the case charges.

## Files

- `pulse-battery`: the battery script
- `setup.sh`, `70-pulse-explore.rules`: give the logged-in user read and
  write access to the devices (`pulse-battery` itself only reads)
- `adapter-test`: the one-off experiment above
- `CLAUDE.md`: findings so far, open questions and next steps
- `tests.py`: offline tests, no hardware needed: `python3 tests.py`

To undo the setup: `sudo rm /etc/udev/rules.d/70-pulse-explore.rules`, then replug.

## Credits

- [FerrisPulse](https://github.com/Ferris-echo/FerrisPulse): the `0xB0` report layout
- [Earshot](https://github.com/farazfarid/Earshot): the serial protocol. `adapter-test`
  ports its message code, MIT License; see `THIRD_PARTY_NOTICES.md`
