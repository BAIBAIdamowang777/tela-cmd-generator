@echo off
rem ============================================================
rem  Tela command generator - launcher
rem  Finds a pythonw.exe that actually has tkinter available.
rem  No install, no registry writes, no admin rights.
rem ============================================================
setlocal enabledelayedexpansion
set "HERE=%~dp0"
set "PYW="

rem ---- 1) standard per-user install: %LOCALAPPDATA%\Programs\Python\Python3XX
for /d %%d in ("%LOCALAPPDATA%\Programs\Python\Python3*") do call :try "%%d\pythonw.exe"

rem ---- 2) all-users install
if not defined PYW for /d %%d in ("%ProgramFiles%\Python3*") do call :try "%%d\pythonw.exe"

rem ---- 3) anything on PATH (verified below, so a tkinter-less build is skipped)
if not defined PYW for /f "delims=" %%i in ('where pythonw 2^>nul') do call :try "%%i"

if not defined PYW (
  echo.
  echo [ERROR] Could not find a Python with tkinter.
  echo.
  echo   Install Python 3.8+ from https://www.python.org/downloads/
  echo   and keep "tcl/tk and IDLE" ticked during install.
  echo.
  echo   If Python is already installed in a custom location, edit this
  echo   file and set PYW to the full path of pythonw.exe.
  echo.
  pause
  exit /b 1
)

start "" "%PYW%" "%HERE%tela_cmd_gen.pyw"
exit /b 0

rem ------------------------------------------------------------
rem  :try  <path-to-pythonw.exe>
rem  Accepts the candidate only if its sibling python.exe can import tkinter.
rem ------------------------------------------------------------
:try
if defined PYW exit /b 0
if not exist "%~1" exit /b 0
set "PYEXE=%~dp1python.exe"
if not exist "%PYEXE%" exit /b 0
"%PYEXE%" -c "import tkinter" >nul 2>nul
if not errorlevel 1 set "PYW=%~1"
exit /b 0
