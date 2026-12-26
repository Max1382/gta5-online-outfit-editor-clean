@echo off
setlocal
cd /d "%~dp0"
set "OUTFIT_SLOTS_PORT=1382"

if not exist ".venv\Scripts\python.exe" (
    where py >nul 2>nul
    if not errorlevel 1 (
        py -3 -m venv .venv
    ) else (
        where python >nul 2>nul
        if errorlevel 1 (
            echo Python 3.10 or newer is required for the BAT version.
            start "" "https://www.python.org/downloads/windows/"
            pause
            exit /b 1
        )
        python -m venv .venv
    )
    if errorlevel 1 (
        echo Could not create .venv.
        pause
        exit /b 1
    )
)

echo Checking the app dependencies...
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -r requirements.txt
if errorlevel 1 (
    echo Package install failed. Check your internet connection and requirements.txt.
    pause
    exit /b 1
)

powershell -NoProfile -ExecutionPolicy Bypass -Command "$root=(Get-Location).Path; $url='http://127.0.0.1:1382/outfit-slots'; $health='http://127.0.0.1:1382/health'; $ready=$false; try { $r=Invoke-WebRequest -Uri $health -UseBasicParsing -TimeoutSec 2; if ($r.Content -match 'max1382-outfit-slots') { $ready=$true } } catch {}; if (-not $ready) { New-Item -ItemType Directory -Force -Path (Join-Path $root 'runlogs') | Out-Null; $python=Join-Path $root '.venv\Scripts\python.exe'; Start-Process -FilePath $python -ArgumentList 'main.py --no-browser' -WorkingDirectory $root -WindowStyle Hidden -RedirectStandardOutput (Join-Path $root 'runlogs\outfit-slots.log') -RedirectStandardError (Join-Path $root 'runlogs\outfit-slots-error.log'); for($i=0;$i -lt 40;$i++){ Start-Sleep -Milliseconds 500; try { $r=Invoke-WebRequest -Uri $health -UseBasicParsing -TimeoutSec 2; if ($r.Content -match 'max1382-outfit-slots') { $ready=$true; break } } catch {} } }; if (-not $ready) { Write-Host 'The outfit slots app did not start. Check runlogs\outfit-slots-error.log or close the app using port 1382.'; exit 1 }; Start-Process $url; Write-Host 'Max 1382 Outfit Slots is open at http://127.0.0.1:1382/outfit-slots'"
if errorlevel 1 (
    echo.
    pause
    exit /b 1
)

endlocal
