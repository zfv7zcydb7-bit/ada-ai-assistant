@echo off
setlocal
rem Company PC launcher: avoids PowerShell execution-policy blocks.
set "ROOT=%~dp0.."
set "PY=%USERPROFILE%\Ada AI Assistant\.venv\Scripts\python.exe"
if not exist "%PY%" set "PY=%ROOT%\.venv\Scripts\python.exe"
if not exist "%PY%" (
  echo ERROR: Ada venv python missing
  exit /b 2
)
set "CA=%USERPROFILE%\Ada AI Assistant\certs\corp-bundle.pem"
if exist "%CA%" (
  set "NODE_EXTRA_CA_CERTS=%CA%"
  set "SSL_CERT_FILE=%CA%"
  set "REQUESTS_CA_BUNDLE=%CA%"
  set "CURL_CA_BUNDLE=%CA%"
)
set "PYTHONIOENCODING=utf-8"
set "PYTHONUNBUFFERED=1"
set "HF_HUB_DISABLE_XET=1"
set "HF_HUB_DISABLE_SYMLINKS_WARNING=1"
set "JARVIS_MODELS_DIR=%USERPROFILE%\Ada AI Assistant\models"
set "NVIDIA=%USERPROFILE%\Ada AI Assistant\.venv\Lib\site-packages\nvidia"
if exist "%NVIDIA%" (
  for /d %%D in ("%NVIDIA%\*") do (
    if exist "%%D\bin" set "PATH=%%D\bin;%PATH%"
  )
)
cd /d "%ROOT%"
start "Ada AI Assistant" "%PY%" -m jarvis.main %*
exit /b 0
