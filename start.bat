@echo off
REM Ali begin: Script setup: local variables, and the script's own folder as the compose folder
setlocal EnableExtensions DisableDelayedExpansion
cd /d "%~dp0"
REM Ali end: Script setup
echo ========================================================
echo  Thinx - Human Trafficking Research Platform
echo  (Data Science in Practice - Leiden University)
echo ========================================================
echo.
echo  Documentation:
echo   - Quick Start: QUICK_START.md
echo   - Main Docs: README.md
echo   - All Docs: docs/README.md
echo   - Mock Data: Mock data/ folder
echo.
echo ========================================================
echo.

echo Checking Docker...
docker --version >nul 2>&1
if errorlevel 1 (
    echo ERROR: Docker is not installed or not running.
    echo Please install Docker Desktop and try again.
    pause
    exit /b 1
)

REM Ali begin: Engine, compose and .env checks: daemon running, compose plugin present, .env complete
docker info >nul 2>&1
if errorlevel 1 (
    echo ERROR: Docker Desktop is not running.
    echo Start it, wait for "Engine running", and try again.
    pause
    exit /b 1
)
docker compose version >nul 2>&1
if errorlevel 1 (
    echo ERROR: The Docker Compose plugin is not available. Update Docker Desktop.
    pause
    exit /b 1
)
if not exist ".env" (
    echo ERROR: .env is missing. Copy .env.example to .env and set SECRET_KEY,
    echo CONNECTION_ENCRYPTION_KEY and AGRAPH_SUPER_PASSWORD before starting
    echo ^(step 5 of thinx_deployment_Windows.md^).
    pause
    exit /b 1
)

REM Every service sits behind a compose profile: argument, environment, .env, then full
set "PROFILE=%~1"
if not defined PROFILE set "PROFILE=%COMPOSE_PROFILES%"
if not defined PROFILE for /f "tokens=1,* delims==" %%A in ('findstr /b /c:"COMPOSE_PROFILES=" .env') do set "PROFILE=%%~B"
if not defined PROFILE set "PROFILE=full"

REM Required keys must be set and must not be the placeholders of .env.example
set "BADKEY="
setlocal EnableDelayedExpansion
for %%K in (SECRET_KEY CONNECTION_ENCRYPTION_KEY AGRAPH_SUPER_PASSWORD) do (
    set "VALUE="
    for /f "tokens=1,* delims==" %%A in ('findstr /b /c:"%%K=" .env') do set "VALUE=%%~B"
    if not defined BADKEY if not defined VALUE set "BADKEY=%%K"
    if not defined BADKEY if defined VALUE if /i "!VALUE:~0,11!"=="change-this" set "BADKEY=%%K"
)
endlocal & set "BADKEY=%BADKEY%"
if defined BADKEY (
    echo ERROR: %BADKEY% in .env is empty or still the placeholder of .env.example.
    echo Step 5 of thinx_deployment_Windows.md generates it.
    pause
    exit /b 1
)
REM Ali end: Engine, compose and .env checks

echo Docker is ready!
echo.
REM Ali begin: Start and addresses: profile passed through COMPOSE_PROFILES, address read from Caddy's published port
echo Starting services with profile %PROFILE% (this may take a few minutes on first run)...
echo.

set "COMPOSE_PROFILES=%PROFILE%"
docker compose up --build -d
if errorlevel 1 (
    echo.
    echo ERROR: docker compose failed. See the messages above, or: docker compose logs --tail=50
    pause
    exit /b 1
)

set "DOMAIN="
for /f "tokens=1,* delims==" %%A in ('findstr /b /c:"THINX_DOMAIN=" .env') do set "DOMAIN=%%~B"
if not defined DOMAIN set "DOMAIN=localhost"
set "URL=https://%DOMAIN%"
set "PORT="
for /f "tokens=2 delims=:" %%P in ('docker compose port caddy 443 2^>nul') do set "PORT=%%P"
if defined PORT if not "%PORT%"=="443" set "URL=%URL%:%PORT%"

echo.
echo Interface:  %URL%
echo API:        %URL%/api/health
echo Database and AI are reachable only inside Docker.
echo The browser warns about the certificate until Caddy's local CA is trusted
echo (step 9 of thinx_deployment_Windows.md).
echo.
echo First run: open the interface and register. The first account becomes the administrator.
REM Ali end: Start and addresses

pause
