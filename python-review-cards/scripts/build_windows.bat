@echo off
setlocal EnableExtensions
cd /d "%~dp0.."

echo ========================================
echo  Python 复习卡片 — Windows x64 打包
echo  布局: onedir（文件夹分发，便于附带 runtime）
echo  注意: 会保留 dist 内 card-user-data.json / notes-images
echo        分发请用 scripts\ship_to_desktop.bat（只更 exe/_internal）
echo        权威注解在 %%LOCALAPPDATA%%\PythonReviewCards\
echo ========================================
echo.

where python >nul 2>&1
if errorlevel 1 (
  echo [错误] 未找到 python。请安装 Python 3.10+ 并勾选 Add to PATH。
  exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
  echo [1/5] 创建 GUI 虚拟环境 .venv ...
  python -m venv .venv
  if errorlevel 1 exit /b 1
) else (
  echo [1/5] 复用已有 .venv
)

call ".venv\Scripts\activate.bat"
if errorlevel 1 exit /b 1

echo [2/5] 安装 GUI 依赖与 PyInstaller ...
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python -m pip install "pyinstaller>=6.0"
if errorlevel 1 exit /b 1

echo [3/6] PyInstaller onedir + windowed ...
REM Preserve user annotations across rebuilds (never wipe notes/marks/drafts).
set "UD_BACKUP=%TEMP%\prc-userdata-backup-%RANDOM%"
mkdir "%UD_BACKUP%" >nul 2>&1
if exist "dist\PythonReviewCards\runtime\card-user-data.json" (
  copy /Y "dist\PythonReviewCards\runtime\card-user-data.json" "%UD_BACKUP%\" >nul
)
if exist "dist\PythonReviewCards\runtime\notes-images" (
  xcopy /E /I /Y "dist\PythonReviewCards\runtime\notes-images" "%UD_BACKUP%\notes-images\" >nul
)
if exist "dist\PythonReviewCards\runtime\python-choice.json" (
  copy /Y "dist\PythonReviewCards\runtime\python-choice.json" "%UD_BACKUP%\" >nul
)

if exist build rmdir /s /q build
if exist dist\PythonReviewCards rmdir /s /q dist\PythonReviewCards

pyinstaller --noconfirm --clean --windowed --onedir ^
  --name PythonReviewCards ^
  --add-data "runtime\requirements-runtime.txt;runtime" ^
  --add-data "samples;samples" ^
  --add-data "docs\markdown-template.md;docs" ^
  main.py
if errorlevel 1 (
  echo [错误] PyInstaller 失败。
  exit /b 1
)

set "DIST=dist\PythonReviewCards"
if not exist "%DIST%\PythonReviewCards.exe" (
  echo [错误] 未找到 %DIST%\PythonReviewCards.exe
  exit /b 1
)

echo [4/6] 确保 dist 内有 runtime 清单 ...
if not exist "%DIST%\runtime" mkdir "%DIST%\runtime"
copy /Y "runtime\requirements-runtime.txt" "%DIST%\runtime\" >nul

echo [5/6] 恢复用户数据（若上次 dist 中有）...
if exist "%UD_BACKUP%\card-user-data.json" (
  copy /Y "%UD_BACKUP%\card-user-data.json" "%DIST%\runtime\" >nul
)
if exist "%UD_BACKUP%\python-choice.json" (
  copy /Y "%UD_BACKUP%\python-choice.json" "%DIST%\runtime\" >nul
)
if exist "%UD_BACKUP%\notes-images" (
  xcopy /E /I /Y "%UD_BACKUP%\notes-images" "%DIST%\runtime\notes-images\" >nul
)
rmdir /s /q "%UD_BACKUP%" >nul 2>&1

echo [6/6] 在 dist 内预置 runtime\venv（含 numpy）...
if exist "%DIST%\runtime\venv" rmdir /s /q "%DIST%\runtime\venv"
python -m venv "%DIST%\runtime\venv"
if errorlevel 1 (
  echo [警告] 无法在 dist 内创建 venv。用户可在 exe 内用「帮助 → 配置运行环境」。
  goto :done
)
"%DIST%\runtime\venv\Scripts\python.exe" -m pip install --upgrade pip
"%DIST%\runtime\venv\Scripts\python.exe" -m pip install -r "%DIST%\runtime\requirements-runtime.txt"
if errorlevel 1 (
  echo [警告] runtime 依赖安装失败。用户可稍后在界面内重新配置。
)

:done
echo.
echo ========================================
echo  完成（请在本机 Windows 上运行本脚本；Linux 云端不会生成 Win64 exe）
echo.
echo  可执行文件:
echo    %CD%\%DIST%\PythonReviewCards.exe
echo.
echo  分发整个文件夹:
echo    %CD%\%DIST%\
echo  （内含 _internal\、runtime\venv\、samples\）
echo.
echo  建议再打成 zip 发给用户，勿只拷贝单个 exe。
echo ========================================
endlocal
exit /b 0
