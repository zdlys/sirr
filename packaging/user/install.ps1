<#
Installs SIRR for the current user. No administrator rights, no network
access and no Python installation are needed: the package brings its own Python,
Kaitai Struct compiler and Java runtime.

    install.cmd                  install, or update an earlier installation
    install.cmd -Target DIR      install somewhere else
    install.cmd -Uninstall       remove the program (the data folder is kept)
    install.cmd -NoVSCode        do not install (or remove) the VS Code extension

The program goes to %LOCALAPPDATA%\Programs\SIRR, and its bin folder is
added to the user's PATH, so that "sirr" works in every new terminal.
Protocols, rules, saved runs and recordings are kept apart, in the data
folder %USERPROFILE%\SIRR-Data; installing or updating never changes it.

The package also holds the SIRR extension for VS Code (sirr-<version>.vsix). When
VS Code is on this computer, the extension is installed too, or updated; without
VS Code it is skipped, and its file is kept in the program folder for later.

When SIRR still runs from the folder (a run, send or replay, also one that VS Code
started: those keep running after VS Code closes), updating or removing lists them
and asks whether to stop them first (default: no, and nothing is changed).
#>
param(
    [string]$Target = (Join-Path $env:LOCALAPPDATA "Programs\SIRR"),
    [switch]$Uninstall,
    [switch]$NoVSCode
)
$ErrorActionPreference = "Stop"
$Package = $PSScriptRoot
$Parts = @("python", "lib", "tools", "launcher", "bin")
$ExtensionId = "sirr.sirr"

function Fail([string]$Message) {
    Write-Host "install: $Message" -ForegroundColor Red
    exit 1
}

function Get-UserPath {
    $value = [Environment]::GetEnvironmentVariable("Path", "User")
    if ($value) { return @($value -split ";" | Where-Object { $_ }) }
    return @()
}

function Set-UserPath([string[]]$Entries) {
    [Environment]::SetEnvironmentVariable("Path", ($Entries -join ";"), "User")
}

$Bin = Join-Path $Target "bin"
$TargetFull = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Target)
$StopWaitSeconds = 30

# Runs, sends and replays that VS Code starts keep running after it closes (D-22), and so
# does a sirr in a terminal: their python.exe and lib files cannot be replaced or removed.
# Before anything is changed they are found, listed, and stopped only if the user says yes.
# The installed (old) sirr names them ("sirr status --json"; 0.31 and older do not have
# --json: the command lines of the processes name them then) and stops the runs.
$InstalledSirr = Join-Path $TargetFull "bin\sirr.exe"
$InstalledSirrArguments = @()
if (-not (Test-Path $InstalledSirr)) {
    $InstalledSirr = Join-Path $TargetFull "python\python.exe"
    $InstalledSirrArguments = @("-m", "sirr")
}

