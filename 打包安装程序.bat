@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo [1/2] 正在打包飞迅 MD 阅读器便携版...
call "%~dp0打包EXE.bat"
if %errorlevel% neq 0 exit /b 1

set "ISCC_EXE="
if exist "%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe" set "ISCC_EXE=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"
if not defined ISCC_EXE if exist "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" set "ISCC_EXE=C:\Program Files (x86)\Inno Setup 6\ISCC.exe"
if not defined ISCC_EXE if exist "C:\Program Files\Inno Setup 6\ISCC.exe" set "ISCC_EXE=C:\Program Files\Inno Setup 6\ISCC.exe"
if not defined ISCC_EXE (
    echo 错误：未找到 Inno Setup 6 的 ISCC.exe！
    exit /b 1
)

echo [2/2] 正在编译飞迅 MD 阅读器全中文安装程序...
"%ISCC_EXE%" "%~dp0installer\feixun_setup.iss"
if %errorlevel% neq 0 exit /b 1
ie4uinit.exe -show >nul 2>nul
echo 安装程序打包成功："%~dp0飞迅MD阅读器_安装程序.exe"
