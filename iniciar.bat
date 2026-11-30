@echo off
setlocal
cd /d "%~dp0"

where py >nul 2>nul
if %errorlevel%==0 (
  start "MindFinance - servidor" cmd /k "cd /d ""%~dp0"" && py -3 app.py"
) else (
  start "MindFinance - servidor" cmd /k "cd /d ""%~dp0"" && python app.py"
)

rem Espera o servidor responder (ate 30 segundos) antes de abrir o navegador.
rem Usamos 127.0.0.1 em vez de localhost porque em alguns Windows "localhost"
rem aponta primeiro para o IPv6 (::1), e o servidor escuta so no IPv4.
echo Iniciando o MindFinance...
set /a tentativas=0
:esperar
curl -s -o nul http://127.0.0.1:8000/ && goto abrir
set /a tentativas+=1
if %tentativas% geq 30 (
  echo O servidor nao respondeu. Veja a mensagem de erro na janela "MindFinance - servidor".
  pause
  exit /b 1
)
timeout /t 1 /nobreak >nul
goto esperar

:abrir
start "" "http://127.0.0.1:8000"
