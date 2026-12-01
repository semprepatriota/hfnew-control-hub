@echo off
title Teleprompter - instalar no servidor
echo Instalando o pacote do Teleprompter no servidor...
echo.
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0deploy.ps1"
echo.
echo Fim. Se apareceu ERRO acima, tire um print desta janela.
pause
