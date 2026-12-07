"""The MSI installer (packaging/msi/sirr.wxs, scripts/build_msi.py).

The MSI carries the Windows user package and runs its install.ps1, so that both installers
make the same installation. Building and installing it needs Windows and the WiX Toolset: the
workflow .github/workflows/installers.yml does that (packaging/msi/check-installers.ps1). Here
the source and the build script are checked.
"""

from __future__ import annotations

import re
import sys
import xml.etree.ElementTree as ElementTree
from pathlib import Path

import pytest

from conftest import PROJECT_ROOT
from test_installer_stop import INSTALL_PS1

sys.path.insert(0, str(PROJECT_ROOT / "scripts"))
import build_msi  # noqa: E402

WXS = PROJECT_ROOT / "packaging" / "msi" / "sirr.wxs"
CHECK = PROJECT_ROOT / "packaging" / "msi" / "check-installers.ps1"
WORKFLOW = PROJECT_ROOT / ".github" / "workflows" / "installers.yml"
NS = {"wix": "http://wixtoolset.org/schemas/v4/wxs"}


@pytest.fixture(scope="module")
def wxs() -> ElementTree.Element:
    return ElementTree.parse(WXS).getroot()


def _set_property(wxs: ElementTree.Element, name: str) -> str:
    (element,) = [e for e in wxs.iterfind(".//wix:SetProperty", NS) if e.get("Id") == name]
    return element.get("Value") or ""


def _custom(wxs: ElementTree.Element, name: str) -> ElementTree.Element:
    (element,) = [e for e in wxs.iterfind(".//wix:InstallExecuteSequence/wix:Custom", NS) if e.get("Action") == name]
    return element


def test_the_files_are_ascii() -> None:
    for path in (WXS, CHECK, WORKFLOW):
        assert path.read_text(encoding="utf-8").isascii(), path  # Windows PowerShell 5.1 reads ANSI


def test_per_user_with_the_upgrade_code_of_install_ps1(wxs: ElementTree.Element) -> None:
    package = wxs.find("wix:Package", NS)
    assert package is not None
    assert package.get("Scope") == "perUser" and package.get("Name") == "SIRR"
    match = re.search(r'^\$MsiUpgradeCode = "\{([0-9A-F-]{36})\}"$', INSTALL_PS1.read_text(encoding="utf-8"), re.M)
    assert match and package.get("UpgradeCode") == match[1]
    upgrade = package.find("wix:MajorUpgrade", NS)
    assert upgrade is not None and upgrade.get("AllowDowngrades") == "yes"  # as install.cmd: any version


def test_its_own_entry_in_installed_apps_is_hidden(wxs: ElementTree.Element) -> None:
    properties = {e.get("Id"): e.get("Value") for e in wxs.iterfind(".//wix:Property", NS)}
    assert properties["ARPSYSTEMCOMPONENT"] == "1"
    assert "SIRRSCRIPT" in properties and "SIRRSCRIPT=1" in INSTALL_PS1.read_text(encoding="utf-8")


def test_the_package_is_staged_and_install_ps1_installs_it(wxs: ElementTree.Element) -> None:
    (files,) = wxs.iterfind(".//wix:Files", NS)
    assert files.get("Directory") == "SirrStage" and files.get("Include") == "$(var.Package)\\**"
    install = _set_property(wxs, "SirrInstall")
    assert '-File "[SirrStage]install.ps1" -Msi -Target "[LocalAppDataFolder]Programs\\SIRR"' in install
    # The folder install.cmd installs to.
    assert '[string]$Target = (Join-Path $env:LOCALAPPDATA "Programs\\SIRR")' in INSTALL_PS1.read_text(encoding="utf-8")
    assert _custom(wxs, "SirrInstall").get("After") == "InstallFiles"
    clean = _custom(wxs, "SirrCleanStage")
    assert clean.get("After") == "SirrInstall" and 'rd /s /q "[SirrStage]"' in _set_property(wxs, "SirrCleanStage")
    actions = {e.get("Id"): e for e in wxs.iterfind(".//wix:CustomAction", NS)}
    assert actions["SirrInstall"].get("Return") == "check" and actions["SirrCleanStage"].get("Return") == "ignore"
    for action in actions.values():
        assert (action.get("Execute"), action.get("Impersonate"), action.get("DllEntry")) == (
            "deferred", "yes", "WixQuietExec")


def test_uninstalling_runs_install_ps1_of_the_program_folder(wxs: ElementTree.Element) -> None:
    uninstall = _set_property(wxs, "SirrUninstall")
    assert ('-File "[LocalAppDataFolder]Programs\\SIRR\\setup\\install.ps1" -Uninstall -Msi '
            '-Target "[LocalAppDataFolder]Programs\\SIRR"') in uninstall
    custom = _custom(wxs, "SirrUninstall")
    assert custom.get("Before") == "RemoveFiles"
    # Not when a newer or older MSI replaces this one, and not when install.ps1 removes the registration.
    assert custom.get("Condition") == 'REMOVE~="ALL" AND NOT UPGRADINGPRODUCTCODE AND NOT SIRRSCRIPT'
    for name in ("SirrInstall", "SirrCleanStage"):
        assert _custom(wxs, name).get("Condition") == 'NOT (REMOVE~="ALL")'


def test_the_msi_version(tmp_path: Path) -> None:
    (tmp_path / "VERSION").write_text("1.0.8\n")
    assert build_msi.package_version(tmp_path) == "1.0.8"
    for version in ("1.0", "1.0.8rc1", "256.0.0", "1.0.70000"):
        (tmp_path / "VERSION").write_text(version + "\n")
        with pytest.raises(SystemExit):
            build_msi.package_version(tmp_path)


def test_the_wix_command(tmp_path: Path) -> None:
    command = build_msi.wix_command(tmp_path / "package", tmp_path / "sirr.msi", "1.0.8")
    assert command[:3] == ["wix", "build", str(WXS)]
    assert ["-arch", "x64"] == command[3:5] and "WixToolset.Util.wixext" in command
    assert f"Package={tmp_path / 'package'}" in command and "Version=1.0.8" in command
    assert command[-2:] == ["-o", str(tmp_path / "sirr.msi")]


@pytest.mark.skipif(sys.platform == "win32", reason="checks the message off Windows")
def test_building_says_it_needs_windows() -> None:
    with pytest.raises(SystemExit, match="Windows only"):
        build_msi.main([])


def test_the_workflow_runs_only_for_the_installers() -> None:
    text = WORKFLOW.read_text(encoding="utf-8")
    assert "workflow_dispatch:" in text and "push:" not in text
    paths = text[text.index("paths:"):text.index("permissions:")]
    for path in ('"packaging/**"', '"scripts/build_*.py"', '".github/workflows/installers.yml"'):
        assert path in paths
    assert "dotnet tool install --global wix --version 5.0.2" in text
    assert "WixToolset.Util.wixext/5.0.2" in text and "check-installers.ps1" in text
