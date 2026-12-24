@echo off
chcp 65001 >nul
cd /d "%~dp0.."
echo === PhoneToPC Windows 打包 ===
python -c "import sys; assert sys.version_info >= (3,9), '需要 Python 3.9+'"
if errorlevel 1 goto :err
if not exist ".venv" python -m venv .venv
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip
python -m pip install -r requirements-build.txt
python scripts\build.py
if errorlevel 1 goto :err
echo === 完成，产物在 releases\PhoneToPC-Windows.exe ===
pause
exit /b 0
:err
echo === 打包失败，请查看上方错误信息 ===
pause
exit /b 1
