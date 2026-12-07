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
    for name, action in actions.items():
        if name == "SirrCheck":
            continue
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


def test_the_wizard_shows_sirrs_licence(wxs: ElementTree.Element) -> None:
    ui = wxs.find(".//{http://wixtoolset.org/schemas/v4/wxs/ui}WixUI")
    assert ui is not None and ui.get("Id") == "WixUI_Minimal"  # welcome with licence, progress, finish
    (variable,) = wxs.iterfind(".//wix:WixVariable", NS)
    assert (variable.get("Id"), variable.get("Value")) == ("WixUILicenseRtf", "$(var.LicenseRtf)")


def test_the_wizard_names_sirr_that_runs_before_anything_changes(wxs: ElementTree.Element) -> None:
    (custom,) = wxs.iterfind(".//wix:InstallUISequence/wix:Custom", NS)
    assert (custom.get("Action"), custom.get("Before")) == ("SirrCheck", "ExecuteAction")
    action = next(e for e in wxs.iterfind(".//wix:CustomAction", NS) if e.get("Id") == "SirrCheck")
    assert (action.get("Execute"), action.get("Return"), action.get("DllEntry")) == ("immediate", "check", "WixQuietExec")
    (command,) = [e for e in wxs.iterfind(".//wix:SetProperty", NS) if e.get("Id") == "WixQuietExecCmdLine"]
    assert command.get("Sequence") == "ui"
    value = command.get("Value") or ""
    script = '"[LocalAppDataFolder]Programs\\SIRR\\setup\\install.ps1"'
    # Only when the installed SIRR has the script; its own detection of what runs (-Check).
    assert value.startswith(f'"[System64Folder]cmd.exe" /d /c if exist {script} ')
    assert value.endswith(f'-File {script} -Check -Target "[LocalAppDataFolder]Programs\\SIRR"')


def test_the_licence_as_rtf() -> None:
    rtf = build_msi.license_rtf("GNU {GPL}\r\n\tC:\\path \u00e9\U0001f600\n").decode("ascii")
    assert rtf.startswith("{\\rtf1\\ansi") and rtf.endswith("}\n")
    assert "GNU \\{GPL\\}\\par\n" in rtf
    assert "    C:\\\\path \\u233?\\u-10179?\\u-8704?\\par\n" in rtf
    licence = build_msi.license_rtf((PROJECT_ROOT / "LICENSE").read_text(encoding="utf-8")).decode("ascii")
    assert "GNU GENERAL PUBLIC LICENSE" in licence and licence.count("{") - licence.count("\\{") == \
        licence.count("}") - licence.count("\\}")


def test_the_msi_version(tmp_path: Path) -> None:
    (tmp_path / "VERSION").write_text("1.0.8\n")
    assert build_msi.package_version(tmp_path) == "1.0.8"
    for version in ("1.0", "1.0.8rc1", "256.0.0", "1.0.70000"):
        (tmp_path / "VERSION").write_text(version + "\n")
        with pytest.raises(SystemExit):
            build_msi.package_version(tmp_path)


def test_the_wix_command(tmp_path: Path) -> None:
    command = build_msi.wix_command(tmp_path / "package", tmp_path / "sirr.msi", "1.0.8", tmp_path / "L.rtf")
    assert command[:3] == ["wix", "build", str(WXS)]
    assert ["-arch", "x64"] == command[3:5]
    assert ["-ext", "WixToolset.Util.wixext", "-ext", "WixToolset.UI.wixext"] == command[5:9]
    assert f"LicenseRtf={tmp_path / 'L.rtf'}" in command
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
    assert "WixToolset.Util.wixext/5.0.2" in text and "WixToolset.UI.wixext/5.0.2" in text
    assert "check-installers.ps1" in text


def test_no_powershell_script_has_a_variable_followed_by_a_colon_in_a_string() -> None:
    """``"... $Again:"`` is a parse error in PowerShell (it reads a drive name): ``${Again}:``.
    The first run on Windows stopped on it; the log name of msiexec must not hold a slash either."""
    import re
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent / "packaging"
    scopes = ("env", "script", "global", "local", "private", "using", "function", "variable")
    for script in sorted(root.rglob("*.ps1")):
        for number, line in enumerate(script.read_text(encoding="utf-8").splitlines(), 1):
            for name in re.findall(r"\$([A-Za-z_][A-Za-z0-9_]*):(?!:)", line):
                assert name.lower() in scopes, f"{script.name}:{number}: ${name}: needs ${{{name}}}:"
    check = (root / "msi" / "check-installers.ps1").read_text(encoding="utf-8")
    assert '$Action.TrimStart("/")' in check
