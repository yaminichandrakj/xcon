@echo off
rem Builds XCon.exe next to this file. Needs Python 3.10+ and: pip install pyinstaller
cd /d "%~dp0source"
python -m PyInstaller --noconfirm --clean --onefile --noconsole --name XCon --icon "%~dp0source\ui\assets\xcon.ico" --version-file "%~dp0source\version.txt" --add-data "%~dp0source\ui;ui" --hidden-import tray --hidden-import notice --hidden-import devices --hidden-import winicon --hidden-import padkeys --hidden-import textfocus --hidden-import screenstate --hidden-import hidhide --distpath "%~dp0." --workpath "%~dp0build" --specpath "%~dp0build" xcon.py
