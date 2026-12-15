$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
try {
    $Host.UI.RawUI.WindowTitle = 'HUB - diagnostico (somente leitura)'
    Write-Host 'Diagnostico SOMENTE LEITURA: nada sera alterado no servidor.' -ForegroundColor Cyan
    Write-Host 'Digite a senha root quando o SSH pedir (uma vez).'
    $script = [IO.File]::ReadAllText((Join-Path $PSScriptRoot 'collect.py'))
    $ErrorActionPreference = 'Continue'
    $output = $script | & ssh.exe -o ConnectTimeout=30 -o ServerAliveInterval=15 root@2.25.172.207 '/root/ALLIANCE-DARK/backend/venv/bin/python -'
    $code = $LASTEXITCODE
    $ErrorActionPreference = 'Stop'
    if ($code -ne 0) { throw "O diagnostico falhou (codigo $code)." }
    $text = ($output -join "`n")
    $start = $text.IndexOf('DIAGNOSTICO_INICIO'); $end = $text.IndexOf('DIAGNOSTICO_FIM')
    if ($start -lt 0 -or $end -lt 0) { throw 'O servidor nao devolveu o diagnostico completo.' }
    $data = $text.Substring($start + 18, $end - $start - 18).Trim()
    $target = Join-Path ([Environment]::GetFolderPath('Desktop')) 'hfnew-diagnostico-login.zip'
    [IO.File]::WriteAllBytes($target, [Convert]::FromBase64String($data))
    Write-Host "PRONTO: $target" -ForegroundColor Green
    Write-Host 'Anexe esse arquivo no chat do Claude.' -ForegroundColor Green
    explorer.exe "/select,$target"
} catch { Write-Host ('ERRO: ' + $_.Exception.Message) -ForegroundColor Red }
finally { Read-Host 'Aperte ENTER para fechar' }
