@echo off
echo === Sound Tester Build ===
echo.

echo Installing PyInstaller...
pip install pyinstaller
echo.

echo Building executable...
pyinstaller --onefile --windowed --name "SoundTester" soundtester.py
echo.

if exist "dist\SoundTester.exe" (
    echo Build successful!
    echo Executable: dist\SoundTester.exe
    echo.
    echo Right-click the exe and select "Pin to taskbar" to keep it handy.
) else (
    echo Build failed. Check the output above for errors.
)

echo.
pause
