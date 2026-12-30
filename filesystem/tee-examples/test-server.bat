@echo off
rem Start a test server that asks every client for a certificate. Creates all test certificates.
rem usage: test-server.bat ADDRESS_OF_THIS_COMPUTER
rem HTTPS on port 8443. Needs OpenSSL 3 or newer, which is part of Git for Windows. For tests only.
setlocal
if "%~1"=="" (
    echo usage: test-server.bat ADDRESS_OF_THIS_COMPUTER
    exit /b 2
)
set "PATH=%ProgramW6432%\Git\usr\bin;%ProgramW6432%\Git\mingw64\bin;%ProgramFiles%\Git\usr\bin;%ProgramFiles%\Git\mingw64\bin;%PATH%"
openssl version >nul 2>&1
if errorlevel 1 (
    echo OpenSSL not found. Install Git for Windows from https://git-scm.com
    exit /b 1
)
if not exist certs mkdir certs
cd certs
if errorlevel 1 exit /b 1
if exist ca.key goto check
if exist ca.crt goto check
if exist device.crt goto check
if exist device.key goto check
goto generate
:check
for %%F in (ca.key ca.crt device.key device.crt) do if not exist %%F goto failed
:generate
set MSYS_NO_PATHCONV=1
set NEW=-newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes
set SIGNED=-x509 -CA ca.crt -CAkey ca.key -extensions usr_cert
if not exist ca.crt openssl req -x509 %NEW% -keyout ca.key -out ca.crt -days 3650 -subj "/CN=Test CA" -addext "keyUsage=critical,keyCertSign,cRLSign" 2>nul
if errorlevel 1 goto failed
if not exist device.crt openssl req %SIGNED% %NEW% -keyout device.key -out device.crt -days 365 -subj "/CN=device-01" -addext "extendedKeyUsage=clientAuth" 2>nul
if errorlevel 1 goto failed
openssl req %SIGNED% %NEW% -keyout server.key -out server.crt -days 365 -subj "/CN=test-server" -addext "extendedKeyUsage=serverAuth" -addext "subjectAltName=IP:%~1" 2>nul
if errorlevel 1 goto failed
openssl verify -CAfile ca.crt -purpose sslclient device.crt >nul 2>&1
if errorlevel 1 goto failed
openssl verify -CAfile ca.crt -purpose sslserver -verify_ip "%~1" server.crt >nul 2>&1
if errorlevel 1 goto failed
echo For the device:  certs\device.key  certs\device.crt  certs\ca.crt
echo HTTPS server:    https://%~1:8443/
echo Waiting for the device. Stop with Ctrl+C.
openssl s_server -accept "%~1:8443" -cert server.crt -key server.key -CAfile ca.crt -Verify 1 -verify_return_error -www
exit /b %errorlevel%
:failed
echo Cannot create certificates. Check the IP, OpenSSL 3 or newer, and certs folder.
exit /b 1
