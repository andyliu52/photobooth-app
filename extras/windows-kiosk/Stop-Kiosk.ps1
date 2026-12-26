<#
.SYNOPSIS
Closes the photobooth and returns to the Windows desktop.
#>
$ErrorActionPreference = 'Stop'

$stopFile = Join-Path $PSScriptRoot 'stop'
$mutex = New-Object System.Threading.Mutex($false, 'Local\PhotoboothKiosk')

# Start-Kiosk.ps1 holds the mutex while it runs. It reacts to the stop file and then releases the mutex.
$null = New-Item -ItemType File -Force -Path $stopFile
try {
    $stopped = $mutex.WaitOne(60000)
} catch [System.Threading.AbandonedMutexException] {
    $stopped = $true
}
Remove-Item -LiteralPath $stopFile -Force -ErrorAction SilentlyContinue
if (-not $stopped) { throw 'The photobooth did not stop within 60 seconds. Restart Windows.' }
$mutex.ReleaseMutex()
