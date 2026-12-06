@echo off
title Forge Max - corrigir cortes de cena
echo Instalando a correcao de cortes do Forge Max no servidor...
echo.
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0deploy.ps1"
echo.
echo Fim. Se apareceu ERRO acima, tire um print desta janela.
pause
