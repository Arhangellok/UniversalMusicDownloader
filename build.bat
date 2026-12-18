@echo off
chcp 65001 >nul
title Build Universal Music Studio
py -m pip install --upgrade pip
py -m pip install PySide6 pyinstaller py7zr
py -m pip install libtorrent
py -m PyInstaller --noconfirm --clean --onefile --windowed --name UniversalMusicDownloader --collect-all PySide6 --collect-all shiboken6 app.py
echo.
echo Готово! EXE находится в папке dist.
pause
