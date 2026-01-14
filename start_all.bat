@echo off
echo ==========================================
echo       AI Flashcard Generator (FastAPI)
echo ==========================================
echo.

echo Starting the Application...
start "AI Flashcard" cmd /k "python -m uvicorn main:app --reload --port 8000"

echo.
echo Launching your Dashboard in 3 seconds...
timeout /t 3 >null
start 

echo.
echo ==========================================
echo DONE! The app is now running on FastAPI.
echo ==========================================
pause
