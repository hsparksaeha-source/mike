@echo off
chcp 65001 >nul
echo ================================================
echo   CapCut Auto Assemble - Pop (IMAGES REVERSED)
echo ================================================
echo.
echo Same as the normal pop assemble program, except the photos in each
echo numbered image folder (1, 2, 3 ...) are used newest-created first.
echo Song order does not change.
echo.
echo Give the album folder that contains the song and image folders.
echo Tip: drag and drop the folder into this window instead of typing.
echo.
set /p PARENT=Album folder path:
echo.
echo Output folder: channel folder, album folder or CapCut Drafts folder.
echo Press Enter to use the default location.
set /p OUTDIR=Output folder (optional):
echo.
python -u "C:\Users\lg\Desktop\yt_automation\capcut_reverse_images.py" capcut_assemble_playlist.py "%PARENT%" "%OUTDIR%"
echo.
echo ================================================
echo   Done. You can close this window.
echo ================================================
pause
