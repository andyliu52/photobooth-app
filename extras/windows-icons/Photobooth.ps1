<#
.SYNOPSIS
Starts or stops photobooth-app from desktop icons on Windows.

.PARAMETER Action
Install: put the "Photobooth" and "Stop Photobooth" icons on the desktop.
Start: start the app if it is not running yet, then open it in a window of its own (Microsoft Edge in app mode).
Stop: close the app the way Ctrl+C does, so that it releases the camera.
.PARAMETER AppDir
Folder that contains .venv, config and media. Default: the repository this script is in.
#>
param(
    [Parameter(Mandatory)][ValidateSet('Install', 'Start', 'Stop')][string]$Action,
    [string]$AppDir,
    [int]$Port = 8000
)
$ErrorActionPreference = 'Stop'

# Windows PowerShell 5.1 does not know $PSScriptRoot yet in the default value of a parameter.
if (-not $AppDir) { $AppDir = Join-Path $PSScriptRoot '..\..' }
$AppDir = (Resolve-Path -LiteralPath $AppDir).Path.TrimEnd('\')
$appExe = Join-Path $AppDir '.venv\Scripts\photobooth.exe'
$installDir = Join-Path $env:LOCALAPPDATA 'Photobooth'
$pidFile = Join-Path $installDir 'app.pid'
$url = "http://127.0.0.1:$Port/"

function Show-Message([string]$Text) {
    $null = (New-Object -ComObject WScript.Shell).Popup($Text, 60, 'Photobooth', 48)
}

function Test-App {
    try {
        $null = Invoke-WebRequest -Uri $url -UseBasicParsing -TimeoutSec 5
        return $true
    } catch {
        return $false
    }
}

function Get-StartedApp {
    # The app that the icon started. Windows reuses process ids, so check the program too.
    if (-not (Test-Path -LiteralPath $pidFile)) { return $null }
    $process = Get-Process -Id ([int](Get-Content -LiteralPath $pidFile)) -ErrorAction SilentlyContinue
    if ($process -and $process.Path -eq $appExe) { return $process }
    return $null
}

function New-Icon([string]$Name, [string]$IconAction, [string]$Icon) {
    $shortcut = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path ([Environment]::GetFolderPath('Desktop')) "$Name.lnk"))
    # conhost --headless runs the script without showing a PowerShell window.
    $shortcut.TargetPath = Join-Path $env:SystemRoot 'System32\conhost.exe'
    $shortcut.Arguments = '--headless powershell.exe -NoProfile -ExecutionPolicy Bypass ' +
        "-File `"$installDir\Photobooth.ps1`" $IconAction -AppDir `"$AppDir`" -Port $Port"
    $shortcut.IconLocation = $Icon
    $shortcut.Save()
}

function Install-Icon {
    if (-not (Test-Path -LiteralPath $appExe)) { throw "$appExe was not found. Install the app first, or pass -AppDir." }
    # The icons use a copy, so that they keep working when the repository is on another branch.
    $null = New-Item -ItemType Directory -Force -Path $installDir
    Copy-Item -LiteralPath $PSCommandPath -Destination $installDir -Force
    Unblock-File -LiteralPath (Join-Path $installDir 'Photobooth.ps1')
    New-Icon 'Photobooth' 'Start' "$env:SystemRoot\System32\imageres.dll,41"
    New-Icon 'Stop Photobooth' 'Stop' "$env:SystemRoot\System32\imageres.dll,93"
    Write-Host 'Done. Double-click "Photobooth" on the desktop to open it.'
}

function Start-App {
    $mutex = New-Object System.Threading.Mutex($false, 'Local\PhotoboothStart')
    try {
        if (-not $mutex.WaitOne(0)) { return } # a second double-click while the app is starting
    } catch [System.Threading.AbandonedMutexException] {
        Write-Verbose 'an earlier start was interrupted'
    }

    if (-not (Test-App)) {
        $process = Get-StartedApp
        if (-not $process) {
            # In its own minimized window, which Stop needs to send Ctrl+C to. The working directory decides where photos and settings are.
            $process = Start-Process -FilePath $appExe -ArgumentList "--host 127.0.0.1 --port $Port" -WorkingDirectory $AppDir `
                -WindowStyle Minimized -PassThru
            Set-Content -LiteralPath $pidFile -Value $process.Id
        }
        $deadline = (Get-Date).AddMinutes(3)
        while (-not (Test-App)) {
            if ($process.HasExited -or (Get-Date) -gt $deadline) {
                Show-Message "The photobooth did not start. The newest file in $AppDir\log shows why."
                return
            }
            Start-Sleep -Milliseconds 500
        }
    }
    # App mode: a window of its own, without tabs and address bar.
    Start-Process 'msedge.exe' -ArgumentList "--app=$url"
}

function Stop-App {
    $process = Get-StartedApp
    if (-not $process) {
        if (Test-App) { Show-Message 'The photobooth was not started from the desktop icon. Close it where it was started.' }
        return
    }
    Add-Type -Namespace Photobooth -Name Console -MemberDefinition @'
[DllImport("kernel32.dll")] public static extern bool FreeConsole();
[DllImport("kernel32.dll")] public static extern bool AttachConsole(uint processId);
[DllImport("kernel32.dll")] public static extern bool SetConsoleCtrlHandler(IntPtr handler, bool add);
[DllImport("kernel32.dll")] public static extern bool GenerateConsoleCtrlEvent(uint ctrlEvent, uint processGroupId);
'@
    $null = [Photobooth.Console]::FreeConsole()
    $sent = [Photobooth.Console]::AttachConsole($process.Id)
    if ($sent) {
        $null = [Photobooth.Console]::SetConsoleCtrlHandler([IntPtr]::Zero, $true) # do not stop this script as well
        $sent = [Photobooth.Console]::GenerateConsoleCtrlEvent(0, 0)
    }
    if (-not $sent -or -not $process.WaitForExit(30000)) {
        Show-Message 'The photobooth did not close. Close its window in the taskbar.'
        return
    }
    Remove-Item -LiteralPath $pidFile -Force -ErrorAction SilentlyContinue
}

switch ($Action) {
    'Install' { Install-Icon }
    'Start' { Start-App }
    'Stop' { Stop-App }
}
