<#
.SYNOPSIS
Makes this Windows user start photobooth-app full screen at sign-in.

.DESCRIPTION
Run it again at any time to change an option or, with -UpdateApp, to install the app from this folder again.

.PARAMETER DataDir
Folder for photos, settings and the database. Default: photobooth-data in your user folder.
.PARAMETER PhotoboothExe
Path to photobooth.exe, if the app is installed somewhere this script does not find it.
.PARAMETER Port
Port of the app.
.PARAMETER AllowNetwork
Let other devices in the network open the app, for example to use the admin page from a phone.
.PARAMETER UpdateApp
Install the app from this repository folder, even if it is already installed.
.PARAMETER SkipSystemSettings
Do not change the settings that need administrator rights.
.PARAMETER NoStart
Do not start the photobooth when done.
.PARAMETER Uninstall
Remove the kiosk and restore the Windows settings. The app and the data folder are kept.
#>
param(
    [string]$DataDir,
    [string]$PhotoboothExe,
    [ValidateRange(1, 65535)][int]$Port = 8000,
    [switch]$AllowNetwork,
    [switch]$UpdateApp,
    [switch]$SkipSystemSettings,
    [switch]$NoStart,
    [switch]$Uninstall
)
$ErrorActionPreference = 'Stop'

$installDir = Join-Path $env:LOCALAPPDATA 'PhotoboothKiosk'
$configFile = Join-Path $installDir 'kiosk.json'
$backupFile = Join-Path $installDir 'user-settings.json'
$startupLink = Join-Path ([Environment]::GetFolderPath('Startup')) 'Photobooth.lnk'
$startLink = Join-Path ([Environment]::GetFolderPath('Desktop')) 'Start Photobooth.lnk'
$stopLink = Join-Path ([Environment]::GetFolderPath('Desktop')) 'Stop Photobooth.lnk'

