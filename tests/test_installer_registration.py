"""The Windows user package as a finished installer: an entry in "Installed apps" and a
Start menu folder.

install.ps1 writes SIRR's entry (HKCU\\...\\Uninstall\\SIRR), whose Uninstall runs
setup\\uninstall.cmd of the program folder: a copy of install.ps1 -Uninstall, run from the
temporary folder. It also makes the Start menu folder SIRR. Uninstalling removes both, and the
registration of an MSI installation (packaging/msi/sirr.wxs), so that SIRR is listed once.
PowerShell runs only on Windows: elsewhere the script's text is checked.
"""

from __future__ import annotations

import os
import struct
import subprocess
import sys
import uuid
from pathlib import Path

import pytest

from conftest import PROJECT_ROOT
from test_installer_stop import INSTALL_PS1, _function

sys.path.insert(0, str(PROJECT_ROOT / "scripts"))
import build_user_bundle  # noqa: E402

UNINSTALL_CMD = PROJECT_ROOT / "packaging" / "user" / "uninstall.cmd"
FUNCTIONS = ("Add-StartMenu", "Get-MsiInstallations", "Remove-MsiInstallations", "Register-Sirr", "Unregister-Sirr")

windows_only = pytest.mark.skipif(sys.platform != "win32", reason="runs Windows PowerShell and cmd.exe")


@pytest.fixture(scope="module")
def script() -> str:
    return INSTALL_PS1.read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def uninstall() -> str:
    return UNINSTALL_CMD.read_text(encoding="utf-8")


# install.ps1 ---------------------------------------------------------------------------


def test_the_setup_folder_is_installed_and_removed_last(script: str) -> None:
    assert '$Parts = @("python", "lib", "tools", "launcher", "bin", "setup")' in script
    install = script[script.index("# Replace the program files"):]
    assert 'foreach ($part in @("python", "lib", "tools", "launcher", "setup")) {\n    Copy-Item' in install
    assert 'Copy-Item -Path $PSCommandPath -Destination (Join-Path $Target "setup\\install.ps1") -Force' in install


def test_registration_comes_after_the_path_and_before_the_self_test(script: str) -> None:
    path = script.index('Write-Host "Added $Bin to your PATH."')
    register = script.index("\nRegister-Sirr\n")
    assert path < register < script.index('& (Join-Path $Bin "sirr.exe") --self-test')
    uninstall = script[script.index("if ($Uninstall) {"):]
    parts = uninstall.index("foreach ($part in $Parts)")
    assert parts < uninstall.index("\n    Unregister-Sirr\n") < uninstall.index("SIRR was removed.")


def test_the_entry_in_installed_apps(script: str) -> None:
    assert '$UninstallKey = "HKCU:\\Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\SIRR"' in script
    register = _function(script, "Register-Sirr")
    # Made again on every update: no value of an earlier version is left.
    assert register.index("Remove-Item -Path $UninstallKey") < register.index("New-Item -Path $UninstallKey")
    assert '$Website = "https://github.com/zdlys/sirr"' in script
    for value in ('DisplayName = "SIRR"', "DisplayVersion = $Version", 'Publisher = "SIRR"',
                  "URLInfoAbout = $Website", "HelpLink = $Website",
                  "InstallLocation = $TargetFull", 'UninstallString = "`"$setup\\uninstall.cmd`""',
                  '$texts["DisplayIcon"] = $icon', "NoModify = 1", "NoRepair = 1",
                  "EstimatedSize = [int][Math]::Ceiling($size / 1KB)", "-PropertyType DWord"):
        assert value in register, value
    assert register.index("Add-StartMenu") < register.index("Remove-MsiInstallations")


def test_the_start_menu_folder(script: str) -> None:
    assert '$StartMenu = Join-Path ([Environment]::GetFolderPath("Programs")) "SIRR"' in script
    menu = _function(script, "Add-StartMenu")
    assert '"SIRR Command Prompt.lnk"' in menu and '"SIRR User Guide.lnk"' in menu
    assert '"/k `"set `"PATH=$(Join-Path $TargetFull "bin");%PATH%`" & sirr --help`""' in menu
    # Notepad opens the guide on every computer; no Uninstall shortcut (that is in Installed apps).
    assert '$guide.TargetPath = Join-Path ([Environment]::SystemDirectory) "notepad.exe"' in menu
    assert '$guide.Arguments = "`"$(Join-Path $TargetFull "USER-GUIDE.md")`""' in menu
    assert "Uninstall" not in menu
    # A failure warns; SIRR is installed and works without the shortcuts.
    assert "catch {" in menu and "exit" not in menu and "Fail " not in menu


