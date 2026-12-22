#Requires -Version 5.1
[CmdletBinding()]
param(
    [string]$SidecarExe = (Join-Path $PSScriptRoot '..\resources\python-sidecar\quantpilot-local-api\quantpilot-local-api.exe'),
    [string]$InstallerExe,
    [string]$ReportPath = (Join-Path $PSScriptRoot '..\release\windows-smoke-report.json')
)

$ErrorActionPreference = 'Stop'
$report = [ordered]@{
    self_check_ok = $false
    installer_unsigned = $null
    install_ok = $false
    exe_unsigned = $null
    exe_metadata_matches_build = $null
    sidecar_spawned = $false
    startup_ms = $null
    startup_complete_logged = $false
    orphan_exit_ms = $null
    orphan_count_after_3s = $null
    uninstall_ok = $false
    userdata_preserved_after_uninstall = $false
    exe_icon_extracted_ok = $false
    exe_icon_matches_build = $null
    exe_icon_diagnostic = 'Not inspected'
    logs = @{}
    errors = @()
    passed = $false
}

function Assert-DisposableInstall {
    # Even with /D, NSIS can uninstall a registered copy or close a running app.
    if ([Diagnostics.Process]::GetProcessesByName('QuantPilot AI').Length) {
        throw 'QuantPilot AI is already running. Use a clean Windows runner.'
    }
    foreach ($hive in 'HKCU:\Software', 'HKLM:\Software', 'HKLM:\Software\WOW6432Node') {
        $key = Join-Path $hive 'Microsoft\Windows\CurrentVersion\Uninstall'
        if (Test-Path -LiteralPath $key) {
            $existing = Get-ItemProperty -Path "$key\*" | Where-Object { $_.DisplayName -match '^QuantPilot AI(\s|$)' }
            if ($existing) { throw 'QuantPilot AI is already installed. Use a clean Windows runner.' }
        }
    }
}

function Invoke-SidecarSelfCheck {
    # The entrypoint creates its own temporary data root when no override is set.
    $oldData = $env:QUANTPILOT_USER_DATA_DIR
    $oldEncoding = $env:PYTHONIOENCODING
    try {
        $env:QUANTPILOT_USER_DATA_DIR = $null
        $env:PYTHONIOENCODING = 'utf-8'
        $output = Join-Path $smokeRoot 'self-check.json'
        $proc = Start-Process -FilePath $SidecarExe -ArgumentList '--self-check' -Wait -PassThru -RedirectStandardOutput $output
        if ($proc.ExitCode -ne 0) { throw "Sidecar --self-check exited with $($proc.ExitCode)" }
        $check = Get-Content -LiteralPath $output -Encoding UTF8 -Tail 1 | ConvertFrom-Json
        if ($check.ok -isnot [bool] -or !$check.ok) { throw 'Sidecar --self-check did not return ok: true' }
        foreach ($name in 'lxml', 'polars', 'skfolio') {
            $version = $check.modules.$name
            if ($version -isnot [string] -or [string]::IsNullOrWhiteSpace($version)) {
                throw "Sidecar --self-check missing module: $name"
            }
        }
        $report.self_check_ok = $true
    } finally {
        $env:QUANTPILOT_USER_DATA_DIR = $oldData
        $env:PYTHONIOENCODING = $oldEncoding
    }
}

