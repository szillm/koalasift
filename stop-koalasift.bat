@echo off
REM SPDX-License-Identifier: AGPL-3.0-or-later
REM Copyright (c) 2026 szillm
rem Stops KoalaSift (Windows). Data in the folder "data" and your pictures stay untouched.
setlocal EnableExtensions
chcp 65001 >nul
cd /d "%~dp0"
title Stop KoalaSift
docker compose down
if errorlevel 1 (
  echo Stopping failed. Is Docker Desktop running?
  pause
  exit /b 1
)
echo KoalaSift has stopped.
timeout /t 5 >nul