function Get-Holders {
    # The processes whose program is in the installation folder: they hold its files.
    $prefix = $TargetFull.TrimEnd("\") + "\"
    try {
        $all = @(Get-CimInstance Win32_Process -ErrorAction Stop | ForEach-Object {
            [pscustomobject]@{ Id = [int]$_.ProcessId; ParentId = [int]$_.ParentProcessId; Name = $_.Name;
                               Path = $_.ExecutablePath; CommandLine = $_.CommandLine; Started = $_.CreationDate } })
    } catch {
        $all = @(Get-Process | ForEach-Object {
            [pscustomobject]@{ Id = $_.Id; ParentId = 0; Name = $_.ProcessName; Path = $_.Path;
                               CommandLine = $null; Started = $_.StartTime } })
    }
    $inside = @($all | Where-Object {
        $_.Path -and $_.Path.StartsWith($prefix, [StringComparison]::OrdinalIgnoreCase) -and $_.Id -ne $PID })
    # bin\sirr.exe only starts python.exe and waits for it: the python.exe names it.
    $inside = @($inside | Where-Object {
        $launcher = $_
        -not ($launcher.Path -like "*\bin\sirr.exe" -and @($inside | Where-Object { $_.ParentId -eq $launcher.Id }).Count -gt 0) })
    foreach ($process in $inside) {
        $parent = $all | Where-Object { $_.Id -eq $process.ParentId } | Select-Object -First 1
        $process | Add-Member -NotePropertyName ParentName -NotePropertyValue $(if ($parent) { $parent.Name } else { "" })
    }
    return $inside
}

function Get-SirrWords([string]$CommandLine) {
    # The words after "sirr" in a command line, for example "run meter --port 5005".
    $rest = ([string]$CommandLine).Trim() -replace '^("[^"]*"|\S+)\s*', ''
    if ($rest -match '^-m\s+sirr(\s+(?<words>.*))?$') { return [string]$Matches["words"] }
    if ($rest -match '^("[^"]*sirr(\.exe)?"|\S*sirr(\.exe)?)(\s+(?<words>.*))?$') { return [string]$Matches["words"] }
    return $rest
}

function Get-SirrStatus {
    # "sirr status --json" of the installed sirr; $null when it cannot answer.
    $ErrorActionPreference = "Continue"
    if (-not (Test-Path $InstalledSirr)) { return $null }
    try {
        $text = & $InstalledSirr @InstalledSirrArguments status --json 2>$null
        if ($LASTEXITCODE -ne 0) { return $null }
        $status = ($text | Out-String) | ConvertFrom-Json
        if (@($status.PSObject.Properties.Name) -notcontains "runs") { return $null }
        return $status
    } catch {
        return $null
    }
}

function Get-Running {
    # What holds the files, in plain words. Kind: run, send (a send or a replay), vscode
    # (the server of an open VS Code) or other (another sirr, for example sirr report in a terminal).
    $holders = @(Get-Holders)
    if ($holders.Count -eq 0) { return }
    $status = Get-SirrStatus
    foreach ($process in $holders) {
        $id = $process.Id
        $words = Get-SirrWords $process.CommandLine
        $command = ($words -split "\s+")[0]
        $since = ""
        if ($process.Started) { $since = ", since " + $process.Started.ToString("yyyy-MM-dd HH:mm") }
        $runs = @()
        $sends = @()
        if ($status) {
            $runs = @($status.runs | Where-Object { $_.pid -eq $id })
            $sends = @($status.sends | Where-Object { $_.pid -eq $id -or $_.parent -eq $id })
        }
        if ($runs.Count -gt 0) {
            $ports = @($runs | ForEach-Object { $_.port } | Select-Object -Unique)
            $parts = @(foreach ($port in $ports) {
                $names = @($runs | Where-Object { $_.port -eq $port -and $_.protocol } | ForEach-Object { $_.protocol })
                if ($names.Count -gt 0) { "udp/{0}: {1}" -f $port, ($names -join ", ") } else { "udp/{0} (no protocol)" -f $port }
            })
            $text = "{0}, since {1}" -f ($parts -join "; "), $runs[0].since
            [pscustomobject]@{ Id = $id; Kind = "run"; Ports = $ports; Text = $text }
        } elseif ($sends.Count -gt 0) {
            $send = $sends[0]
            if ($send.kind -eq "replay") {
                $what = "a replay of {0} to {1}:{2}" -f $send.session, $send.host, $send.port
            } elseif ($send.saved) {
                $what = "a send of the saved send {0}" -f $send.saved
            } else {
                $what = "a send to {0}:{1}" -f $send.host, $send.port
            }
            if ($send.since) { $what += ", since " + $send.since } else { $what += $since }
            [pscustomobject]@{ Id = $id; Kind = "send"; Ports = @(); Text = $what }
        } elseif ($command -eq "run") {
            [pscustomobject]@{ Id = $id; Kind = "run"; Ports = @(); Text = "sirr $words$since" }
        } elseif ($command -eq "send" -or $command -eq "replay") {
            [pscustomobject]@{ Id = $id; Kind = "send"; Ports = @(); Text = "sirr $words$since" }
        } elseif ($command -eq "report" -and $words -match "--serve" -and $process.ParentName -like "Code*") {
            [pscustomobject]@{ Id = $id; Kind = "vscode"; Ports = @()
                               Text = "VS Code is still open (its SIRR server, process $id): close every VS Code window" }
        } elseif ($process.Path -like "*\python\python*.exe" -or $process.Path -like "*\bin\sirr.exe") {
            [pscustomobject]@{ Id = $id; Kind = "other"; Ports = @()
                               Text = "sirr $words$since (process $id): close it, for example with Ctrl+C in its terminal" }
        } else {
            [pscustomobject]@{ Id = $id; Kind = "other"; Ports = @()
                               Text = "$($process.Name)$since (process $id): close it" }
        }
    }
}

function Read-Answer([string]$Question) {
    # The user's answer; $null when nobody can answer (no console, or input from a file).
    try {
        if (-not [Environment]::UserInteractive -or [Console]::IsInputRedirected) { return $null }
        return Read-Host $Question
    } catch {
        return $null
    }
}

function Stop-RunningSirr([string]$Purpose, [string]$Again) {
    # Returns when nothing runs from the installation folder any more; else ends the
    # installer with nothing changed. Nothing is stopped unless the user answers y.
    if (-not (Test-Path $TargetFull)) { return }
    $running = @(Get-Running)
    if ($running.Count -eq 0) { return }
    $stoppable = @($running | Where-Object { $_.Kind -eq "run" -or $_.Kind -eq "send" })
    $others = @($running | Where-Object { $_.Kind -ne "run" -and $_.Kind -ne "send" })
    $runs = @($stoppable | Where-Object { $_.Kind -eq "run" })
    $sends = @($stoppable | Where-Object { $_.Kind -eq "send" })
    Write-Host ""
    Write-Host "SIRR in $TargetFull is still in use, so it cannot be $Purpose now:"
    foreach ($item in $running) { Write-Host "  $($item.Text)" }
    Write-Host ""
    if ($others.Count -gt 0) {
        Write-Host "Nothing was stopped or changed. Close what the list says, then run $Again again." -ForegroundColor Red
        if ($stoppable.Count -gt 0) {
            Write-Host "Runs, sends and replays keep running when VS Code closes; $Again asks then whether to stop them."
        }
        exit 1
    }
    $question = "Stop them now?"
    if ($runs.Count -gt 0) { $question += " A run ends as Ctrl+C would end it: its session is closed and kept." }
    $answer = Read-Answer "$question [y/N]"
    if ($null -eq $answer) { Write-Host "No one can answer here (no console), so the answer is no." }
    if ($answer -notmatch "^\s*(y|yes)\s*$") {
        Write-Host "Nothing was stopped or changed. Run $Again again and answer y, or stop them yourself first:" -ForegroundColor Red
        if ($runs.Count -gt 0) {
            Write-Host "  sirr status          lists the runs"
            Write-Host "  sirr stop --all      stops every run (its session is closed and kept)"
        }
        if ($sends.Count -gt 0) {
            Write-Host "  a send or replay     Ctrl+C in its terminal, or Stop in the Send view of VS Code (then close VS Code)"
        }
        exit 1
    }

    Write-Host "Stopping..."
    if ($runs.Count -gt 0 -and (Test-Path $InstalledSirr)) {
        $ErrorActionPreference = "Continue"
        $ports = @($runs | ForEach-Object { $_.Ports } | Select-Object -Unique)
        if ($ports.Count -gt 0) {
            foreach ($port in $ports) { & $InstalledSirr @InstalledSirrArguments stop --port $port --no-wait | Out-Host }
        } else {
            & $InstalledSirr @InstalledSirrArguments stop --all --no-wait | Out-Host
        }
        $ErrorActionPreference = "Stop"
    }
    foreach ($send in $sends) {
        # A send or replay has no session to close: ending its process is enough, as VS Code does.
        Stop-Process -Id $send.Id -Force -ErrorAction SilentlyContinue
    }
    $deadline = (Get-Date).AddSeconds($StopWaitSeconds)
    while (@(Get-Holders).Count -gt 0 -and (Get-Date) -lt $deadline) { Start-Sleep -Milliseconds 500 }
    $left = @(Get-Running)
    if ($left.Count -gt 0) {
        Write-Host ""
        Write-Host "install: these did not stop within $StopWaitSeconds s, so nothing was changed:" -ForegroundColor Red
        foreach ($item in $left) { Write-Host "  $($item.Text)" }
        Write-Host "Run `"sirr status`" to see what still runs. Stop a run with Ctrl+C in its terminal or with"
        Write-Host "Stop in VS Code (then close VS Code), wait until it has ended, then run $Again again."
        exit 1
    }
    Write-Host "Stopped."
    Write-Host ""
}

function Find-VSCode {
    # code.cmd of VS Code: on the PATH, or where its user and system installers put it.
    $command = Get-Command "code.cmd" -ErrorAction SilentlyContinue
    if ($command) { return $command.Source }
    $roots = @((Join-Path $env:LOCALAPPDATA "Programs"), $env:ProgramFiles, ${env:ProgramFiles(x86)})
    foreach ($root in $roots) {
        if (-not $root) { continue }
        $path = Join-Path $root "Microsoft VS Code\bin\code.cmd"
        if (Test-Path $path) { return $path }
    }
    return $null
}

function Invoke-VSCode([string]$Code, [string[]]$Arguments) {
    # Runs code.cmd and returns its exit code; what it prints is shown indented. What a
    # program writes to stderr must not end the installer, so errors only continue here.
    $ErrorActionPreference = "Continue"
    & $Code @Arguments 2>&1 | ForEach-Object { Write-Host "  $_" }
    return $LASTEXITCODE
}

function Install-Extension {
    # The VS Code extension of the package. It never fails the installation: SIRR works
    # without it. Its file stays in the program folder, for a VS Code installed later.
    Get-ChildItem -Path $Target -Filter "sirr-*.vsix" -ErrorAction SilentlyContinue | Remove-Item -Force
    $source = @(Get-ChildItem -Path $Package -Filter "sirr-*.vsix" -ErrorAction SilentlyContinue) | Select-Object -First 1
    if (-not $source) { return }
    $vsix = Join-Path $Target $source.Name
    Copy-Item -Path $source.FullName -Destination $vsix -Force
    $later = "code --install-extension `"$vsix`" --force"
    Write-Host ""
    if ($NoVSCode) {
        Write-Host "VS Code extension: not installed (-NoVSCode). To install it: $later"
        return
    }
    $code = Find-VSCode
    if (-not $code) {
        Write-Host "VS Code extension: VS Code was not found, so the extension was not installed."
        Write-Host "  After you install VS Code, run install.cmd again, or: $later"
        return
    }
    Write-Host "VS Code extension: installing $($source.Name)..."
    $result = Invoke-VSCode $code @("--install-extension", $vsix, "--force")
    if ($result -eq 0) {
        Write-Host "VS Code extension: installed. Start VS Code and click the SIRR icon in the activity bar."
    } else {
        Write-Host "VS Code extension: VS Code did not install it (see the lines above). SIRR itself is installed." -ForegroundColor Yellow
        Write-Host "  The extension needs VS Code 1.106 or newer. To try again: $later"
    }
}

function Remove-Extension {
    Get-ChildItem -Path $Target -Filter "sirr-*.vsix" -ErrorAction SilentlyContinue | Remove-Item -Force
    if ($NoVSCode) { return }
    $code = Find-VSCode
    if (-not $code) { return }
    $ErrorActionPreference = "Continue"
    $installed = @(& $code --list-extensions 2>$null) -contains $ExtensionId
    if (-not $installed) { return }
    $result = Invoke-VSCode $code @("--uninstall-extension", $ExtensionId)
    if ($result -eq 0) {
        Write-Host "The SIRR extension was removed from VS Code."
    } else {
        Write-Host "VS Code did not remove the SIRR extension; remove it in VS Code's Extensions view." -ForegroundColor Yellow
    }
}

if ($Uninstall) {
    Stop-RunningSirr "removed" "install.cmd -Uninstall"
    Set-UserPath @(Get-UserPath | Where-Object { $_ -ne $Bin })
    foreach ($part in $Parts) {
        $path = Join-Path $Target $part
        if (Test-Path $path) {
            try { Remove-Item -Recurse -Force $path }
            catch { Fail "cannot remove $path ($_); something still uses it: run install.cmd -Uninstall again" }
        }
    }
    Remove-Extension
    foreach ($document in @("VERSION", "USER-GUIDE.md", "CHANGELOG.md")) {
        $path = Join-Path $Target $document
        if (Test-Path $path) { Remove-Item -Force $path }
    }
    if ((Test-Path $Target) -and -not (Get-ChildItem $Target)) { Remove-Item $Target }
    Write-Host "SIRR was removed. The data folder was kept:"
    Write-Host "  $env:USERPROFILE\SIRR-Data"
    exit 0
}

foreach ($part in @("python", "lib", "tools", "launcher")) {
    if (-not (Test-Path (Join-Path $Package "app\$part"))) {
        Fail "app\$part is missing; extract the whole zip file and run install.cmd from it"
    }
}

$Version = (Get-Content (Join-Path $Package "VERSION") -Raw).Trim()
$Updating = Test-Path (Join-Path $Target "python\python.exe")
Write-Host ("{0} SIRR {1} in {2}" -f ($(if ($Updating) { "Updating" } else { "Installing" }), $Version, $Target))
Stop-RunningSirr "updated" "install.cmd"

# Replace the program files; nothing else in the folder is touched.
New-Item -ItemType Directory -Force -Path $Target | Out-Null
foreach ($part in $Parts) {
    $path = Join-Path $Target $part
    if (Test-Path $path) {
        try { Remove-Item -Recurse -Force $path }
        catch { Fail "cannot replace $path ($_); something still uses it: run install.cmd again" }
    }
}
foreach ($part in @("python", "lib", "tools", "launcher")) {
    Copy-Item -Recurse -Path (Join-Path $Package "app\$part") -Destination (Join-Path $Target $part)
}
Copy-Item -Path (Join-Path $Package "VERSION") -Destination (Join-Path $Target "VERSION") -Force
foreach ($guide in @("USER-GUIDE.md", "CHANGELOG.md")) {
    $source = Join-Path $Package $guide
    if (Test-Path $source) { Copy-Item -Path $source -Destination (Join-Path $Target $guide) -Force }
}

# sirr.exe: a console launcher that runs launcher.zip with this python.exe
# (the same launcher pip makes for console commands). Its first line names
# python.exe by its full path, so it is made here, on this computer.
New-Item -ItemType Directory -Force -Path $Bin | Out-Null
$PythonExe = Join-Path $Target "python\python.exe"
$Launcher = [IO.File]::ReadAllBytes((Join-Path $Target "launcher\t64.exe"))
$Shebang = [Text.Encoding]::UTF8.GetBytes("#!`"$PythonExe`"`n")
$Script = [IO.File]::ReadAllBytes((Join-Path $Target "launcher\launcher.zip"))
$Exe = New-Object byte[] ($Launcher.Length + $Shebang.Length + $Script.Length)
[Array]::Copy($Launcher, 0, $Exe, 0, $Launcher.Length)
[Array]::Copy($Shebang, 0, $Exe, $Launcher.Length, $Shebang.Length)
[Array]::Copy($Script, 0, $Exe, $Launcher.Length + $Shebang.Length, $Script.Length)
[IO.File]::WriteAllBytes((Join-Path $Bin "sirr.exe"), $Exe)

$UserPath = Get-UserPath
if ($UserPath -notcontains $Bin) {
    Set-UserPath @($UserPath + $Bin)
    Write-Host "Added $Bin to your PATH."
}
if (($env:Path -split ";") -notcontains $Bin) { $env:Path = "$Bin;$env:Path" }

Write-Host ""
& (Join-Path $Bin "sirr.exe") --self-test
$TestResult = $LASTEXITCODE
Write-Host ""
if ($TestResult -ne 0) {
    Fail "the self-test failed; see the lines marked FAIL above"
}
Install-Extension
Write-Host ""
Write-Host "Done. Open a NEW terminal (Windows Terminal, PowerShell or Command Prompt) and run:" -ForegroundColor Green
Write-Host "  sirr run demo --port 5000   monitor the demo protocol"
Write-Host "  sirr --help                 all commands"
Write-Host "The user guide is $Target\USER-GUIDE.md."
