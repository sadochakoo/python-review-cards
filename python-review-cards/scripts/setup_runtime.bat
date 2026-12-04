@echo off
setlocal
cd /d "%~dp0.."

echo [Python 复习卡片] 创建 / 刷新 runtime\venv ...
where python >nul 2>&1
if errorlevel 1 (
  echo 未找到 python。请先安装 Python 3.10+ 并勾选 Add to PATH。
  exit /b 1
)

python main.py --setup-runtime
if errorlevel 1 (
  echo 设置失败。
  exit /b 1
)

echo.
echo 完成。之后请用「应用 GUI 的 venv」启动界面，例如：
echo   .venv\Scripts\activate
echo   python main.py --samples
echo 题目代码将在 runtime\venv 中运行（含 numpy 等预装库）。
endlocal