$userSettings = @(
    @{ Name = 'TouchGestureSetting'; Path = 'HKCU:\Control Panel\Desktop'; Value = 0; Type = 'DWord' } # three and four finger gestures
    @{ Name = 'ScreenSaveActive'; Path = 'HKCU:\Control Panel\Desktop'; Value = '0'; Type = 'String' }
    @{ Name = 'ToastEnabled'; Path = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\PushNotifications'; Value = 0; Type = 'DWord' }
    # The full-screen "Let's finish setting up your PC" page
    @{ Name = 'ScoobeSystemSettingEnabled'; Path = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\UserProfileEngagement'; Value = 0; Type = 'DWord' }
)

function Set-UserSetting {
    if (-not (Test-Path -LiteralPath $backupFile)) {
        $backup = @{}
        foreach ($item in $userSettings) {
            $key = Get-ItemProperty -LiteralPath $item.Path -Name $item.Name -ErrorAction SilentlyContinue
            $backup[$item.Name] = if ($null -ne $key) { $key.($item.Name) } else { $null }
        }
        $backup | ConvertTo-Json | Set-Content -LiteralPath $backupFile -Encoding UTF8
    }
    foreach ($item in $userSettings) {
        if (-not (Test-Path -LiteralPath $item.Path)) { $null = New-Item -Force -Path $item.Path }
        Set-ItemProperty -LiteralPath $item.Path -Name $item.Name -Value $item.Value -Type $item.Type
    }
}

function Restore-UserSetting {
    if (-not (Test-Path -LiteralPath $backupFile)) { return }
    $backup = Get-Content -Raw -LiteralPath $backupFile | ConvertFrom-Json
    foreach ($item in $userSettings) {
        $old = $backup.($item.Name)
        if ($null -ne $old) {
            Set-ItemProperty -LiteralPath $item.Path -Name $item.Name -Value $old -Type $item.Type
        } else {
            Remove-ItemProperty -LiteralPath $item.Path -Name $item.Name -ErrorAction SilentlyContinue
        }
    }
}

function Invoke-SystemSetting([switch]$Restore) {
    $script = Join-Path $PSScriptRoot 'Set-SystemSettings.ps1'
    $arguments = "-NoProfile -ExecutionPolicy Bypass -File `"$script`""
    if ($Restore) { $arguments += ' -Restore' }
    try {
        $process = Start-Process powershell.exe -ArgumentList $arguments -Verb RunAs -WindowStyle Hidden -Wait -PassThru
        if ($process.ExitCode -ne 0) { throw "exit code $($process.ExitCode)" }
    } catch {
        Write-Warning "The power and touch settings were not changed ($_). Run this again and choose Yes at the Windows prompt."
    }
}

function Find-Command([string]$Name, [string[]]$Folders) {
    $command = Get-Command $Name -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($command) { return $command.Source }
    foreach ($folder in $Folders) {
        $path = Join-Path $folder $Name
        if (Test-Path -LiteralPath $path) { return $path }
    }
    return $null
}

function Find-App {
    return Find-Command 'photobooth.exe' @((Join-Path $env:USERPROFILE '.local\bin'))
}

function Install-App {
    $repo = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
    if (-not (Test-Path -LiteralPath (Join-Path $repo 'pyproject.toml'))) {
        throw 'photobooth-app is not installed. Run this from the full repository folder, or pass -PhotoboothExe.'
    }
    $uvFolders = @((Join-Path $env:LOCALAPPDATA 'Microsoft\WinGet\Links'), (Join-Path $env:USERPROFILE '.local\bin'))
    $uv = Find-Command 'uv.exe' $uvFolders
    if (-not $uv) {
        Write-Host 'Installing uv, which installs Python and the app...'
        winget.exe install --id astral-sh.uv --exact --source winget --accept-source-agreements --accept-package-agreements | Out-Host
        $uv = Find-Command 'uv.exe' $uvFolders
        if (-not $uv) { throw 'uv could not be installed. Install it from https://docs.astral.sh/uv/ and run this again.' }
    }
    Write-Host 'Installing photobooth-app. This can take several minutes...'
    # 3.14 is the newest version that the project tests on Windows. --reinstall picks up changes with an unchanged version number.
    & $uv tool install --python 3.14 --reinstall $repo | Out-Host
    if ($LASTEXITCODE -ne 0) { throw 'photobooth-app could not be installed, see the messages above.' }
    return Join-Path (& $uv tool dir --bin) 'photobooth.exe'
}

function New-Shortcut([string]$Path, [string]$Script, [string]$Hotkey) {
    $shortcut = (New-Object -ComObject WScript.Shell).CreateShortcut($Path)
    # conhost --headless keeps the PowerShell window away. "-WindowStyle Hidden" alone leaves one in the taskbar with Windows Terminal.
    $shortcut.TargetPath = Join-Path $env:SystemRoot 'System32\conhost.exe'
    $shortcut.Arguments = "--headless powershell.exe -NoProfile -ExecutionPolicy Bypass -File `"$(Join-Path $installDir $Script)`""
    $shortcut.WorkingDirectory = $installDir
    if ($Hotkey) { $shortcut.Hotkey = $Hotkey }
    $shortcut.Save()
}

function Stop-RunningKiosk {
    $script = Join-Path $installDir 'Stop-Kiosk.ps1'
    if (Test-Path -LiteralPath $script) { & $script }
}

if ($Uninstall) {
    Stop-RunningKiosk
    foreach ($link in $startupLink, $startLink, $stopLink) { Remove-Item -LiteralPath $link -Force -ErrorAction SilentlyContinue }
    Restore-UserSetting
    if (-not $SkipSystemSettings) { Invoke-SystemSetting -Restore }
    # Windows can hold the browser files for a moment after the browser is closed.
    foreach ($attempt in 1..10) {
        if (-not (Test-Path -LiteralPath $installDir)) { break }
        Remove-Item -LiteralPath $installDir -Recurse -Force -ErrorAction SilentlyContinue
        Start-Sleep -Milliseconds 500
    }
    if (Test-Path -LiteralPath $installDir) { Write-Warning "Could not delete $installDir completely. You can delete it yourself." }
    Write-Host 'The kiosk is removed. The app and your photos are still there. Restart Windows to finish.'
    return
}

$previous = $null
if (Test-Path -LiteralPath $configFile) { $previous = Get-Content -Raw -LiteralPath $configFile | ConvertFrom-Json }

if (-not $DataDir) {
    $DataDir = if ($previous) { $previous.DataDir } else { Join-Path $env:USERPROFILE 'photobooth-data' }
}
$DataDir = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($DataDir)

$edge = @(${env:ProgramFiles(x86)}, $env:ProgramFiles) |
    Where-Object { $_ } |
    ForEach-Object { Join-Path $_ 'Microsoft\Edge\Application\msedge.exe' } |
    Where-Object { Test-Path -LiteralPath $_ } |
    Select-Object -First 1
if (-not $edge) { throw 'Microsoft Edge was not found.' }

Stop-RunningKiosk

if ($PhotoboothExe) {
    $PhotoboothExe = (Resolve-Path -LiteralPath $PhotoboothExe).Path
} elseif ($UpdateApp) {
    $PhotoboothExe = Install-App
} else {
    if ($previous -and (Test-Path -LiteralPath $previous.PhotoboothExe)) { $PhotoboothExe = $previous.PhotoboothExe }
    if (-not $PhotoboothExe) { $PhotoboothExe = Find-App }
    if (-not $PhotoboothExe) { $PhotoboothExe = Install-App }
}

$null = New-Item -ItemType Directory -Force -Path $installDir, $DataDir
foreach ($script in 'Start-Kiosk.ps1', 'Stop-Kiosk.ps1') {
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot $script) -Destination $installDir -Force
    Unblock-File -LiteralPath (Join-Path $installDir $script)
}
[ordered]@{
    PhotoboothExe = $PhotoboothExe
    EdgeExe       = $edge
    DataDir       = $DataDir
    ListenHost    = if ($AllowNetwork) { '0.0.0.0' } else { '127.0.0.1' }
    Port          = $Port
} | ConvertTo-Json | Set-Content -LiteralPath $configFile -Encoding UTF8

New-Shortcut $startupLink 'Start-Kiosk.ps1'
New-Shortcut $startLink 'Start-Kiosk.ps1'
New-Shortcut $stopLink 'Stop-Kiosk.ps1' 'CTRL+ALT+Q'

Set-UserSetting
if (-not $SkipSystemSettings) { Invoke-SystemSetting }

Write-Host ''
Write-Host "Done. App:    $PhotoboothExe"
Write-Host "      Photos: $DataDir"
Write-Host 'The photobooth starts at every sign-in. Press Ctrl+Alt+Q on a keyboard to stop it.'
if (-not $NoStart) { Invoke-Item -LiteralPath $startLink }