function Read-InstalledIcon {
    # ExtractAssociatedIcon can return Electron's default icon. Compare pixels separately.
    $icon = $expected = $loaded = $actualBitmap = $expectedBitmap = $null
    try {
        Add-Type -AssemblyName System.Drawing
        $icon = [System.Drawing.Icon]::ExtractAssociatedIcon($appExe)
        if (!$icon) { throw 'No associated icon' }
        $report.exe_icon_extracted_ok = $true
        $expected = [System.Drawing.Icon]::new((Join-Path $PSScriptRoot '..\build\icon.ico'), $icon.Size)
        # On Windows PowerShell 5.1, ToBitmap can misread PNG frames directly from an ICO.
        $loaded = [System.Drawing.Icon]::FromHandle($expected.Handle)
        $actualBitmap = $icon.ToBitmap()
        $expectedBitmap = $loaded.ToBitmap()
        $matchesBuild = $actualBitmap.Size.Equals($expectedBitmap.Size)
        for ($y = 0; $matchesBuild -and $y -lt $icon.Height; $y++) {
            for ($x = 0; $x -lt $icon.Width; $x++) {
                if ($actualBitmap.GetPixel($x, $y) -ne $expectedBitmap.GetPixel($x, $y)) {
                    $matchesBuild = $false
                    break
                }
            }
        }
        $report.exe_icon_matches_build = $matchesBuild
        $report.exe_icon_diagnostic = "$($icon.Width)x$($icon.Height) pixels compared with build/icon.ico"
    } catch {
        $report.exe_icon_diagnostic = "Icon inspection unavailable: $($_.Exception.GetType().Name)"
    } finally {
        foreach ($item in $actualBitmap, $expectedBitmap, $icon, $loaded, $expected) {
            if ($item) { $item.Dispose() }
        }
    }
}

function Test-InstalledMetadata {
    $info = [Diagnostics.FileVersionInfo]::GetVersionInfo($appExe)
    $package = Get-Content -LiteralPath (Join-Path $PSScriptRoot '..\package.json') -Raw -Encoding UTF8 | ConvertFrom-Json
    # electron-builder can append a numeric build number to the package version.
    $version = '^' + [regex]::Escape($package.version) + '(\.\d+)?$'
    return $info.ProductName -ceq 'QuantPilot AI' -and $info.FileDescription -ceq 'QuantPilot AI' -and
        $info.FileVersion -cmatch $version -and $info.ProductVersion -cmatch $version
}

function Get-InstalledProcess([string]$ExecutablePath) {
    $name = [IO.Path]::GetFileNameWithoutExtension($ExecutablePath)
    [Diagnostics.Process]::GetProcessesByName($name) | Where-Object {
        $_.Path -eq $ExecutablePath -and !$_.HasExited
    }
}

function Read-LogSummary {
    # Keep paths, session tokens and raw user data out of uploaded diagnostics.
    foreach ($name in 'desktop_shell.log', 'quantpilot_local.log') {
        $file = Join-Path $dataDir "logs\$name"
        $summary = @{ present = [IO.File]::Exists($file) }
        if ($summary.present) {
            $tail = @(Get-Content -LiteralPath $file -Encoding UTF8 -Tail 80)
            $summary.bytes = (Get-Item -LiteralPath $file).Length
            $summary.recent_errors = @($tail -match 'ERROR|Traceback|Exception').Count
            $summary.recent_warnings = @($tail -match 'WARN').Count
        }
        $report.logs[$name] = $summary
    }
}

