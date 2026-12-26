@echo off
setlocal
cd /d "%~dp0"
set "PYTHONNOUSERSITE=1"
set "PYTHONUSERBASE=%CD%\.pyuser"

set "PYTHON_EXE=.venv\Scripts\python.exe"
if not exist "%PYTHON_EXE%" (
    where py >nul 2>nul
    if not errorlevel 1 (
        py -3 -m venv .venv
    ) else (
        where python >nul 2>nul
        if errorlevel 1 (
            echo Python 3.10 or newer is needed to build the EXE.
            start "" "https://www.python.org/downloads/windows/"
            pause
            exit /b 1
        )
        python -m venv .venv
    )
    if errorlevel 1 (
        echo Could not create the build environment.
        pause
        exit /b 1
    )
)

echo Installing the pinned build requirements...
"%PYTHON_EXE%" -m pip install --disable-pip-version-check -r requirements-build.txt
if errorlevel 1 (
    echo Build dependency installation failed. Check your internet connection.
    pause
    exit /b 1
)

echo Building Max1382OutfitSlots.exe...
"%PYTHON_EXE%" -m PyInstaller --noconfirm --clean --onefile --name Max1382OutfitSlots --add-data "%CD%\outfit-slots.html;." --add-data "%CD%\gta-chalet-font.css;." --distpath dist --workpath build\pyinstaller --specpath build\pyinstaller main.py
if errorlevel 1 (
    echo EXE build failed. See the error above.
    pause
    exit /b 1
)

echo.
echo Built: %CD%\dist\Max1382OutfitSlots.exe
pause
endlocal
