$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
$log = Join-Path $PSScriptRoot ('deploy-' + (Get-Date -Format 'yyyyMMdd-HHmmss') + '.log')
try { Start-Transcript -Path $log | Out-Null } catch {}
try {
    $Host.UI.RawUI.WindowTitle = 'Teleprompter - roteiros sincronizados e ChatGPT'
    Write-Host '1/3 Montar o pacote do Teleprompter (sem precisar de Python).'
    Set-Location $PSScriptRoot
    $files = @('routes/teleprompter.py', 'services/teleprompter_service.py', 'tests/test_teleprompter.py')
    $manifest = [ordered]@{}
    foreach ($file in $files) {
        $path = Join-Path $PSScriptRoot ('backend/' + $file)
        if (-not (Test-Path $path)) { throw "Arquivo do pacote nao encontrado: backend/$file" }
        $manifest[$file] = (Get-FileHash -Algorithm SHA256 -Path $path).Hash.ToLower()
    }
    [System.IO.File]::WriteAllText((Join-Path $PSScriptRoot 'manifest.json'), ($manifest | ConvertTo-Json))
    New-Item -ItemType Directory -Force -Path (Join-Path $PSScriptRoot 'dist') | Out-Null
    $archive = Join-Path $PSScriptRoot 'dist\teleprompter-backend.tar.gz'
    $entries = @('install.py', 'manifest.json') + ($files | ForEach-Object { 'backend/' + $_ })
    & tar.exe -czf $archive -C $PSScriptRoot @entries
    if ($LASTEXITCODE -ne 0) { throw 'Falha ao montar o pacote (tar). Nada foi enviado.' }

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
