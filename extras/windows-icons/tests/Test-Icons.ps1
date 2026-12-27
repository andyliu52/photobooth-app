<#
.SYNOPSIS
Adds the desktop icons, opens the real app with them, and checks that it stops properly. For a throwaway Windows machine.
#>
$ErrorActionPreference = 'Stop'

$repo = (Resolve-Path (Join-Path $PSScriptRoot '..\..\..')).Path
$desktop = [Environment]::GetFolderPath('Desktop')

function Test-App {
    try { return (Invoke-WebRequest -Uri 'http://127.0.0.1:8000/' -UseBasicParsing -TimeoutSec 3).StatusCode -eq 200 } catch { return $false }
}
function Assert-Soon([string]$What, [scriptblock]$Condition, [int]$Seconds = 60) {
    $deadline = (Get-Date).AddSeconds($Seconds)
    while (-not (& $Condition)) {
        if ((Get-Date) -gt $deadline) {
            Get-ChildItem "$repo\log" -ErrorAction SilentlyContinue | ForEach-Object { Get-Content $_.FullName -Tail 40 }
            throw "FAILED: $What"
        }
        Start-Sleep -Seconds 1
    }
    Write-Host "ok: $What"
}
function Get-Listener { @(Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue) }

cmd.exe /c "`"$repo\extras\windows-icons\Add desktop icons.cmd`" < nul"
Assert-Soon 'icons are on the desktop' { (Test-Path "$desktop\Photobooth.lnk") -and (Test-Path "$desktop\Stop Photobooth.lnk") } 1

foreach ($round in 1, 2) {
    Invoke-Item "$desktop\Photobooth.lnk"
    Assert-Soon "round ${round}: app answers" { Test-App } 120
    Assert-Soon "round ${round}: Edge opened the page" { Get-CimInstance Win32_Process -Filter "Name='msedge.exe'" | Where-Object CommandLine -like '*--app=http://127.0.0.1:8000/*' }
    Assert-Soon "round ${round}: Edge is connected to the app" { Get-NetTCPConnection -RemotePort 8000 -State Established -ErrorAction SilentlyContinue }

    Assert-Soon "round ${round}: the booth has its own window" { Get-Process msedge | Where-Object MainWindowTitle -like '*Photobooth*' }

    $listener = (Get-Listener).OwningProcess
    Invoke-Item "$desktop\Photobooth.lnk"
    Start-Sleep -Seconds 5
    Assert-Soon "round ${round}: a second double-click does not start a second app" {
        (Get-Listener).OwningProcess -eq $listener -and @(Get-Process photobooth).Count -eq 1
    } 1

    Invoke-Item "$desktop\Stop Photobooth.lnk"
    Assert-Soon "round ${round}: app is stopped" { -not (Get-Process photobooth -ErrorAction SilentlyContinue) -and -not (Get-Listener) }
    $log = Get-ChildItem "$repo\log" | ForEach-Object { Get-Content $_.FullName }
    Assert-Soon "round ${round}: app shut down properly" { @($log -match 'shutting down app via signal handler').Count -ge $round } 1
}
