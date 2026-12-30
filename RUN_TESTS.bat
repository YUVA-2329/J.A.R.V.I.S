@echo off
setlocal
cd /d "%~dp0"
title JARVIS tests
set "PYTHONPATH=%~dp0source\tests\_tools"
set PYTHONUTF8=1
set PYTHONDONTWRITEBYTECODE=1
set "OUT=%~dp0test-results"
if not exist "%OUT%\work" mkdir "%OUT%\work"
echo JARVIS tests. They use their own temporary folder, not your files, settings or PIN.
echo.
echo Part 1 of 2: automated tests. This takes a few minutes.
runtime\python.exe -m pytest -q -rs --basetemp "%OUT%\work\auto" -p no:cacheprovider -c source\pyproject.toml source\tests > "%OUT%\automated-tests.txt" 2>&1
set A=%ERRORLEVEL%
runtime\python.exe -c "print(open(r'%OUT%\automated-tests.txt',encoding='utf-8',errors='replace').read().strip().splitlines()[-1])"
echo.
echo Part 2 of 2: real use on this computer. Notepad and Character Map will open and close.
echo Your saved Gemini key is used for about 10 small requests with made-up text.
echo When asked, say "Hey JARVIS", wait a moment, then ask the question shown.
echo.
runtime\python.exe source\tests\e2e\run_e2e.py --out "%OUT%" --work "%OUT%\work" %*
set B=%ERRORLEVEL%
echo.
if "%A%%B%"=="00" (echo No test failed. Check above for any marked BLOCKED.) else (echo Some tests failed. The details are in the test-results folder.)
echo The results leave out your key and PIN. They can show folder names from this computer.
pause
exit /b %A%%B%