def test_uninstalling_removes_only_what_names_this_folder(script: str) -> None:
    unregister = _function(script, "Unregister-Sirr")
    assert "if ($location -and $location -ne $TargetFull) { return }" in unregister
    assert unregister.index("return }") < unregister.index("Remove-Item -Path $UninstallKey")
    assert "Remove-Item -Path $StartMenu -Recurse -Force" in unregister and "Remove-MsiInstallations" in unregister


def test_the_msi_registration_goes_when_the_script_replaces_or_removes_it(script: str) -> None:
    remove = _function(script, "Remove-MsiInstallations")
    assert "if ($Msi -or $TargetFull -ne $MsiTarget) { return }" in remove
    assert '@("/x", $code, "/qn", "SIRRSCRIPT=1")' in remove
    find = _function(script, "Get-MsiInstallations")
    assert '"RelatedProducts", "GetProperty"' in find and "@($MsiUpgradeCode)" in find
    assert '$MsiTarget = Join-Path $env:LOCALAPPDATA "Programs\\SIRR"' in script


def test_the_msi_switch_asks_nothing(script: str) -> None:
    assert "[switch]$Msi" in script
    answer = _function(script, "Read-Answer")
    assert "if ($Msi -or -not [Environment]::UserInteractive -or [Console]::IsInputRedirected) { return $null }" in answer
    top = script[:script.index("function Fail")]
    assert '$env:LOCALAPPDATA = [Environment]::GetFolderPath("LocalApplicationData")' in top
    assert '$env:USERPROFILE = [Environment]::GetFolderPath("UserProfile")' in top


# uninstall.cmd -------------------------------------------------------------------------


def test_uninstall_cmd_is_ascii(uninstall: str) -> None:
    assert uninstall.isascii()


def test_uninstall_cmd_runs_a_copy_from_the_temporary_folder(uninstall: str) -> None:
    lines = uninstall.splitlines()
    first = uninstall[:uninstall.index(":copied")]
    assert 'copy /y "%~dp0install.ps1" "%SIRR_COPY%\\install.ps1"' in first
    assert 'copy /y "%~f0" "%SIRR_COPY%\\uninstall.cmd"' in first
    assert 'for %%I in ("%~dp0..") do set "SIRR_TARGET=%%~fI"' in first  # the program folder
    # Without "call": cmd does not come back to this file, which is removed.
    transfer = next(line for line in lines if line.startswith('"%SIRR_COPY%\\uninstall.cmd"'))
    assert transfer == '"%SIRR_COPY%\\uninstall.cmd" /copied "%SIRR_TARGET%"'
    assert first.index('cd /d "%TEMP%"') < first.index(transfer)
    copied = uninstall[uninstall.index(":copied"):]
    assert '-File "%SIRR_HERE%\\install.ps1" -Uninstall -Target "%~2"' in copied
    assert copied.index("pause >nul") < copied.index("(goto) 2>nul")
    assert lines[-1] == '(goto) 2>nul & rd /s /q "%SIRR_HERE%" & cmd /d /c exit %SIRR_EXIT%'


# The package -----------------------------------------------------------------------------


def test_the_icon_holds_the_logo() -> None:
    png = (PROJECT_ROOT / "vscode" / "media" / "logo.png").read_bytes()
    icon = build_user_bundle.icon_from_png(png)
    reserved, kind, count = struct.unpack("<HHH", icon[:6])
    assert (reserved, kind, count) == (0, 1, 1)
    width, height, _, _, planes, bits, size, offset = struct.unpack("<BBBBHHII", icon[6:22])
    assert (width, height, planes, bits) == (0, 0, 1, 32)  # 0 is 256
    assert icon[offset:offset + size] == png and offset + size == len(icon)
    with pytest.raises(SystemExit):
        build_user_bundle.icon_from_png(b"GIF89a" + bytes(30))


def test_the_package_has_the_setup_folder(tmp_path: Path) -> None:
    project = tmp_path / "project"
    (project / "vscode" / "media").mkdir(parents=True)
    (project / "vscode" / "media" / "logo.png").write_bytes((PROJECT_ROOT / "vscode" / "media" / "logo.png").read_bytes())
    app = tmp_path / "app"
    app.mkdir()
    build_user_bundle.add_setup(app, project)
    assert sorted(path.name for path in (app / "setup").iterdir()) == ["sirr.ico", "uninstall.cmd"]
    text = (app / "setup" / "uninstall.cmd").read_bytes()
    assert b"\r\n" in text and b"\n" not in text.replace(b"\r\n", b"")


