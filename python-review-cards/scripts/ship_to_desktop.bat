@echo off
setlocal EnableExtensions
cd /d "%~dp0.."
set "DIST=%CD%\dist\PythonReviewCards"
set "SOFT=C:\Users\31208\Desktop\Python????-??????\??"
set "DEST=%SOFT%\PythonReviewCards"
set "DEST_MD=%SOFT%\PythonReviewCards-md"
if not exist "%DIST%\PythonReviewCards.exe" (
  echo [ERROR] Run build_windows.bat first.
  exit /b 1
)
echo Shipping exe+_internal only. Will NOT overwrite card-user-data.json
if not exist "%DEST%" mkdir "%DEST%"
if not exist "%DEST_MD%" mkdir "%DEST_MD%"
copy /Y "%DIST%\PythonReviewCards.exe" "%DEST%\" >nul
copy /Y "%DIST%\PythonReviewCards.exe" "%DEST_MD%\" >nul
if exist "%DEST%\_internal" rmdir /s /q "%DEST%\_internal"
if exist "%DEST_MD%\_internal" rmdir /s /q "%DEST_MD%\_internal"
xcopy /E /I /Y "%DIST%\_internal" "%DEST%\_internal\" >nul
xcopy /E /I /Y "%DIST%\_internal" "%DEST_MD%\_internal\" >nul
if not exist "%DEST%\runtime" mkdir "%DEST%\runtime"
if exist "%DIST%\runtime\requirements-runtime.txt" copy /Y "%DIST%\runtime\requirements-runtime.txt" "%DEST%\runtime\" >nul
echo Done. Prefer PythonReviewCards-md. AppData holds canonical user data.
endlocal
exit /b 0
