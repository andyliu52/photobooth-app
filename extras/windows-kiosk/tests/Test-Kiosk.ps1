<#
.SYNOPSIS
Installs the kiosk with the real app and Microsoft Edge, breaks it, and checks that it recovers and uninstalls.

.DESCRIPTION
For a throwaway Windows machine such as a CI runner: it changes settings of the signed-in user and of Windows.
#>
param([string]$ScreenshotPath)
$ErrorActionPreference = 'Stop'

$kit = Split-Path $PSScriptRoot
$installDir = Join-Path $env:LOCALAPPDATA 'PhotoboothKiosk'
$dataDir = Join-Path $env:TEMP 'photobooth data' # with a space on purpose
$startup = Join-Path ([Environment]::GetFolderPath('Startup')) 'Photobooth.lnk'
$desktop = [Environment]::GetFolderPath('Desktop')
$url = 'http://127.0.0.1:8000/'

function Test-App {
    try { return (Invoke-WebRequest -Uri $url -UseBasicParsing -TimeoutSec 3).StatusCode -eq 200 } catch { return $false }
}
function Get-KioskBrowser {
    # The main process only. Its child processes have a --type argument.
    Get-CimInstance Win32_Process -Filter "Name='msedge.exe'" |
        Where-Object { $_.CommandLine -like '*--kiosk*' -and $_.CommandLine -notlike '*--type=*' }
}
function Get-AppProcess { Get-Process photobooth -ErrorAction SilentlyContinue }
function Assert-Soon([string]$What, [scriptblock]$Condition, [int]$Seconds = 90) {
    $deadline = (Get-Date).AddSeconds($Seconds)
    while (-not (& $Condition)) {
        if ((Get-Date) -gt $deadline) { throw "FAILED: $What" }
        Start-Sleep -Seconds 1
    }
    Write-Host "ok: $What"
}
function Get-SwipePolicy {
    (Get-ItemProperty 'HKLM:\SOFTWARE\Policies\Microsoft\Windows\EdgeUI' -Name AllowEdgeSwipe -ErrorAction SilentlyContinue).AllowEdgeSwipe
}

$swipeBefore = Get-SwipePolicy
try {
    & "$kit\Install-Kiosk.ps1" -DataDir $dataDir
    Assert-Soon 'app answers' { Test-App } 180
    Assert-Soon 'browser is open in kiosk mode' { Get-KioskBrowser }
    Assert-Soon 'sign-in shortcut exists' { Test-Path $startup } 1
    Assert-Soon 'data is in the chosen folder' { Test-Path (Join-Path $dataDir 'config') } 1
    Assert-Soon 'edge swipe is off' { (Get-SwipePolicy) -eq 0 } 1
    Assert-Soon 'app listens on this PC only' {
        @(Get-NetTCPConnection -LocalPort 8000 -State Listen | Where-Object LocalAddress -ne '127.0.0.1').Count -eq 0
    } 1

    if ($ScreenshotPath) {
        Start-Sleep -Seconds 10
        try {
            Add-Type -AssemblyName System.Windows.Forms, System.Drawing
            $bounds = [System.Windows.Forms.Screen]::PrimaryScreen.Bounds
            $bitmap = New-Object System.Drawing.Bitmap $bounds.Width, $bounds.Height
            [System.Drawing.Graphics]::FromImage($bitmap).CopyFromScreen($bounds.Location, [System.Drawing.Point]::Empty, $bounds.Size)
            $bitmap.Save($ScreenshotPath)
        } catch { Write-Warning "no screenshot: $_" }
    }

    $old = (Get-KioskBrowser).ProcessId
    Stop-Process -Id $old -Force
    Assert-Soon 'browser reopens after it was closed' { $new = Get-KioskBrowser; $new -and $new.ProcessId -ne $old }

    $oldBrowser = (Get-KioskBrowser).ProcessId
    cmd.exe /c "taskkill /IM photobooth.exe /T /F >nul 2>&1"
    Assert-Soon 'app is down after it was killed' { -not (Test-App) } 10
    Assert-Soon 'app restarts after a crash' { Test-App }
    Assert-Soon 'browser is reloaded after a crash' { $new = Get-KioskBrowser; $new -and $new.ProcessId -ne $oldBrowser }

    Invoke-Item (Join-Path $desktop 'Stop Photobooth.lnk')
    Assert-Soon 'stop closes everything' { -not (Test-App) -and -not (Get-KioskBrowser) -and -not (Get-AppProcess) }

    Invoke-Item $startup
    Assert-Soon 'the sign-in shortcut starts everything' { (Test-App) -and (Get-KioskBrowser) } 120

    & "$kit\Install-Kiosk.ps1" -Uninstall
    Assert-Soon 'uninstall stops everything' { -not (Test-App) -and -not (Get-KioskBrowser) } 10
    Assert-Soon 'uninstall removes the shortcuts' { -not (Test-Path $startup) -and -not (Test-Path "$desktop\*Photobooth.lnk") } 1
    Assert-Soon 'uninstall removes its folder' { -not (Test-Path $installDir) } 1
    Assert-Soon 'uninstall restores the edge swipe setting' { (Get-SwipePolicy) -eq $swipeBefore } 1
    Assert-Soon 'uninstall keeps the data' { Test-Path (Join-Path $dataDir 'config') } 1
} finally {
    Get-ChildItem (Join-Path $installDir 'log') -ErrorAction SilentlyContinue | ForEach-Object {
        Write-Host "--- $($_.Name)"
        Get-Content $_.FullName -Tail 60
    }
}