# On Windows ---------------------------------------------------------------------------------


def _powershell(script_text: str, tmp_path: Path) -> subprocess.CompletedProcess[str]:
    test_script = tmp_path / "run.ps1"
    test_script.write_text(script_text, encoding="ascii")
    return subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(test_script)],
                          capture_output=True, text=True, timeout=120, check=False)


@windows_only
def test_register_and_unregister(script: str, tmp_path: Path) -> None:
    import winreg

    target, menu = tmp_path / "SIRR", tmp_path / "menu" / "SIRR"
    (target / "setup").mkdir(parents=True)
    (target / "setup" / "sirr.ico").write_bytes(build_user_bundle.icon_from_png(
        (PROJECT_ROOT / "vscode" / "media" / "logo.png").read_bytes()))
    (target / "bin").mkdir()
    (target / "bin" / "sirr.cmd").write_bytes(b"@echo fake sirr %*\r\n")
    (target / "USER-GUIDE.md").write_text("# Guide\n" + "x" * 5000)
    key = rf"Software\SIRR-test-{uuid.uuid4()}"
    body = "\n".join(_function(script, name) for name in FUNCTIONS)
    prefix = ('$ErrorActionPreference = "Stop"\n'
              f"$TargetFull = '{target}'\n$Version = '9.9.9'\n$UninstallKey = 'HKCU:\\{key}'\n"
              f"$StartMenu = '{menu}'\n$MsiUpgradeCode = '{{{uuid.uuid4()}}}'\n$MsiTarget = $TargetFull\n"
              "$Website = 'https://github.com/zdlys/sirr'\n"
              f"$Msi = $false\n{body}\n")
    try:
        result = _powershell(prefix + "Register-Sirr\n$link = (New-Object -ComObject WScript.Shell)"
                             f".CreateShortcut('{menu}\\SIRR Command Prompt.lnk')\n"
                             "Write-Output $link.TargetPath\nWrite-Output $link.Arguments\n"
                             "$guide = (New-Object -ComObject WScript.Shell)"
                             f".CreateShortcut('{menu}\\SIRR User Guide.lnk')\n"
                             "Write-Output $guide.TargetPath\nWrite-Output $guide.Arguments\nexit 0\n", tmp_path)
        assert result.returncode == 0, result.stdout + result.stderr
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as handle:
            def value(name: str) -> object:
                return winreg.QueryValueEx(handle, name)[0]
            assert (value("DisplayName"), value("DisplayVersion"), value("InstallLocation")) == ("SIRR", "9.9.9", str(target))
            assert value("UninstallString") == f'"{target}\\setup\\uninstall.cmd"'
            assert value("DisplayIcon") == str(target / "setup" / "sirr.ico")
            assert (value("NoModify"), value("NoRepair")) == (1, 1) and value("EstimatedSize") >= 5
            assert value("URLInfoAbout") == value("HelpLink") == "https://github.com/zdlys/sirr"
        assert sorted(path.name for path in menu.iterdir()) == ["SIRR Command Prompt.lnk", "SIRR User Guide.lnk"]
        program, arguments, editor, guide = result.stdout.strip().splitlines()[-4:]
        assert editor.lower().endswith("\\notepad.exe") and guide == f'"{target}\\USER-GUIDE.md"'
        assert program.lower().endswith("\\cmd.exe")
        # The shortcut's command line, with /c for /k: sirr is found and shows its help.
        done = subprocess.run(f'"{program}" /c{arguments[2:]}', capture_output=True, text=True, timeout=60,
                              check=False, env=dict(os.environ, PATH=os.environ.get("SystemRoot", "") + r"\System32"))
        assert "fake sirr --help" in done.stdout, done.stdout + done.stderr

        # Another folder's entry is left alone; this folder's goes with its Start menu folder.
        result = _powershell(prefix.replace(f"$TargetFull = '{target}'", "$TargetFull = 'C:\\elsewhere'")
                             + "Unregister-Sirr\nexit 0\n", tmp_path)
        assert result.returncode == 0, result.stdout + result.stderr
        winreg.OpenKey(winreg.HKEY_CURRENT_USER, key).Close()
        assert menu.exists()
        result = _powershell(prefix + "Unregister-Sirr\nexit 0\n", tmp_path)
        assert result.returncode == 0, result.stdout + result.stderr
        with pytest.raises(FileNotFoundError):
            winreg.OpenKey(winreg.HKEY_CURRENT_USER, key)
        assert not menu.exists()
    finally:
        subprocess.run(["reg", "delete", f"HKCU\\{key}", "/f"], capture_output=True, check=False)


