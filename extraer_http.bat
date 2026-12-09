@echo off
REM Modo HTTP de tiktok-filter (SIN celular): pide el ranking de ligas a TikTok por internet.
REM Doble clic: pregunta las ligas.  Desde consola:  extraer_http.bat --liga C1,C2,C3
cd /d "%~dp0"
set "PY=.venv\Scripts\python.exe"
if exist "%~dp0python\python.exe" set "PY=%~dp0python\python.exe"
if not exist "%PY%" (
  echo [X] No hay Python. Ejecuta primero instalar.bat
  pause
  exit /b 1
)
set PYTHONIOENCODING=utf-8
set PYTHONUNBUFFERED=1
set TIKTOK_FILTER_CONSOLE=1

set "ARGS=%*"
if not "%ARGS%"=="" goto correr

:preguntar
cls
echo ================================================
echo   tiktok-filter - modo HTTP (sin celular)
echo ================================================
echo.
echo Ligas posibles: A1-A3, B1-B5, C1-C5, D1-D5
echo.
echo Escribe la liga o las ligas SEPARADAS SOLO POR COMAS, sin espacios.
echo   Una liga:     C1
echo   Varias:       C1,C2,C3
echo (Si escribes minusculas o espacios no pasa nada, se corrigen solos.)
echo.
set "LIGAS="
set /p "LIGAS=Ligas: "
if not defined LIGAS goto preguntar
set "NORM="
for /f "usebackq delims=" %%N in (`call "%PY%" -m sam.ligas "%LIGAS%"`) do set "NORM=%%N"
if not defined NORM set "NORM=INVALIDO:"
if "%NORM:~0,9%"=="INVALIDO:" (
  echo.
  echo [X] No entendi: %NORM:~9%
  echo     Usa letra A-D y numero, separadas por comas. Ejemplo: C1,C2,C3
  pause
  goto preguntar
)
echo.
echo Ligas a buscar: %NORM%
set "ARGS=--liga %NORM%"
:correr
title tiktok-filter HTTP %ARGS%
echo.
echo Iniciando modo HTTP: %ARGS%
echo No hace falta el celular. Necesita internet y tu sesion de TikTok.
echo.
"%PY%" main.py http %ARGS%
echo.
echo Terminado. Los txt y Excel quedaron en la carpeta output.
if exist output start "" explorer output
pause