function Test-DesktopLifetime {
    $timer = [Diagnostics.Stopwatch]::StartNew()
    $appProc = Start-Process -FilePath $appExe -ArgumentList "--user-data-dir=""$dataDir""" -PassThru
    $child = $null
    $shellLog = Join-Path $dataDir 'logs\desktop_shell.log'
    while ($timer.ElapsedMilliseconds -lt 30000) {
        if ($appProc.HasExited) { throw "Desktop exited during startup ($($appProc.ExitCode))" }
        if (!$child) {
            foreach ($candidate in Get-InstalledProcess $installedSidecar) {
                $observedAt = $timer.ElapsedMilliseconds
                $info = Get-CimInstance -ClassName Win32_Process -Filter "ProcessId=$($candidate.Id)"
                if ($info.ExecutablePath -eq $installedSidecar -and $info.ParentProcessId -eq $appProc.Id) {
                    $child = $candidate
                    $report.startup_ms = $observedAt
                    $report.sidecar_spawned = $true
                    break
                }
            }
        }
        if ($child) {
            if ($child.HasExited) { throw 'Sidecar exited before the desktop was killed' }
            # Give the watchdog time to initialize. No visible window is required on CI.
            if ([IO.File]::Exists($shellLog) -and
                (Get-Content -LiteralPath $shellLog -Encoding UTF8 -Tail 80) -match 'Application startup complete|Uvicorn running on') {
                $report.startup_complete_logged = $true
                break
            }
        }
        Start-Sleep -Milliseconds 100
    }
    if (!$child -or $report.startup_ms -gt 30000) { throw 'No installed sidecar child within 30 seconds' }
    if ($appProc.HasExited -or $appProc.Path -ne $appExe -or $child.HasExited -or $child.Path -ne $installedSidecar) {
        throw 'Desktop or sidecar exited or changed path before the forced exit'
    }

    # Kill only the Electron parent. No intervention in its descendants until the full observation ends.
    $timer.Restart()
    Stop-Process -Id $appProc.Id -Force
    do {
        $remaining = @(Get-InstalledProcess $installedSidecar).Count
        $elapsed = $timer.ElapsedMilliseconds
        if ($remaining -eq 0 -and $child.HasExited -and $appProc.HasExited) {
            if ($null -eq $report.orphan_exit_ms) { $report.orphan_exit_ms = $elapsed }
        } else {
            $report.orphan_exit_ms = $null
        }
        if ($elapsed -ge 3000) { break }
        Start-Sleep -Milliseconds ([Math]::Min(100L, 3000L - $elapsed))
    } while ($true)
    $report.orphan_count_after_3s = $remaining
    if ($remaining -ne 0 -or $null -eq $report.orphan_exit_ms -or $report.orphan_exit_ms -gt 3000) {
        throw "Desktop or sidecar failed to exit within 3000 ms ($remaining sidecars remaining)"
    }
}

function Stop-InstalledProcesses {
    foreach ($exe in $appExe, $installedSidecar) {
        foreach ($proc in Get-InstalledProcess $exe) {
            if (!$proc.HasExited -and $proc.Path -eq $exe) {
                Stop-Process -InputObject $proc -Force
                if (!$proc.WaitForExit(3000)) { throw 'A smoke process could not be cleaned up' }
            }
        }
    }
}

function Invoke-SmokeUninstall {
    if (!$report.install_ok -and ![IO.File]::Exists($uninstaller)) { return }
    $proc = Start-Process -Wait -PassThru -FilePath $uninstaller -ArgumentList '/S'
    if ($proc.ExitCode -ne 0 -or [IO.File]::Exists($appExe) -or [IO.File]::Exists($installedSidecar)) {
        throw "Silent uninstall failed to remove the application (exit $($proc.ExitCode))"
    }
    $report.uninstall_ok = $true
    $report.userdata_preserved_after_uninstall = [IO.File]::Exists($sentinel) -and
        [IO.File]::ReadAllText($sentinel) -ceq $runId
    if (!$report.userdata_preserved_after_uninstall) { throw 'Uninstall removed or changed the data sentinel' }
}

