# GitHub upload checklist

Upload the contents of this folder to the repository root. Keep the `core/classes` and `dist` folders intact.

Included files:
- `main.py`, `core/classes/ps4debug.py`, and package `__init__.py` files: local API server and PS4 outfit-slot reads/saves.
- `outfit-slots.html` and `gta-chalet-font.css`: the browser page and GTA Chalet name styling.
- `requirements.txt` and `requirements-build.txt`: runtime and EXE build dependencies.
- `run-outfit-slots-1382.bat`: Python/BAT launch option.
- `build-exe.bat`: rebuild the Windows executable from source.
- `dist/Max1382OutfitSlots.exe`: ready-to-run Windows executable.
- `.gitignore` and `README.md`: repository housekeeping and user instructions.

Do not upload `.venv`, `build`, `__pycache__`, or run logs. They are local build/runtime files and are not included here.

For PS4 operations, run the BAT or EXE on the PC on the same network as the console. GitHub Pages can show the HTML but cannot provide the local PS4 API.
