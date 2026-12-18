@echo off
chcp 65001 >nul
title Build Universal Music Downloader
py -m pip install --upgrade pip
py -m pip install pyinstaller
py -m PyInstaller --noconfirm --clean --onefile --windowed --name UniversalMusicDownloader app.py
echo.
echo Готово! EXE находится в папке dist.
pause
