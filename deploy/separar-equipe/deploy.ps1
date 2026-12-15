$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
$log = Join-Path $PSScriptRoot ('deploy-' + (Get-Date -Format 'yyyyMMdd-HHmmss') + '.log')
try { Start-Transcript -Path $log | Out-Null } catch {}
try {
    $Host.UI.RawUI.WindowTitle = 'HUB - separar Forge Max e TOP 10 por pessoa da equipe'
    Write-Host '1/3 Montar o pacote.'
    Set-Location $PSScriptRoot
    $files = @('services/forge_max/extractor_service.py', 'services/top10_service.py', 'services/top10_forge_max_bridge.py', 'tests/test_forge_max_scene_cuts.py', 'services/member_storage.py', 'tests/test_member_storage.py')
    $hashes = [ordered]@{}
    foreach ($file in $files) {
        $path = Join-Path $PSScriptRoot ('backend/' + $file)
        if (-not (Test-Path $path)) { throw "Arquivo do pacote nao encontrado: backend/$file" }
        $hashes[$file] = (Get-FileHash -Algorithm SHA256 -Path $path).Hash.ToLower()
    }
    $baseline = Get-Content -Raw (Join-Path $PSScriptRoot 'baseline-sha256.json') | ConvertFrom-Json
    $manifest = [ordered]@{ files = $hashes; baseline = $baseline }
    [System.IO.File]::WriteAllText((Join-Path $PSScriptRoot 'manifest.json'), ($manifest | ConvertTo-Json -Depth 4))
    New-Item -ItemType Directory -Force -Path (Join-Path $PSScriptRoot 'dist') | Out-Null
    $archive = Join-Path $PSScriptRoot 'dist\separar-equipe.tar.gz'
    $entries = @('install.py', 'manifest.json') + ($files | ForEach-Object { 'backend/' + $_ })
    & tar.exe -czf $archive -C $PSScriptRoot @entries
    if ($LASTEXITCODE -ne 0) { throw 'Falha ao montar o pacote (tar). Nada foi enviado.' }

    Write-Host '2/3 Enviar o pacote. Digite a senha root quando o SSH pedir.'
    $ErrorActionPreference = 'Continue'
    & scp.exe -O -o ConnectTimeout=30 -o ServerAliveInterval=15 $archive 'root@2.25.172.207:/root/separar-equipe.tar.gz'
    $code = $LASTEXITCODE
    $ErrorActionPreference = 'Stop'
    if ($code -ne 0) { throw "Envio falhou (codigo $code). Nada aplicado." }

    Write-Host '3/3 Instalar (vai perguntar qual e-mail e o SEU). Digite a senha root novamente.'
    $ErrorActionPreference = 'Continue'
    $result = Join-Path ([Environment]::GetFolderPath('Desktop')) 'separar-equipe-resultado.txt'
    & ssh.exe -tt -o ConnectTimeout=30 -o ServerAliveInterval=15 root@2.25.172.207 'rm -rf /root/separar-equipe-install && mkdir -p /root/separar-equipe-install && tar -xzf /root/separar-equipe.tar.gz -C /root/separar-equipe-install && /root/ALLIANCE-DARK/backend/venv/bin/python -u /root/separar-equipe-install/install.py' | Tee-Object -FilePath $result
    $code = $LASTEXITCODE
    $ErrorActionPreference = 'Stop'
    if ($code -ne 0) { throw "Instalacao falhou (codigo $code). Veja o MOTIVO DA FALHA acima." }
    Write-Host 'SEPARAR_EQUIPE_DEPLOY=OK' -ForegroundColor Green
} catch { Write-Host ('ERRO: ' + $_.Exception.Message) -ForegroundColor Red }
finally {
    try { Stop-Transcript | Out-Null } catch {}
    Write-Host "LOG=$log"
    Read-Host 'Aperte ENTER para fechar'
}
