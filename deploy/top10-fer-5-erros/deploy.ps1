$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
$log = Join-Path $PSScriptRoot ('deploy-' + (Get-Date -Format 'yyyyMMdd-HHmmss') + '.log')
try { Start-Transcript -Path $log | Out-Null } catch {}
try {
    $Host.UI.RawUI.WindowTitle = 'TOP 10 - trocar HQ Laranja pelo 5 Erros (FER)'
    Write-Host '1/3 Montar o pacote com os 5 contadores (5 a 1).'
    Set-Location $PSScriptRoot
    $counters = Join-Path $PSScriptRoot '..\top10\backend\assets\top10\counters'
    $stage = Join-Path $PSScriptRoot 'dist\stage'
    Remove-Item $stage -Recurse -Force -ErrorAction SilentlyContinue
    New-Item -ItemType Directory -Force -Path (Join-Path $stage 'counters\fer_5_erros') | Out-Null
    $manifest = [ordered]@{}
    foreach ($rank in 1..5) {
        $name = 'fer_5_erros/' + $rank.ToString('00') + '.mp4'
        $source = Join-Path $counters $name
        if (-not (Test-Path $source)) { throw "Contador nao encontrado: $name" }
        Copy-Item $source (Join-Path $stage ('counters\' + $name))
        $manifest[$name] = (Get-FileHash -Algorithm SHA256 -Path $source).Hash.ToLower()
    }
    Copy-Item (Join-Path $PSScriptRoot 'install.py') $stage
    [System.IO.File]::WriteAllText((Join-Path $stage 'manifest.json'), ($manifest | ConvertTo-Json))
    $archive = Join-Path $PSScriptRoot 'dist\top10-fer-5-erros.tar.gz'
    & tar.exe -czf $archive -C $stage install.py manifest.json counters
    if ($LASTEXITCODE -ne 0) { throw 'Falha ao montar o pacote (tar). Nada foi enviado.' }

    Write-Host '2/3 Enviar o pacote. Digite a senha root quando o SSH pedir.'
    $ErrorActionPreference = 'Continue'
    & scp.exe -O -o ConnectTimeout=30 -o ServerAliveInterval=15 $archive 'root@2.25.172.207:/root/top10-fer-5-erros.tar.gz'
    $code = $LASTEXITCODE
    $ErrorActionPreference = 'Stop'
    if ($code -ne 0) { throw "Envio falhou (codigo $code). Nada aplicado." }

    Write-Host '3/3 Instalar o modelo novo (os antigos nao mudam). Digite a senha root novamente.'
    $ErrorActionPreference = 'Continue'
    $result = Join-Path ([Environment]::GetFolderPath('Desktop')) 'top10-resultado.txt'
    & ssh.exe -tt -o ConnectTimeout=30 -o ServerAliveInterval=15 root@2.25.172.207 'rm -rf /root/top10-fer-5-erros-install && mkdir -p /root/top10-fer-5-erros-install && tar -xzf /root/top10-fer-5-erros.tar.gz -C /root/top10-fer-5-erros-install && /root/ALLIANCE-DARK/backend/venv/bin/python /root/top10-fer-5-erros-install/install.py' | Tee-Object -FilePath $result
    $code = $LASTEXITCODE
    $ErrorActionPreference = 'Stop'
    if ($code -ne 0) { throw "Instalacao falhou (codigo $code). Veja o MOTIVO DA FALHA acima." }
    Write-Host 'TOP10_5_ERROS_DEPLOY=OK' -ForegroundColor Green
} catch { Write-Host ('ERRO: ' + $_.Exception.Message) -ForegroundColor Red }
finally {
    try { Stop-Transcript | Out-Null } catch {}
    Write-Host "LOG=$log"
    Read-Host 'Aperte ENTER para fechar'
}
