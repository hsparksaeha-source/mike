@echo off
chcp 65001 >nul
echo ================================================
echo   CapCut Auto Assemble - Pop song
echo ================================================
echo.
echo Give the folder that directly contains the two required
echo subfolders (song files / image files) and the lyrics .srt file.
echo Do not give the subfolder itself - give the folder one level above it.
echo.
echo OR give a parent folder that contains many such song folders,
echo to process all of them in one run.
echo.
echo Tip: drag and drop the folder into this window instead of typing.
echo.
set /p TARGET=Source folder path:
echo.
echo Output folder: this should be the real CapCut Drafts folder
echo CapCut is using for this project (usually under Documents).
echo Press Enter to just save inside each song folder instead.
set /p OUTDIR=Output CapCut Drafts folder (optional):
echo.
echo Image order in each numbered image folder:
echo   1) normal (oldest created first)
echo   2) reversed (newest created first = the order they were made in Flow)
set ORDER=1
set /p ORDER=Choose 1 or 2 (Enter = 1):
echo.
if "%ORDER%"=="2" goto REVERSED
python -u "C:\Users\lg\Desktop\yt_automation\capcut_assemble_playlist.py" "%TARGET%" "%OUTDIR%"
goto FINISHED
:REVERSED
python -u "C:\Users\lg\Desktop\yt_automation\capcut_reverse_images.py" capcut_assemble_playlist.py "%TARGET%" "%OUTDIR%"
:FINISHED
echo.
echo ================================================
echo   Done. You can close this window.
echo ================================================
pause
