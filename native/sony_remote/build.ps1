<#
.SYNOPSIS
Builds the helper for the camera backend "Sony (USB)" using your copy of Sony's Camera Remote SDK.

.EXAMPLE
powershell -ExecutionPolicy Bypass -File build.ps1 -Sdk "$HOME\Downloads\CrSDK_v2.02.00_Win64.zip"
#>
param(
    # The SDK downloaded from Sony, either the zip file or the unpacked folder.
    [Parameter(Mandatory = $true)][string]$Sdk,
    # Where to put the helper together with the SDK's runtime files.
    [string]$InstallDir = (Join-Path $env:LOCALAPPDATA "photobooth-sony")
)

$ErrorActionPreference = "Stop"
$work = Join-Path ([System.IO.Path]::GetTempPath()) ("photobooth-sony-" + [guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Path $work | Out-Null

try {
    $Sdk = (Resolve-Path -LiteralPath $Sdk).Path
    $root = $Sdk
    if (Test-Path -LiteralPath $Sdk -PathType Leaf) {
        $root = Join-Path $work "sdk"
        Expand-Archive -LiteralPath $Sdk -DestinationPath $root
    }

    $header = Get-ChildItem -LiteralPath $root -Recurse -File -Filter "CameraRemote_SDK.h" | Select-Object -First 1
    if (-not $header) {
        # the sample application including the SDK is another zip inside of the download
        $inner = Get-ChildItem -LiteralPath $root -Recurse -File -Filter "RemoteCli*.zip" | Select-Object -First 1
        if ($inner) {
            $root = Join-Path $work "remotecli"
            Expand-Archive -LiteralPath $inner.FullName -DestinationPath $root
            $header = Get-ChildItem -LiteralPath $root -Recurse -File -Filter "CameraRemote_SDK.h" | Select-Object -First 1
        }
    }
    $lib = Get-ChildItem -LiteralPath $root -Recurse -File -Filter "Cr_Core.lib" | Select-Object -First 1
    if (-not $header -or -not $lib) {
        throw "CameraRemote_SDK.h or Cr_Core.lib not found in '$Sdk'. Is it the Windows version of the Camera Remote SDK?"
    }

    $cmake = (Get-Command cmake -ErrorAction SilentlyContinue).Source
    if (-not $cmake) {
        # the Visual Studio Build Tools include CMake, but do not add it to the PATH
        $vswhere = Join-Path ${env:ProgramFiles(x86)} "Microsoft Visual Studio\Installer\vswhere.exe"
        if (Test-Path -LiteralPath $vswhere) {
            $cmake = & $vswhere -latest -products * -find "Common7\IDE\CommonExtensions\Microsoft\CMake\CMake\bin\cmake.exe" | Select-Object -First 1
        }
    }
    if (-not $cmake) { throw "CMake not found, install the Visual Studio Build Tools first, see README.md" }

    $build = Join-Path $work "build"
    & $cmake -S $PSScriptRoot -B $build -A x64 "-DSONY_SDK_INCLUDE_DIR=$($header.DirectoryName)" "-DSONY_SDK_LIB_DIR=$($lib.DirectoryName)"
    if ($LASTEXITCODE -ne 0) { throw "configuring the build failed" }
    & $cmake --build $build --config Release
    if ($LASTEXITCODE -ne 0) { throw "the build failed" }

    # The SDK expects its DLLs and the folder CrAdapter next to the program.
    $dll = Get-ChildItem -LiteralPath $root -Recurse -File -Filter "Cr_Core.dll" | Select-Object -First 1
    if (-not $dll) { throw "Cr_Core.dll not found in '$Sdk'" }
    New-Item -ItemType Directory -Force -Path $InstallDir | Out-Null
    Copy-Item -Path (Join-Path $dll.DirectoryName "*.dll") -Destination $InstallDir -Force
    Copy-Item -LiteralPath (Join-Path $dll.DirectoryName "CrAdapter") -Destination $InstallDir -Recurse -Force
    Copy-Item -LiteralPath (Join-Path $build "Release\sony_remote_helper.exe") -Destination $InstallDir -Force

    Write-Host ""
    Write-Host "Done. The helper was installed to:"
    Write-Host "  $(Join-Path $InstallDir 'sony_remote_helper.exe')"
}
finally {
    # only the temporary folder created above
    Remove-Item -LiteralPath $work -Recurse -Force -ErrorAction SilentlyContinue
}
