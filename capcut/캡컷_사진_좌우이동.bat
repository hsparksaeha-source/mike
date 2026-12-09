@echo off
chcp 65001 >nul
echo ================================================
echo   CapCut - photo slides left to right (pan)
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
echo 1) Zoom size for every photo, e.g. 120, 140
set /p SCALE=Zoom %% (Enter = 120):
echo.
echo 2) Position X at the start and at the end of each photo
echo    (same numbers as CapCut's Position X box), e.g. -760 and -500.
echo    Press Enter on both to use the widest range without empty edges.
set /p LEFTX=Start (left) position X (optional):
set /p RIGHTX=End (right) position X (optional):
echo.
python -u "C:\Users\lg\Desktop\yt_automation\capcut_pan_keyframes.py" "%DRAFTS%" "%SCALE%" "%LEFTX%" "%RIGHTX%"
echo.
echo ================================================
echo   Done. You can close this window.
echo ================================================
pause
