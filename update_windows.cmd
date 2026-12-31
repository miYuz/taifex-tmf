@echo off
setlocal
pushd "%~dp0" || exit /b 1
where python >nul 2>&1
if errorlevel 1 (
    py -3 update.py
) else (
    python update.py
)
if errorlevel 1 (
    echo Update failed. Check the message above and retry later.
    popd
    pause
    exit /b 1
)
start "" "%~dp0docs\index.html"
popd
endlocal
