@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo 正在打包飞迅 MD 阅读器便携版...
python -m PyInstaller --noconfirm --clean --onefile --windowed --distpath "." --name "飞迅MD阅读器" --icon "assets\app_icon.ico" --add-data "static;static" --add-data "docs;docs" --collect-all webview --hidden-import clr --hidden-import pythonnet --exclude-module numpy --exclude-module PIL --exclude-module Pillow --exclude-module cryptography --exclude-module pymupdf --exclude-module fitz --exclude-module chardet --exclude-module onnxruntime --exclude-module networkx --exclude-module scipy --exclude-module matplotlib --exclude-module cv2 --exclude-module torch --exclude-module transformers --exclude-module tkinter --exclude-module unittest --exclude-module pytest --exclude-module pydoc --exclude-module doctest --exclude-module setuptools --exclude-module pkg_resources --exclude-module psutil --exclude-module PyQt5 --exclude-module PyQt6 --exclude-module PySide6 --exclude-module wx --exclude-module gi --exclude-module qtpy app.py
if %errorlevel% neq 0 exit /b 1
if exist build rmdir /s /q build
ie4uinit.exe -show >nul 2>nul
echo 打包成功："%~dp0飞迅MD阅读器.exe"
