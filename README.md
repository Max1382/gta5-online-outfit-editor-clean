# Max 1382 GTA Outfit Slots

This folder is self-contained. It includes the outfit page, a small local API server, its Python dependencies, a BAT launcher, and a Windows EXE build script. It no longer needs a `main.py` or `requirements.txt` from another folder.

## Run with the BAT

Double-click `run-outfit-slots-1382.bat`. It creates `.venv` the first time, installs `requirements.txt`, starts the local server, and opens:

**http://127.0.0.1:1382/outfit-slots**

The BAT version requires Python 3.10 or newer and internet access on its first run to install Flask and Waitress. Server logs are written under `runlogs`.

## Build and run the EXE

1. Double-click `build-exe.bat`.
2. After it finishes, run `dist\Max1382OutfitSlots.exe`.

The EXE includes the Python runtime and required packages; the computer running it does not need Python installed. Keep the console window open while using the page. Close it to stop the local server. The build BAT uses Python 3.10 or newer and downloads the pinned build requirements once.

## Use the page

- Enter the PS4's private IP address. The local server listens on `127.0.0.1` only.
- Choose a GTA in-game outfit slot and read its current saved outfit.
- Paste either supported outfit format, edit the name, then choose **Save to browser** or **Save to character slot**.
- `-1/-1` means an empty component or prop. The app reads the slot back after a character-slot save.
- Browse premade outfit ideas at [Max1382.com outfits](https://max1382.com/outfits.php).

PS4 reads and saves require GTA V CUSA00411 v1.57 to be running and ps4debug-NG listening on port 744. Firmware support depends on the PS4's ps4debug-NG payload. The native GTA slot offsets in this app are specific to CUSA00411 v1.57.

GitHub Pages can display the static HTML, but a browser-only GitHub page cannot connect to ps4debug on the user's LAN. For PS4 access, use the BAT or EXE on the PC connected to the same network.

The source files are `main.py`, `core\classes\ps4debug.py`, `outfit-slots.html`, and `gta-chalet-font.css`. You can edit them and rebuild the EXE with `build-exe.bat`.
