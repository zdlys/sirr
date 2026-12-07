"""The Windows user package carries the VS Code extension, and install.ps1 installs it.

The package holds ``sirr-<version>.vsix``. After the self-test, the installer copies it to
the program folder and, when VS Code is on the computer, installs it with ``code.cmd``.
Nothing about the extension can fail the installation of SIRR itself.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

from conftest import PROJECT_ROOT
from test_installer_stop import INSTALL_PS1, _function

sys.path.insert(0, str(PROJECT_ROOT / "scripts"))
import build_offline_bundle  # noqa: E402
import build_user_bundle  # noqa: E402

FUNCTIONS = ("Find-VSCode", "Invoke-VSCode", "Install-Extension", "Remove-Extension")


@pytest.fixture(scope="module")
def script() -> str:
    return INSTALL_PS1.read_text(encoding="utf-8")


def test_the_package_holds_the_extension_of_its_version(tmp_path: Path) -> None:
    project = tmp_path / "project"
    shutil.copytree(PROJECT_ROOT / "vscode", project / "vscode")
    shutil.copyfile(PROJECT_ROOT / "LICENSE", project / "LICENSE")
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    vsix = build_user_bundle.add_extension(bundle, project)
    version = build_offline_bundle._version()
    assert vsix == bundle / f"sirr-{version}.vsix"
    with zipfile.ZipFile(vsix) as zip_file:
        names = zip_file.namelist()
        assert "extension/package.json" in names and "extension/LICENSE" in names
        assert f'"version": "{version}"' in zip_file.read("extension/package.json").decode("utf-8")


def test_the_extension_is_installed_after_the_self_test_passed(script: str) -> None:
    failed = script.index('Fail "the self-test failed')
    call = script.index("\nInstall-Extension\n")
    assert failed < call < script.index('Write-Host "Done. Open a NEW terminal')


def test_the_extension_cannot_fail_the_installation(script: str) -> None:
    for name in FUNCTIONS:
        body = _function(script, name)
        code = "\n".join(line.split("#")[0] for line in body.splitlines())
        assert not re.search(r"\bFail\b|\bexit\b|\bthrow\b", code), name
    # What code.cmd writes to stderr is shown, not raised ($ErrorActionPreference is Stop).
    invoke = _function(script, "Invoke-VSCode")
    assert invoke.index('$ErrorActionPreference = "Continue"') < invoke.index("& $Code @Arguments 2>&1")


def test_vs_code_is_looked_for_on_the_path_and_where_its_installers_put_it(script: str) -> None:
    find = _function(script, "Find-VSCode")
    assert 'Get-Command "code.cmd"' in find
    assert '(Join-Path $env:LOCALAPPDATA "Programs")' in find and "$env:ProgramFiles" in find
    assert r"Microsoft VS Code\bin\code.cmd" in find


def test_no_vscode_switch_and_uninstall(script: str) -> None:
    assert "[switch]$NoVSCode" in script
    install = _function(script, "Install-Extension")
    assert install.index("if ($NoVSCode)") < install.index("Find-VSCode")
    assert '"--install-extension", $vsix, "--force"' in install  # also over a newer extension
    remove = _function(script, "Remove-Extension")
    assert remove.index("if ($NoVSCode) { return }") < remove.index("Find-VSCode")
    assert '"--uninstall-extension", $ExtensionId' in remove
    assert '$ExtensionId = "sirr.sirr"' in script  # publisher.name of vscode/package.json
    uninstall = script[script.index("if ($Uninstall) {"):]
    assert uninstall.index("Remove-Extension") < uninstall.index("SIRR was removed.")


def _run(script: str, tmp_path: Path, code_exit: int | None, *, no_vscode: bool = False,
         call: str = "Install-Extension") -> tuple[subprocess.CompletedProcess[str], Path]:
    """Run the extension functions of install.ps1 in Windows PowerShell with a stand-in
    code.cmd (``code_exit``: its exit code; None: no VS Code on the computer)."""
    package, target, fake = tmp_path / "package", tmp_path / "target", tmp_path / "fake"
    for folder in (package, target, fake, tmp_path / "empty"):
        folder.mkdir(exist_ok=True)
    (package / "sirr-9.9.9.vsix").write_bytes(b"PK")
    (target / "sirr-9.9.8.vsix").write_bytes(b"PK")  # of the installation before
    if code_exit is not None:
        (fake / "code.cmd").write_bytes(
            (f'@echo off\r\necho %*>>"%~dp0calls.txt"\r\nif "%1"=="--list-extensions" echo sirr.sirr\r\n'
             f'echo from code 1>&2\r\nexit /b {code_exit}\r\n').encode("ascii"))
    body = "\n".join(_function(script, name) for name in FUNCTIONS)
    test_script = tmp_path / "run.ps1"
    test_script.write_text(
        '$ErrorActionPreference = "Stop"\n'
        f"$Package = '{package}'\n$Target = '{target}'\n$ExtensionId = 'sirr.sirr'\n"
        f"$NoVSCode = ${'true' if no_vscode else 'false'}\n{body}\n{call}\nexit 0\n", encoding="ascii")
    system = Path(os.environ["SystemRoot"]) / "System32"
    env = dict(os.environ, LOCALAPPDATA=str(tmp_path / "empty"), ProgramFiles=str(tmp_path / "empty"),
               PATH=os.pathsep.join([str(fake), str(system), str(system / "WindowsPowerShell" / "v1.0")]))
    env["ProgramFiles(x86)"] = str(tmp_path / "empty")
    result = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(test_script)],
                            capture_output=True, text=True, env=env, timeout=120, check=False)
    return result, fake / "calls.txt"


windows_only = pytest.mark.skipif(sys.platform != "win32", reason="runs Windows PowerShell and a .cmd file")


@windows_only
def test_with_vs_code_the_extension_is_installed(script: str, tmp_path: Path) -> None:
    result, calls = _run(script, tmp_path, 0)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "VS Code extension: installed." in result.stdout
    vsix = tmp_path / "target" / "sirr-9.9.9.vsix"
    assert vsix.exists() and not (tmp_path / "target" / "sirr-9.9.8.vsix").exists()
    assert calls.read_text().strip() == f"--install-extension {vsix} --force"


@windows_only
def test_a_refusal_of_vs_code_is_reported_and_the_installer_goes_on(script: str, tmp_path: Path) -> None:
    result, _ = _run(script, tmp_path, 1)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "VS Code did not install it" in result.stdout and "from code" in result.stdout
    assert "SIRR itself is installed" in result.stdout


@windows_only
def test_without_vs_code_the_file_is_kept_for_later(script: str, tmp_path: Path) -> None:
    result, calls = _run(script, tmp_path, None)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "VS Code was not found" in result.stdout
    assert (tmp_path / "target" / "sirr-9.9.9.vsix").exists() and not calls.exists()


@windows_only
def test_no_vscode_leaves_vs_code_alone(script: str, tmp_path: Path) -> None:
    result, calls = _run(script, tmp_path, 0, no_vscode=True)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "not installed (-NoVSCode)" in result.stdout and not calls.exists()


@windows_only
def test_uninstall_removes_the_extension_and_its_file(script: str, tmp_path: Path) -> None:
    result, calls = _run(script, tmp_path, 0, call="Remove-Extension")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "The SIRR extension was removed from VS Code." in result.stdout
    assert not list((tmp_path / "target").glob("*.vsix"))
    assert calls.read_text().split() == ["--list-extensions", "--uninstall-extension", "sirr.sirr"]
