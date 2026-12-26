# Max 1382 GTA Outfit Slots

This folder is self-contained. It includes the outfit page, a small local API server, its Python dependencies, a BAT launcher, and a Windows EXE build script. It no longer needs a `main.py` or `requirements.txt` from another folder.

## Run with the BAT

Double-click `run-outfit-slots-1382.bat`. It creates `.venv` the first time, installs `requirements.txt`, starts the local server, and opens:

**http://127.0.0.1:1382/outfit-slots**

The BAT version requires Python 3.10 or newer and internet access on its first run to install Flask and Waitress. Server logs are written under `runlogs`.

## Easy mode · pre-made EXE

A ready-to-run EXE is already included in `dist\Max1382OutfitSlots.exe`. Run it to start the local page; you do not need to build it or install Python.

## Build your own EXE

1. Double-click `build-exe.bat`.
2. After it finishes, run `dist\Max1382OutfitSlots.exe`.

The EXE includes the Python runtime and required packages; the computer running it does not need Python installed. Keep the console window open while using the page. Close it to stop the local server. The build BAT uses Python 3.10 or newer and downloads the pinned build requirements once.

## Use the page

- On page startup, the Hub checks both saved console IPs on port 744 and selects the running supported GTA build. If both consoles are online, it keeps the console you previously selected. You can change it manually or press **Auto-detect console** again. The local server listens on `127.0.0.1` only.
- Choose a GTA in-game outfit slot and read its current saved outfit.
- Paste either supported outfit format, edit the name, then choose **Save to browser** or **Save to character slot**.
- `-1/-1` means an empty component or prop. The app reads the slot back after a character-slot save.
- Browse premade outfit ideas at [Max1382.com outfits](https://max1382.com/outfits.php).

PS4 reads and saves require GTA V CUSA00411 v1.57 to be running and ps4debug-NG listening on port 744. Firmware support depends on the PS4's ps4debug-NG payload. The native GTA slot offsets in the PS4 editor are specific to CUSA00411 v1.57.

### PS5 GTA Enhanced

The PS5 section recognizes the GTA V Enhanced title IDs PPSA01721, PPSA03420, PPSA03421, PPSA04263, PPSA04264, and PPSA04265 at v01.011.001 using ps5debug-NG on port 744. The current outfit-slot layout profile is for v01.011.001; other app versions are detected but rejected for memory edits until their layout is verified. Press Auto-detect console, or select PS5; the page reads the saved slot names automatically. It uses one exact saved outfit name and its zero-based slot as a temporary anchor, then reads the other 20 slot names and outfit values. Any saved name can be used; the current default is `New Outfit 0` in slot index 0. After reading, the console-aware picker in Paste outfit data and the slot cards show the GTA outfit number and saved name. The picker shows a PS5 saved outfit label when PS5 is selected, and the PS4 picker is hidden. The GTA name guide also includes the documented font and style candidates. The slot layout was checked against two distinct temporary outfits on one live console. Apply pasted outfit to PS5 slot performs guarded live-memory edits and verifies read-back; this has been confirmed to change the visible outfit on the test PS5. GTA's persistent save/commit path has not been verified, so a PS5 edit may not survive restarting GTA. The app does not call an unverified game save function.

GitHub Pages can display the static HTML, but a browser-only GitHub page cannot connect to ps4debug on the user's LAN. For PS4 access, use the BAT or EXE on the PC connected to the same network.

The source files are `main.py`, `core\classes\ps4debug.py`, `outfit-slots.html`, and `gta-chalet-font.css`. You can edit them and rebuild the EXE with `build-exe.bat`.




