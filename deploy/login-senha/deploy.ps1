$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
$log = Join-Path $PSScriptRoot ('deploy-' + (Get-Date -Format 'yyyyMMdd-HHmmss') + '.log')
try { Start-Transcript -Path $log | Out-Null } catch {}
try {
    $Host.UI.RawUI.WindowTitle = 'HUB - login por e-mail e senha'
    Write-Host '1/3 Montar o pacote.'
    Set-Location $PSScriptRoot
    $files = @('services/password_store.py', 'routes/password_auth.py', 'tests/test_password_auth.py')
    $hashes = [ordered]@{}
    foreach ($file in $files) {
        $path = Join-Path $PSScriptRoot ('backend/' + $file)
        if (-not (Test-Path $path)) { throw "Arquivo do pacote nao encontrado: backend/$file" }
        $hashes[$file] = (Get-FileHash -Algorithm SHA256 -Path $path).Hash.ToLower()
    }
    $manifest = [ordered]@{ files = $hashes }
    [System.IO.File]::WriteAllText((Join-Path $PSScriptRoot 'manifest.json'), ($manifest | ConvertTo-Json -Depth 4))
    New-Item -ItemType Directory -Force -Path (Join-Path $PSScriptRoot 'dist') | Out-Null
    $archive = Join-Path $PSScriptRoot 'dist\login-senha.tar.gz'
    $entries = @('install.py', 'manifest.json') + ($files | ForEach-Object { 'backend/' + $_ })
    & tar.exe -czf $archive -C $PSScriptRoot @entries
    if ($LASTEXITCODE -ne 0) { throw 'Falha ao montar o pacote (tar). Nada foi enviado.' }

    Write-Host '2/3 Enviar o pacote. Digite a senha root quando o SSH pedir.'
    $ErrorActionPreference = 'Continue'
    & scp.exe -O -o ConnectTimeout=30 -o ServerAliveInterval=15 $archive 'root@2.25.172.207:/root/login-senha.tar.gz'
    $code = $LASTEXITCODE
    $ErrorActionPreference = 'Stop'
    if ($code -ne 0) { throw "Envio falhou (codigo $code). Nada aplicado." }

    Write-Host '3/3 Instalar (com backup e volta automatica). Digite a senha root novamente.'
    $ErrorActionPreference = 'Continue'
    $result = Join-Path ([Environment]::GetFolderPath('Desktop')) 'login-senha-resultado.txt'
    & ssh.exe -tt -o ConnectTimeout=30 -o ServerAliveInterval=15 root@2.25.172.207 'rm -rf /root/login-senha-install && mkdir -p /root/login-senha-install && tar -xzf /root/login-senha.tar.gz -C /root/login-senha-install && /root/ALLIANCE-DARK/backend/venv/bin/python -u /root/login-senha-install/install.py' | Tee-Object -FilePath $result
    $code = $LASTEXITCODE
    $ErrorActionPreference = 'Stop'
    if ($code -ne 0) { throw "Instalacao falhou (codigo $code). Veja o MOTIVO DA FALHA acima." }
    Write-Host 'LOGIN_SENHA_DEPLOY=OK' -ForegroundColor Green
} catch { Write-Host ('ERRO: ' + $_.Exception.Message) -ForegroundColor Red }
finally {
    try { Stop-Transcript | Out-Null } catch {}
    Write-Host "LOG=$log"
    Read-Host 'Aperte ENTER para fechar'
}
