@echo off
chcp 65001 >nul
echo ================================================
echo   CapCut - photo pan 2 (speed / alternate / round trip)
echo ================================================
echo.
echo IMPORTANT: close CapCut completely before continuing.
echo.
echo Give the "CapCut Drafts" folder (all projects inside),
echo or the album folder that contains it, or one project folder.
echo Tip: drag and drop the folder into this window.
echo.
set /p DRAFTS=CapCut Drafts folder path:
echo.
echo 1) Zoom size for every photo, e.g. 120, 130, 140
set /p SCALE=Zoom %% (Enter = 120):
echo.
echo 2) Speed: how much it moves per second (30 calm, 50 normal, 70 lively).
echo    If you type a speed, the positions in step 3 are not used.
echo    Press Enter to skip and use positions instead.
set /p SPEED=Speed per second (optional):
echo.
echo 3) Only when no speed: Position X at start and end (CapCut Position X numbers).
echo    Press Enter on both to use the widest range.
set /p LEFTX=Start (left) position X (optional):
set /p RIGHTX=End (right) position X (optional):
echo.
echo 4) Alternate direction every photo? (left-right, then right-left ...)
set /p ALTER=Alternate y/n (Enter = n):
echo.
echo 5) Round trip for long photos (spare option, normally n)
set /p PINGPONG=Round trip y/n (Enter = n):
echo.
echo 6) Photo length in seconds, e.g. 10, 15, 20, 25, 30
echo    Photos are laid again at this length. Press Enter to keep the current length.
set /p PHOTOSEC=Photo length seconds (optional):
echo.
python -u "C:\Users\lg\Desktop\yt_automation\capcut_pan_keyframes2.py" "%DRAFTS%" "%SCALE%" "%LEFTX%" "%RIGHTX%" "%SPEED%" "%ALTER%" "%PINGPONG%" "%PHOTOSEC%"
echo.
echo ================================================
echo   Done. You can close this window.
echo ================================================
pause
