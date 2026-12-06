$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
$log = Join-Path $PSScriptRoot ('deploy-' + (Get-Date -Format 'yyyyMMdd-HHmmss') + '.log')
try { Start-Transcript -Path $log | Out-Null } catch {}
try {
    $Host.UI.RawUI.WindowTitle = 'Forge Max 3.0 - cortes de cena corrigidos'
    Write-Host '1/3 Montar o pacote do Forge Max.'
    Set-Location $PSScriptRoot
    $files = @('services/forge_max/extractor_service.py', 'services/forge_max/scene_detector.py', 'tests/test_forge_max_scene_cuts.py')
    $manifest = [ordered]@{}
    foreach ($file in $files) {
        $path = Join-Path $PSScriptRoot ('backend/' + $file)
        if (-not (Test-Path $path)) { throw "Arquivo do pacote nao encontrado: backend/$file" }
        $manifest[$file] = (Get-FileHash -Algorithm SHA256 -Path $path).Hash.ToLower()
    }
    [System.IO.File]::WriteAllText((Join-Path $PSScriptRoot 'manifest.json'), ($manifest | ConvertTo-Json))
    New-Item -ItemType Directory -Force -Path (Join-Path $PSScriptRoot 'dist') | Out-Null
    $archive = Join-Path $PSScriptRoot 'dist\forge-max-scene-cuts.tar.gz'
    $entries = @('install.py', 'manifest.json', 'backend/reference/extractor_service.precision.py', 'backend/reference/scene_detector.precision.py') + ($files | ForEach-Object { 'backend/' + $_ })
    & tar.exe -czf $archive -C $PSScriptRoot @entries
    if ($LASTEXITCODE -ne 0) { throw 'Falha ao montar o pacote (tar). Nada foi enviado.' }

    Write-Host '2/3 Enviar o pacote. Digite a senha root quando o SSH pedir.'
    $ErrorActionPreference = 'Continue'
    & scp.exe -O -o ConnectTimeout=30 -o ServerAliveInterval=15 $archive 'root@2.25.172.207:/root/forge-max-scene-cuts.tar.gz'
    $code = $LASTEXITCODE
    $ErrorActionPreference = 'Stop'
    if ($code -ne 0) { throw "Envio falhou (codigo $code). Nada aplicado." }

    Write-Host '3/3 Conferir, testar na VPS, aplicar e reiniciar (com rollback automatico). Digite a senha root novamente.'
    $ErrorActionPreference = 'Continue'
    $remoteLog = Join-Path ([Environment]::GetFolderPath('Desktop')) 'forge-max-resultado.txt'
    & ssh.exe -tt -o ConnectTimeout=30 -o ServerAliveInterval=15 root@2.25.172.207 'rm -rf /root/forge-max-scene-cuts-install && mkdir -p /root/forge-max-scene-cuts-install && tar -xzf /root/forge-max-scene-cuts.tar.gz -C /root/forge-max-scene-cuts-install && /root/ALLIANCE-DARK/backend/venv/bin/python /root/forge-max-scene-cuts-install/install.py' | Tee-Object -FilePath $remoteLog
    $code = $LASTEXITCODE
    Write-Host "O resultado completo foi salvo na Area de Trabalho: forge-max-resultado.txt" -ForegroundColor Yellow
    $ErrorActionPreference = 'Stop'
    if ($code -ne 0) { throw "Aplicacao falhou (codigo $code). Verifique o erro e o ROLLBACK acima." }
    Write-Host 'FORGE_MAX_CENAS_DEPLOY=OK' -ForegroundColor Green
} catch { Write-Host ('ERRO: ' + $_.Exception.Message) -ForegroundColor Red }
finally {
    try { Stop-Transcript | Out-Null } catch {}
    Write-Host "LOG=$log"
    Read-Host 'Aperte ENTER para fechar'
}
