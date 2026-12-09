@echo off
chcp 65001 >nul
echo ================================================
echo   Single-song thumbnails (1280x720)
echo ================================================
echo.
echo 1) Album folder: the folder that has the song and image folders.
echo    Tip: drag and drop the folder into this window.
echo.
set /p ALBUM=Album folder path:
echo.
echo 2) The album plan .md file (drag and drop it here).
echo    Singles and their titles are read from it.
echo    Press Enter to skip (then type the track numbers below).
set /p MDFILE=Plan .md file (optional):
echo.
echo 3) Single track numbers, e.g. 6,1,9
echo    Press Enter to use the singles listed in the .md file.
set /p TRACKS=Track numbers (optional):
echo.
echo 4) Which photo in each track folder to use (1 = first).
set /p PHOTO=Photo number (Enter = 1):
echo.
python -u "C:\Users\lg\Desktop\yt_automation\single_thumbnails.py" "%ALBUM%" "%MDFILE%" "%TRACKS%" "%PHOTO%"
echo.
echo ================================================
echo   Done. You can close this window.
echo ================================================
pause
