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
    wix extension add --global WixToolset.UI.wixext/5.0.2

The MSI is not signed: Windows names its publisher "unknown".
"""

from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_offline_bundle import ROOT, _version  # noqa: E402

SOURCE = ROOT / "packaging" / "msi" / "sirr.wxs"
# WixQuietExec, which runs install.ps1, and the wizard WixUI_Minimal.
WIX_EXTENSIONS = ("WixToolset.Util.wixext", "WixToolset.UI.wixext")
WIX_VERSION = "5.0.2"


def package_version(package: Path) -> str:
    """The version in the package's VERSION file, which must be one an MSI can hold."""
    version = (package / "VERSION").read_text(encoding="utf-8").strip()
    match = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)", version)
    if not match or int(match[1]) > 255 or int(match[2]) > 255 or int(match[3]) > 65535:
        raise SystemExit(f"version {version!r}: an MSI needs three numbers, at most 255.255.65535")
    return version


def license_rtf(text: str) -> bytes:
    """The licence as plain RTF, for the wizard's licence page: one paragraph per line, in a
    fixed-width font as the text is laid out; \\, { and } escaped, other than ASCII as \\uN."""
    def escape(line: str) -> str:
        out = []
        for char in line.replace("\t", "    "):
            if char in "\\{}":
                out.append("\\" + char)
            elif ord(char) < 128:
                out.append(char)
            else:
                code = ord(char)
                out.extend(f"\\u{unit - 65536 if unit > 32767 else unit}?"
                           for unit in ([code] if code < 65536 else
                                        [0xD800 + ((code - 65536) >> 10), 0xDC00 + ((code - 65536) & 0x3FF)]))
        return "".join(out)

    lines = text.replace("\r\n", "\n").split("\n")
    body = "".join(escape(line) + "\\par\n" for line in lines)
    return ("{\\rtf1\\ansi\\deff0{\\fonttbl{\\f0\\fmodern Courier New;}}\n\\f0\\fs16\n" + body + "}\n").encode("ascii")


def wix_command(package: Path, msi: Path, version: str, license_file: Path) -> list[str]:
    extensions = [word for name in WIX_EXTENSIONS for word in ("-ext", name)]
    return ["wix", "build", str(SOURCE), "-arch", "x64", *extensions,
            "-d", f"Version={version}", "-d", f"Package={package}", "-d", f"LicenseRtf={license_file}",
            "-o", str(msi)]


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build the MSI installer from the Windows user package (Windows only).")
    parser.add_argument("--package", type=Path, default=ROOT / "dist" / f"sirr-{_version()}-windows-x64",
                        help="folder made by build_user_bundle.py (default: %(default)s)")
    parser.add_argument("--output", type=Path, default=ROOT / "dist", help="output directory")
    args = parser.parse_args(argv)

    if sys.platform != "win32":
        raise SystemExit("build_msi.py runs on Windows only: the WiX Toolset builds MSI files there")
    package = args.package.resolve()
    for part in ("install.ps1", "VERSION", "LICENSE", "app/python", "app/setup"):
        if not (package / part).exists():
            raise SystemExit(f"{package / part} is missing; build the package with scripts/build_user_bundle.py")
    version = package_version(package)
    if not shutil.which("wix"):
        raise SystemExit("wix was not found; install the WiX Toolset v5:\n"
                         f"  dotnet tool install --global wix --version {WIX_VERSION}\n"
                         + "".join(f"  wix extension add --global {name}/{WIX_VERSION}\n" for name in WIX_EXTENSIONS))
    msi = args.output.resolve() / f"{package.name}.msi"
    if msi.exists():
        raise SystemExit(f"{msi} already exists; remove it first")
    msi.parent.mkdir(parents=True, exist_ok=True)
    print(f"Building {msi.name} from {package}...")
    with tempfile.TemporaryDirectory() as temporary:
        # SIRR's licence, as the package has it, for the wizard's licence page.
        license_file = Path(temporary) / "LICENSE.rtf"
        license_file.write_bytes(license_rtf((package / "LICENSE").read_text(encoding="utf-8")))
        subprocess.run(wix_command(package, msi, version, license_file), check=True)
    print(f"\nMSI: {msi} ({msi.stat().st_size / 1e6:.0f} MB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
