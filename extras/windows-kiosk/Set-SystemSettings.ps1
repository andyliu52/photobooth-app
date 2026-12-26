<#
.SYNOPSIS
Applies or restores the Windows settings that need administrator rights.

.DESCRIPTION
Install-Kiosk.ps1 runs this with a Windows permission prompt. The values found before the first change are
kept in %ProgramData%\PhotoboothKiosk, so that -Restore brings them back.
#>
param([switch]$Restore)
$ErrorActionPreference = 'Stop'

$backupFile = Join-Path $env:ProgramData 'PhotoboothKiosk\system-settings.json'

$registry = @(
    # No Windows panels sliding in when a guest swipes from the edge of the touchscreen.
    @{ Path = 'HKLM:\SOFTWARE\Policies\Microsoft\Windows\EdgeUI'; Name = 'AllowEdgeSwipe'; Value = 0 }
    # No back, forward or refresh by swiping, and no translation popup in Microsoft Edge.
    @{ Path = 'HKLM:\SOFTWARE\Policies\Microsoft\Edge'; Name = 'KioskSwipeGesturesEnabled'; Value = 0 }
    @{ Path = 'HKLM:\SOFTWARE\Policies\Microsoft\Edge'; Name = 'TranslateEnabled'; Value = 0 }
)

# While plugged in: 0 means never, or off for USB selective suspend.
$power = @(
    @{ Name = 'screen off'; Group = '7516b95f-f776-4464-8c53-06167f40cc99'; Setting = '3c0bc021-c8a8-4e07-a973-6b14cbcb2b7e' }
    @{ Name = 'sleep'; Group = '238c9fa8-0aad-41ed-83f4-97be242c8f20'; Setting = '29f6c1db-86da-48c5-9fdb-f2b67b1f44da' }
    @{ Name = 'hibernate'; Group = '238c9fa8-0aad-41ed-83f4-97be242c8f20'; Setting = '9d7815a6-7ee4-497e-8888-515a05f02364' }
    @{ Name = 'USB selective suspend'; Group = '2a737441-1930-4402-8d77-b2bebba308a3'; Setting = '48e6b7a6-50f5-4782-a5d4-53bb8f07e226' }
)

function Get-RegistryValue($Item) {
    $key = Get-ItemProperty -LiteralPath $Item.Path -Name $Item.Name -ErrorAction SilentlyContinue
    if ($null -eq $key) { return $null }
    return $key.($Item.Name)
}

function Get-PowerValue($Item) {
    # The text is translated, but the last two hex numbers are always the plugged-in and the battery value.
    $numbers = [regex]::Matches((powercfg.exe /query SCHEME_CURRENT $Item.Group $Item.Setting | Out-String), '0x[0-9a-fA-F]{8}')
    if ($numbers.Count -lt 2) { return $null }
    return [Convert]::ToInt64($numbers[$numbers.Count - 2].Value, 16)
}

function Set-PowerValue($Item, $Value) {
    powercfg.exe /setacvalueindex SCHEME_CURRENT $Item.Group $Item.Setting $Value
    if ($LASTEXITCODE -ne 0) { Write-Warning "Could not change the power setting '$($Item.Name)'." }
}

if ($Restore) {
    if (-not (Test-Path -LiteralPath $backupFile)) { return }
    $backup = Get-Content -Raw -LiteralPath $backupFile | ConvertFrom-Json
    foreach ($item in $registry) {
        $old = $backup.Registry.($item.Name)
        if ($null -ne $old) {
            Set-ItemProperty -LiteralPath $item.Path -Name $item.Name -Value $old -Type DWord
        } else {
            Remove-ItemProperty -LiteralPath $item.Path -Name $item.Name -ErrorAction SilentlyContinue
        }
    }
    foreach ($item in $power) {
        $old = $backup.Power.($item.Name)
        if ($null -ne $old) { Set-PowerValue $item $old }
    }
    powercfg.exe /setactive SCHEME_CURRENT
    Remove-Item -LiteralPath $backupFile -Force
    return
}

if (-not (Test-Path -LiteralPath $backupFile)) {
    $backup = @{ Registry = @{}; Power = @{} }
    foreach ($item in $registry) { $backup.Registry[$item.Name] = Get-RegistryValue $item }
    foreach ($item in $power) { $backup.Power[$item.Name] = Get-PowerValue $item }
    $null = New-Item -ItemType Directory -Force -Path (Split-Path $backupFile)
    $backup | ConvertTo-Json | Set-Content -LiteralPath $backupFile -Encoding UTF8
}

foreach ($item in $registry) {
    if (-not (Test-Path -LiteralPath $item.Path)) { $null = New-Item -Force -Path $item.Path }
    Set-ItemProperty -LiteralPath $item.Path -Name $item.Name -Value $item.Value -Type DWord
}
foreach ($item in $power) {
    # Some PCs lack a setting, for example hibernate.
    if ($null -ne (Get-PowerValue $item)) { Set-PowerValue $item 0 }
}
powercfg.exe /setactive SCHEME_CURRENT
