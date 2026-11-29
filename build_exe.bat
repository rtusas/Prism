@echo off
chcp 65001 >nul
if not exist "icon.ico" (
    python make_icon.py
)
if not exist "deno.exe" if exist "%USERPROFILE%\.deno\bin\deno.exe" (
    copy "%USERPROFILE%\.deno\bin\deno.exe" "deno.exe" >nul
)

set DENO_ARG=
if exist "deno.exe" (
    set DENO_ARG=--add-binary "deno.exe;."
    echo [OK] deno.exe найден и будет зашит в сборку!
) else (
    echo [!] deno.exe не найден, собираю без него.
)

pip install pyinstaller >nul
pyinstaller --noconfirm --windowed --onedir ^
  --name "PrismPlayer" ^
  --icon="icon.ico" ^
  --add-data "icon.ico;." ^
  %DENO_ARG% ^
  --collect-all customtkinter ^
  --collect-all imageio_ffmpeg ^
  --collect-all syncedlyrics ^
  main.py

echo.
echo Готово! Запусти для проверки: dist\PrismPlayer\PrismPlayer.exe
pause