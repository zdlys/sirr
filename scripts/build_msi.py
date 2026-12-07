"""Build the MSI installer of SIRR for Windows from the Windows user package. Windows only.

Usage:
    python scripts/build_msi.py [--package dist/sirr-<version>-windows-x64] [--output dist]

First build the package with scripts/build_user_bundle.py: this script takes the folder it
makes (the one it zips) and makes ``<output>/sirr-<version>-windows-x64.msi`` next to the zip.
The MSI carries that folder and runs its install.ps1 (packaging/msi/sirr.wxs), so that both
installers make the same installation.

Needs Windows, the .NET SDK and the WiX Toolset v5, which is a .NET tool (network access is
needed only to get it)::

    dotnet tool install --global wix --version 5.0.2
    wix extension add --global WixToolset.Util.wixext/5.0.2

The MSI is not signed: Windows names its publisher "unknown".
"""

from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_offline_bundle import ROOT, _version  # noqa: E402

SOURCE = ROOT / "packaging" / "msi" / "sirr.wxs"
WIX_EXTENSION = "WixToolset.Util.wixext"  # WixQuietExec, which runs install.ps1


def package_version(package: Path) -> str:
    """The version in the package's VERSION file, which must be one an MSI can hold."""
    version = (package / "VERSION").read_text(encoding="utf-8").strip()
    match = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)", version)
    if not match or int(match[1]) > 255 or int(match[2]) > 255 or int(match[3]) > 65535:
        raise SystemExit(f"version {version!r}: an MSI needs three numbers, at most 255.255.65535")
    return version


def wix_command(package: Path, msi: Path, version: str) -> list[str]:
    return ["wix", "build", str(SOURCE), "-arch", "x64", "-ext", WIX_EXTENSION,
            "-d", f"Version={version}", "-d", f"Package={package}", "-o", str(msi)]


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build the MSI installer from the Windows user package (Windows only).")
    parser.add_argument("--package", type=Path, default=ROOT / "dist" / f"sirr-{_version()}-windows-x64",
                        help="folder made by build_user_bundle.py (default: %(default)s)")
    parser.add_argument("--output", type=Path, default=ROOT / "dist", help="output directory")
    args = parser.parse_args(argv)

    if sys.platform != "win32":
        raise SystemExit("build_msi.py runs on Windows only: the WiX Toolset builds MSI files there")
    package = args.package.resolve()
    for part in ("install.ps1", "VERSION", "app/python", "app/setup"):
        if not (package / part).exists():
            raise SystemExit(f"{package / part} is missing; build the package with scripts/build_user_bundle.py")
    version = package_version(package)
    if not shutil.which("wix"):
        raise SystemExit("wix was not found; install the WiX Toolset v5:\n"
                         "  dotnet tool install --global wix --version 5.0.2\n"
                         f"  wix extension add --global {WIX_EXTENSION}/5.0.2")
    msi = args.output.resolve() / f"{package.name}.msi"
    if msi.exists():
        raise SystemExit(f"{msi} already exists; remove it first")
    msi.parent.mkdir(parents=True, exist_ok=True)
    print(f"Building {msi.name} from {package}...")
    subprocess.run(wix_command(package, msi, version), check=True)
    print(f"\nMSI: {msi} ({msi.stat().st_size / 1e6:.0f} MB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
