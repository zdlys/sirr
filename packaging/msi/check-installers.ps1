<#
Checks both Windows installers of SIRR on this computer, one after the other, as continuous
integration does (.github/workflows/installers.yml). It installs, replaces and removes SIRR
for the current user, so run it only where SIRR may be removed. Not part of any package.

    powershell -ExecutionPolicy Bypass -File packaging\msi\check-installers.ps1 `
        -Package dist\sirr-<version>-windows-x64 -Msi dist\sirr-<version>-windows-x64.msi

Every step is checked: sirr --self-test passes in the program folder, "Installed apps" lists
SIRR once (with the version and the uninstaller of the program folder), the PATH entry and the
Start menu folder are there, and the MSI is registered (hidden) only after the MSI. After each
removal, nothing of these is left. Exit code: the number of failed checks.
#>
param(
    [Parameter(Mandatory = $true)][string]$Package,
    [Parameter(Mandatory = $true)][string]$Msi,
    [string]$Logs = (Join-Path $env:TEMP "sirr-installer-logs")
)
$ErrorActionPreference = "Stop"
$Package = (Resolve-Path $Package).Path
$Msi = (Resolve-Path $Msi).Path
New-Item -ItemType Directory -Force -Path $Logs | Out-Null
$Version = (Get-Content (Join-Path $Package "VERSION") -Raw).Trim()
$Target = Join-Path $env:LOCALAPPDATA "Programs\SIRR"
$Bin = Join-Path $Target "bin"
$Stage = Join-Path $env:LOCALAPPDATA "SIRR-setup-$Version"
$StartMenu = Join-Path ([Environment]::GetFolderPath("Programs")) "SIRR"
# The MSI's UpgradeCode, as the package's install.ps1 has it.
$UpgradeCode = ((Get-Content (Join-Path $Package "install.ps1")) -match '^\$MsiUpgradeCode = ')[0].Split('"')[1]
$script:Failures = 0
$script:LogNumber = 0

function Check([bool]$Condition, [string]$What) {
    if ($Condition) {
        Write-Host "  ok    $What"
    } else {
        Write-Host "  FAIL  $What" -ForegroundColor Red
        $script:Failures++
    }
}

function Get-Entries {
    # The entries named SIRR that "Installed apps" shows: of this user and of the computer.
    $roots = @("HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall",
               "HKLM:\Software\Microsoft\Windows\CurrentVersion\Uninstall",
               "HKLM:\Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall")
    return @(foreach ($root in $roots) {
        Get-ChildItem -Path $root -ErrorAction SilentlyContinue | ForEach-Object { Get-ItemProperty -Path $_.PSPath } |
            Where-Object { $_.DisplayName -eq "SIRR" -and $_.SystemComponent -ne 1 }
    })
}

function Get-MsiCount {
    $installer = New-Object -ComObject WindowsInstaller.Installer
    $list = $installer.GetType().InvokeMember("RelatedProducts", "GetProperty", $null, $installer, @($UpgradeCode))
    return [int]$list.GetType().InvokeMember("Count", "GetProperty", $null, $list, $null)
}

function Test-OnPath {
    $path = [Environment]::GetEnvironmentVariable("Path", "User")
    return @(([string]$path) -split ";") -contains $Bin
}

function Invoke-Msi([string]$Action) {
    # msiexec /i or /x, silent, with a log; returns its exit code.
    $script:LogNumber++
    $log = Join-Path $Logs ("{0}-msiexec-{1}.log" -f $script:LogNumber, $Action.TrimStart("/"))
    $process = Start-Process -FilePath "msiexec.exe" -Wait -PassThru `
        -ArgumentList "$Action `"$Msi`" /qn /l*v `"$log`""
    Write-Host "  msiexec $Action -> $($process.ExitCode) (log: $log)"
    return $process.ExitCode
}

function Invoke-Cmd([string]$CommandFile, [string]$Arguments = "") {
    # A .cmd file as Explorer or "Installed apps" starts it, with no one at the keyboard.
    $process = Start-Process -FilePath "cmd.exe" -Wait -PassThru -NoNewWindow `
        -ArgumentList "/d /c `"`"$CommandFile`" $Arguments < NUL`""
    return $process.ExitCode
}

