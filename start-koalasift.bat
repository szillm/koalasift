@echo off
REM SPDX-License-Identifier: AGPL-3.0-or-later
REM Copyright (c) 2026 szillm
rem Starts KoalaSift with Docker Desktop and opens it in the browser (Windows).
setlocal EnableExtensions
chcp 65001 >nul
cd /d "%~dp0"
title Start KoalaSift

where docker >nul 2>nul
if errorlevel 1 (
  echo Docker Desktop is not installed. Please install it first: https://www.docker.com/products/docker-desktop/
  pause
  exit /b 1
)

docker info >nul 2>nul
if errorlevel 1 (
  echo Starting Docker Desktop ...
  if exist "%ProgramFiles%\Docker\Docker\Docker Desktop.exe" start "" "%ProgramFiles%\Docker\Docker\Docker Desktop.exe"
  for /l %%i in (1,1,90) do (
    docker info >nul 2>nul && goto dockerok
    timeout /t 2 /nobreak >nul
  )
  echo Docker Desktop does not respond. Please start Docker Desktop and try again.
  pause
  exit /b 1
)
:dockerok

if not exist ".env" (
  copy ".env.example" ".env" >nul
  echo.
  echo The settings file .env has been created and now opens in Notepad.
  echo Enter your picture folder at KS_LIBRARY_HOST_PATH, e.g. C:/Users/Name/Pictures
  echo ^(use forward slashes /^), then save the file and close Notepad.
  notepad ".env"
)
findstr /b /c:"KS_LIBRARY_HOST_PATH=/path/to/" ".env" >nul
if not errorlevel 1 (
  echo No picture folder is set in .env yet ^(KS_LIBRARY_HOST_PATH^).
  notepad ".env"
  findstr /b /c:"KS_LIBRARY_HOST_PATH=/path/to/" ".env" >nul
  if not errorlevel 1 (
    pause
    exit /b 1
  )
)

set "PORT=8765"
for /f "tokens=1,* delims==" %%a in ('findstr /b /c:"KS_PORT=" ".env"') do set "PORT=%%b"

echo Starting KoalaSift ...
docker compose up -d
if errorlevel 1 (
  echo Start failed, see the messages above.
  pause
  exit /b 1
)

echo Waiting for KoalaSift to be ready ...
for /l %%i in (1,1,60) do (
  curl -s -o nul "http://localhost:%PORT%/api/health" && goto up
  timeout /t 2 /nobreak >nul
)
echo KoalaSift does not respond yet. Open http://localhost:%PORT%/ in your browser in a moment.
pause
exit /b 1

:up
start "" "http://localhost:%PORT%/"
echo KoalaSift is running: http://localhost:%PORT%/  ^(stop it with stop-koalasift.bat^)
timeout /t 5 >nul