$oldDataDir = $env:QUANTPILOT_USER_DATA_DIR
$smokeRoot = $null
$installStarted = $false
try {
    if ($env:OS -ne 'Windows_NT') { throw 'Windows is required' }
    $SidecarExe = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($SidecarExe)
    if (![IO.File]::Exists($SidecarExe)) { throw 'Missing sidecar executable' }
    $runId = [guid]::NewGuid().ToString('N')
    $tempRoot = (Get-Item -LiteralPath $env:TEMP).FullName
    $smokeRoot = (New-Item -ItemType Directory -Path (Join-Path $tempRoot "qp smoke $runId")).FullName
    $installDir = Join-Path $smokeRoot 'install dir'
    $dataDir = Join-Path $smokeRoot 'user data'
    $sentinel = Join-Path $dataDir 'state\smoke_keep.txt'
    $appExe = Join-Path $installDir 'QuantPilot AI.exe'
    $installedSidecar = Join-Path $installDir 'resources\python-sidecar\quantpilot-local-api.exe'
    $uninstaller = Join-Path $installDir 'Uninstall QuantPilot AI.exe'

    Invoke-SidecarSelfCheck
    if (!$InstallerExe) {
        $installers = @(Get-ChildItem -LiteralPath (Join-Path $PSScriptRoot '..\release') -File -Filter '*-win-x64-*.exe')
        if ($installers.Count -ne 1) { throw 'Specify -InstallerExe when there is not exactly one Windows x64 installer' }
        $InstallerExe = $installers[0].FullName
    }
    $InstallerExe = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($InstallerExe)
    if (![IO.File]::Exists($InstallerExe)) { throw 'Missing NSIS installer' }
    $report.installer_unsigned = (Get-AuthenticodeSignature -LiteralPath $InstallerExe).Status -eq 'NotSigned'
    if (!$report.installer_unsigned) { throw 'Expected an unsigned INTERNAL_TEST_BUILD installer' }
    Assert-DisposableInstall
    $installStarted = $true
    # NSIS consumes the rest of the command line after /D=, including unquoted spaces.
    $installer = Start-Process -Wait -PassThru -FilePath $InstallerExe -ArgumentList "/S", "/D=$installDir"
    if ($installer.ExitCode -ne 0 -or ![IO.File]::Exists($appExe) -or ![IO.File]::Exists($installedSidecar)) {
        throw "Silent install failed or is missing executables (exit $($installer.ExitCode))"
    }
    $report.install_ok = $true
    $report.exe_unsigned = (Get-AuthenticodeSignature -LiteralPath $appExe).Status -eq 'NotSigned'
    if (!$report.exe_unsigned) { throw 'Expected an unsigned INTERNAL_TEST_BUILD executable' }
    $report.exe_metadata_matches_build = Test-InstalledMetadata
    Read-InstalledIcon
    [void][IO.Directory]::CreateDirectory((Split-Path -Parent $sentinel))
    [IO.File]::WriteAllText($sentinel, $runId)
    $env:QUANTPILOT_USER_DATA_DIR = $dataDir
    Test-DesktopLifetime
} catch {
    $report.errors += $_.Exception.Message
} finally {
    # Attempt every cleanup even after failed installation, startup or orphan detection.
    if ($installStarted) {
        try { Stop-InstalledProcesses } catch { $report.errors += $_.Exception.Message }
        try { Read-LogSummary } catch { $report.errors += $_.Exception.Message }
        try { Invoke-SmokeUninstall } catch { $report.errors += $_.Exception.Message }
    }
    $env:QUANTPILOT_USER_DATA_DIR = $oldDataDir
    if ($smokeRoot) {
        try {
            $dir = Get-Item -LiteralPath $smokeRoot
            if ($dir.Parent.FullName -ne $tempRoot -or $dir.Name -ne "qp smoke $runId" -or
                ($dir.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
                throw 'Refusing to remove a directory outside the smoke run'
            }
            Remove-Item -LiteralPath $dir.FullName -Recurse -Force
        } catch { $report.errors += $_.Exception.Message }
    }
    $report.passed = $report.errors.Count -eq 0 -and $report.self_check_ok -and $report.install_ok -and
        $report.installer_unsigned -and $report.exe_unsigned -and $report.exe_metadata_matches_build -and
        $report.exe_icon_extracted_ok -and $report.exe_icon_matches_build -and
        $report.sidecar_spawned -and $report.orphan_count_after_3s -eq 0 -and $report.uninstall_ok -and
        $report.userdata_preserved_after_uninstall
    $path = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($ReportPath)
    [void][IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($path))
    $json = $report | ConvertTo-Json -Depth 5
    [IO.File]::WriteAllText($path, $json, [Text.UTF8Encoding]::new($false))
    Write-Output $json
}
if (!$report.passed) { exit 1 }