@windows_only
def test_windows_installer_is_asked_for_msi_installations(script: str, tmp_path: Path) -> None:
    body = _function(script, "Get-MsiInstallations")
    result = _powershell(f"$MsiUpgradeCode = '{{{uuid.uuid4()}}}'\n{body}\n"
                         "$codes = @(Get-MsiInstallations)\nWrite-Output \"count $($codes.Count)\"\n"
                         "exit 0\n", tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.strip() == "count 0"


@windows_only
def test_uninstall_cmd_runs_install_ps1_from_a_copy_and_removes_the_copy(tmp_path: Path) -> None:
    target, temp = tmp_path / "Programs" / "SIRR", tmp_path / "temp"
    (target / "setup").mkdir(parents=True)
    temp.mkdir()
    (target / "setup" / "uninstall.cmd").write_bytes(
        UNINSTALL_CMD.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
    record = tmp_path / "record.txt"
    # A stand-in install.ps1: it says where it runs and what it was given, removes the
    # program folder as the real one does, and fails with 3.
    (target / "setup" / "install.ps1").write_text(
        "param([string]$Target, [switch]$Uninstall)\n"
        f"Set-Content -Path '{record}' -Value @($PSScriptRoot, $Target, $Uninstall, (Get-Location).Path)\n"
        "Remove-Item -Recurse -Force $Target\nexit 3\n", encoding="ascii")
    result = subprocess.run(["cmd", "/d", "/c", str(target / "setup" / "uninstall.cmd")], stdin=subprocess.DEVNULL,
                            capture_output=True, text=True, timeout=120, check=False,
                            env=dict(os.environ, TEMP=str(temp), TMP=str(temp)), cwd=target / "setup")
    assert result.returncode == 3, result.stdout + result.stderr
    ran_from, given, uninstall_switch, location = record.read_text().splitlines()
    assert Path(ran_from).parent.name == "temp" and Path(ran_from).name.startswith("sirr-uninstall-")
    assert os.path.normcase(given) == os.path.normcase(str(target)) and uninstall_switch == "True"
    assert Path(location).name == "temp"  # not in the program folder, which must go
    assert not target.exists()  # nothing of the copy kept the folder open
    assert list(temp.iterdir()) == []  # the copy removed itself
    assert "Press any key" in result.stdout


def test_the_msi_window_asks_install_ps1_what_runs(script: str) -> None:
    """-Check: the list of Stop-RunningSirr, in a message with Retry and Cancel; nothing is stopped."""
    assert "[switch]$Check" in script
    confirm = _function(script, "Confirm-Closed")
    assert "$running = @(Get-Running)" in confirm and "Stop-Process" not in confirm and "$InstalledSirr" not in confirm
    assert ".Popup(($lines -join \"`r`n\"), 0, \"SIRR Setup\", 5 + 48 + 4096)" in confirm
    assert "if ($answer -ne 4) { return $false }" in confirm  # anything but Retry cancels
    check = script[script.index("if ($Check) {"):script.index("if ($Uninstall) {")]
    assert "if (Confirm-Closed) { exit 0 }" in check and "exit 1" in check


def test_the_messages_name_each_way_of_starting(script: str) -> None:
    again = script[script.index('$Again = "run install.cmd again"'):script.index("$Package = $PSScriptRoot")]
    assert '"remove SIRR again (Uninstall of SIRR in Installed apps, or install.cmd -Uninstall)"' in again
    assert '"run the MSI installer again"' in again and '"run install.cmd again"' in again
    assert "run install.cmd -Uninstall again" not in script and "run $Again again" not in script
    assert 'Fail "cannot remove $path ($_); something still uses it: $Again"' in script


@windows_only
def test_check_passes_when_nothing_runs(tmp_path: Path) -> None:
    """install.ps1 -Check, as the MSI's window runs it: without SIRR running it asks nothing."""
    for target in (tmp_path / "missing", tmp_path):
        result = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(INSTALL_PS1),
                                 "-Check", "-Target", str(target)], stdin=subprocess.DEVNULL,
                                capture_output=True, text=True, timeout=120, check=False)
        assert result.returncode == 0, result.stdout + result.stderr
        assert "Checking whether SIRR runs from" in result.stdout