function Test-Installed([int]$MsiRegistrations) {
    $sirr = Join-Path $Bin "sirr.exe"
    if (Test-Path $sirr) {
        & $sirr --self-test | Out-Host
        Check ($LASTEXITCODE -eq 0) "sirr --self-test passes in $Target"
    } else {
        Check $false "$sirr is there"
    }
    $entries = @(Get-Entries)
    Check ($entries.Count -eq 1) "Installed apps lists SIRR once (found: $($entries.Count))"
    if ($entries.Count -eq 1) {
        Check ($entries[0].DisplayVersion -eq $Version) "its version is $Version ($($entries[0].DisplayVersion))"
        Check ($entries[0].UninstallString -eq "`"$Target\setup\uninstall.cmd`"") "its Uninstall runs $Target\setup\uninstall.cmd"
        Check (Test-Path (Join-Path $Target "setup\install.ps1")) "the uninstaller's install.ps1 is in setup"
    }
    Check ((Get-MsiCount) -eq $MsiRegistrations) "MSI registrations: $MsiRegistrations (found: $(Get-MsiCount))"
    Check (Test-OnPath) "the user's PATH has $Bin"
    Check (Test-Path (Join-Path $StartMenu "SIRR Command Prompt.lnk")) "the Start menu has SIRR Command Prompt"
    Check (Test-Path (Join-Path $StartMenu "SIRR User Guide.lnk")) "the Start menu has SIRR User Guide"
    Check (-not (Test-Path $Stage)) "the MSI's staging folder $Stage is gone"
}

function Test-Removed {
    Check (-not (Test-Path $Target)) "the program folder $Target is gone"
    Check (-not (Test-OnPath)) "the user's PATH has no $Bin"
    Check ((Get-Entries).Count -eq 0) "Installed apps does not list SIRR"
    Check ((Get-MsiCount) -eq 0) "no MSI registration is left"
    Check (-not (Test-Path $StartMenu)) "the Start menu folder SIRR is gone"
    Check (-not (Test-Path $Stage)) "no staging folder is left"
}

Write-Host "SIRR $Version, package $Package"
Write-Host ""
Write-Host "1. The MSI, silently"
Check ((Invoke-Msi "/i") -eq 0) "msiexec /i succeeded"
Test-Installed 1

Write-Host "2. The same MSI again"
Check ((Invoke-Msi "/i") -eq 0) "msiexec /i succeeded"
Test-Installed 1

Write-Host "3. install.cmd over the MSI's installation"
Check ((Invoke-Cmd (Join-Path $Package "install.cmd")) -eq 0) "install.cmd succeeded"
Test-Installed 0

Write-Host "4. The MSI over install.cmd's installation"
Check ((Invoke-Msi "/i") -eq 0) "msiexec /i succeeded"
Test-Installed 1

Write-Host "5. Uninstall in Installed apps (its UninstallString)"
$entry = @(Get-Entries) | Select-Object -First 1
if ($entry) {
    Check ((Invoke-Cmd $entry.UninstallString.Trim('"')) -eq 0) "the uninstaller succeeded"
}
Test-Removed

Write-Host "6. The MSI, then msiexec /x"
Check ((Invoke-Msi "/i") -eq 0) "msiexec /i succeeded"
Test-Installed 1
Check ((Invoke-Msi "/x") -eq 0) "msiexec /x succeeded"
Test-Removed

Write-Host "7. install.cmd, then install.cmd -Uninstall"
Check ((Invoke-Cmd (Join-Path $Package "install.cmd")) -eq 0) "install.cmd succeeded"
Test-Installed 0
Check ((Invoke-Cmd (Join-Path $Package "install.cmd") "-Uninstall") -eq 0) "install.cmd -Uninstall succeeded"
Test-Removed

Write-Host ""
if ($script:Failures -gt 0) {
    Write-Host "$($script:Failures) checks failed. The msiexec logs are in $Logs." -ForegroundColor Red
} else {
    Write-Host "All checks passed." -ForegroundColor Green
}
exit $script:Failures
