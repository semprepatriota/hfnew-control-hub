$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
$log = Join-Path $PSScriptRoot ('deploy-' + (Get-Date -Format 'yyyyMMdd-HHmmss') + '.log')
try { Start-Transcript -Path $log | Out-Null } catch {}
try {
    $Host.UI.RawUI.WindowTitle = 'Teleprompter - roteiros sincronizados e ChatGPT'
    Write-Host '1/3 Montar o pacote do Teleprompter.'
    $python = Get-Command python -ErrorAction SilentlyContinue
    if (-not $python) { $python = Get-Command py -ErrorAction SilentlyContinue }
    if (-not $python) { throw 'Python nao encontrado neste computador. Instale o Python 3 e tente de novo.' }
    & $python.Source (Join-Path $PSScriptRoot 'build_package.py')
    if ($LASTEXITCODE -ne 0) { throw 'Falha ao montar o pacote. Nada foi enviado.' }
    $archive = Join-Path $PSScriptRoot 'dist\teleprompter-backend.tar.gz'

    Write-Host '2/3 Enviar o pacote. Digite a senha root quando o SSH pedir.'
    $ErrorActionPreference = 'Continue'
    & scp.exe -O -o ConnectTimeout=30 -o ServerAliveInterval=15 $archive 'root@2.25.172.207:/root/teleprompter-backend.tar.gz'
    $code = $LASTEXITCODE
    $ErrorActionPreference = 'Stop'
    if ($code -ne 0) { throw "Envio falhou (codigo $code). Nada aplicado." }

    Write-Host '3/3 Testar, aplicar e reiniciar a API (com rollback automatico). Digite a senha root novamente.'
    $ErrorActionPreference = 'Continue'
    & ssh.exe -tt -o ConnectTimeout=30 -o ServerAliveInterval=15 root@2.25.172.207 'rm -rf /root/teleprompter-install && mkdir -p /root/teleprompter-install && tar -xzf /root/teleprompter-backend.tar.gz -C /root/teleprompter-install && /root/ALLIANCE-DARK/backend/venv/bin/python /root/teleprompter-install/install.py'
    $code = $LASTEXITCODE
    $ErrorActionPreference = 'Stop'
    if ($code -ne 0) { throw "Aplicacao falhou (codigo $code). Verifique o erro e o ROLLBACK acima." }
    Write-Host 'TELEPROMPTER_DEPLOY=OK' -ForegroundColor Green
} catch { Write-Host ('ERRO: ' + $_.Exception.Message) -ForegroundColor Red }
finally {
    try { Stop-Transcript | Out-Null } catch {}
    Write-Host "LOG=$log"
    Read-Host 'Aperte ENTER para fechar'
}
