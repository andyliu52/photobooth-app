<#
.SYNOPSIS
Runs photobooth-app, shows it full screen in Microsoft Edge, and restarts either one if it closes.

.DESCRIPTION
Started at sign-in by the shortcut that Install-Kiosk.ps1 creates. Reads kiosk.json next to this script.
Runs until Stop-Kiosk.ps1 creates the file "stop" next to this script.
#>
$ErrorActionPreference = 'Stop'

$config = Get-Content -Raw -LiteralPath (Join-Path $PSScriptRoot 'kiosk.json') | ConvertFrom-Json
$stopFile = Join-Path $PSScriptRoot 'stop'
$logDir = Join-Path $PSScriptRoot 'log'
$logFile = Join-Path $logDir 'kiosk.log'
$appOut = Join-Path $logDir 'app-output.log'
$appErr = Join-Path $logDir 'app-errors.log'
$browserProfile = Join-Path $PSScriptRoot 'browser'
$url = "http://127.0.0.1:$($config.Port)/"

$startTimeoutSeconds = 300
$maxRestartDelaySeconds = 30

function Write-Log([string]$Message) {
    Add-Content -LiteralPath $logFile -Value ('{0:yyyy-MM-dd HH:mm:ss} {1}' -f (Get-Date), $Message)
}

function Test-Running($Process) {
    return ($null -ne $Process) -and (-not $Process.HasExited)
}

function Stop-Tree([int]$ProcessId) {
    # photobooth.exe and msedge.exe both start child processes, which have to go too.
    # Run through cmd, because Windows PowerShell turns redirected stderr of a native command into an exception.
    cmd.exe /c "taskkill /PID $ProcessId /T /F >nul 2>&1"
}

function Stop-Leftover {
    # Left behind if this script was killed instead of stopped. A leftover app would block the port.
    Get-CimInstance Win32_Process |
        Where-Object {
            ($_.ExecutablePath -eq $config.PhotoboothExe) -or
            ($_.Name -eq 'msedge.exe' -and $_.CommandLine -like "*$browserProfile*")
        } |
        ForEach-Object { Stop-Tree $_.ProcessId }
}

function Start-App {
    foreach ($file in $appOut, $appErr) {
        if (Test-Path -LiteralPath $file) { Move-Item -LiteralPath $file -Destination "$file.previous" -Force }
    }
    Write-Log "starting $($config.PhotoboothExe)"
    $process = Start-Process -FilePath $config.PhotoboothExe -ArgumentList "--host $($config.ListenHost) --port $($config.Port)" `
        -WorkingDirectory $config.DataDir -RedirectStandardOutput $appOut -RedirectStandardError $appErr -NoNewWindow -PassThru
    $null = $process.Handle # without this, ExitCode stays empty
    return $process
}

function Wait-AppReady($Process) {
    $deadline = (Get-Date).AddSeconds($startTimeoutSeconds)
    while ((Get-Date) -lt $deadline) {
        if ((Test-Path -LiteralPath $stopFile) -or -not (Test-Running $Process)) { return $false }
        try {
            $null = Invoke-WebRequest -Uri $url -UseBasicParsing -TimeoutSec 5
            return (Test-Running $Process)
        } catch {
            Start-Sleep -Seconds 1
        }
    }
    return $false
}

function Start-Browser {
    Write-Log 'opening the full-screen browser'
    # The separate profile matters: if Edge is already running with the normal profile, it ignores --kiosk.
    $arguments = @(
        "--kiosk $url"
        '--edge-kiosk-type=fullscreen'
        '--kiosk-idle-timeout-minutes=0'
        "--user-data-dir=`"$browserProfile`""
        '--no-first-run'
        '--disable-pinch'
        '--overscroll-history-navigation=0'
    ) -join ' '
    return Start-Process -FilePath $config.EdgeExe -ArgumentList $arguments -PassThru
}

$null = New-Item -ItemType Directory -Force -Path $logDir, $config.DataDir
if ((Test-Path -LiteralPath $logFile) -and (Get-Item -LiteralPath $logFile).Length -gt 1MB) {
    Move-Item -LiteralPath $logFile -Destination "$logFile.previous" -Force
}

$mutex = New-Object System.Threading.Mutex($false, 'Local\PhotoboothKiosk')
try {
    $isOnlyInstance = $mutex.WaitOne(0)
} catch [System.Threading.AbandonedMutexException] {
    $isOnlyInstance = $true
}
if (-not $isOnlyInstance) {
    Write-Log 'already running, nothing to do'
    exit 0
}

$env:PYTHONUTF8 = '1' # the app prints emojis, which fail in a redirected output otherwise
$app = $null
$browser = $null
$restartDelay = 2

try {
    Remove-Item -LiteralPath $stopFile -Force -ErrorAction SilentlyContinue
    Stop-Leftover

    while (-not (Test-Path -LiteralPath $stopFile)) {
        try {
            if (-not (Test-Running $app)) {
                $startedAt = Get-Date
                $app = Start-App
                if (Wait-AppReady $app) {
                    Write-Log ('app is ready after {0:n0}s' -f ((Get-Date) - $startedAt).TotalSeconds)
                    # After a crash the old page stays up to cover the desktop until here. Reopen it to get a fresh one.
                    if (Test-Running $browser) { Stop-Tree $browser.Id }
                    $browser = Start-Browser
                } elseif (Test-Running $app) {
                    if (-not (Test-Path -LiteralPath $stopFile)) { Write-Log 'app did not answer in time' }
                    Stop-Tree $app.Id
                    $null = $app.WaitForExit(10000)
                }
            } elseif (-not (Test-Running $browser)) {
                Write-Log 'browser was closed'
                $browser = Start-Browser
            }
        } catch {
            Write-Log "error: $_"
            Start-Sleep -Seconds 5
        }

        Start-Sleep -Seconds 1

        if (($null -ne $app) -and $app.HasExited -and -not (Test-Path -LiteralPath $stopFile)) {
            if (((Get-Date) - $startedAt).TotalSeconds -gt 120) { $restartDelay = 2 }
            Write-Log "app exited with code $($app.ExitCode), restarting in ${restartDelay}s"
            Start-Sleep -Seconds $restartDelay
            $restartDelay = [Math]::Min($restartDelay * 2, $maxRestartDelaySeconds)
        }
    }
    Write-Log 'stop requested'
} finally {
    if (Test-Running $browser) { Stop-Tree $browser.Id }
    if (Test-Running $app) { Stop-Tree $app.Id }
    Remove-Item -LiteralPath $stopFile -Force -ErrorAction SilentlyContinue
    $mutex.ReleaseMutex()
    Write-Log 'stopped'
}
