@echo off
rem Records only devices plugged in AFTER this starts. Run as administrator.
rem Recordings hold serials and addresses: keep them out of this public repo.
set DIR=%USERPROFILE%\pulse-capture
if not exist "%DIR%" mkdir "%DIR%"
set OUT=%DIR%\explore-%RANDOM%.pcap
echo The adapter must be UNPLUGGED now, and the earbuds out of the case.
pause
echo Recording to %OUT%
echo Plug in the adapter in the SAME port. Press Ctrl+C here when finished.
"C:\Program Files\USBPcap\USBPcapCMD.exe" -d \\.\USBPcap1 --capture-from-new-devices -o "%OUT%"
