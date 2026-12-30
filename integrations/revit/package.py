"""Build the add-in for each Revit version and pack one zip per version.

    python integrations/revit/package.py [2025 2026 ...]

Needs the .NET SDK 10 (it builds the .NET 8 and .NET Framework 4.8 versions too).
The zips go to ``integrations/revit/dist``; each one is unpacked as it is into
``%AppData%\\Autodesk\\Revit\\Addins\\<version>``.
"""

from __future__ import annotations

import subprocess
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
VERSIONS = ("2023", "2024", "2025", "2026", "2027")
MANIFEST = "OpenSeesStudio.addin"
FOLDER = "OpenSeesStudio"
ASSEMBLY = "OpenSeesStudio.Revit.dll"


def package(version: str) -> Path:
    """Build for one Revit version and return its zip."""
    subprocess.run(
        ["dotnet", "build", "-c", "Release", f"-p:RevitVersion={version}", "--nologo", "-v", "q"],
        cwd=HERE,
        check=True,
    )
    target = HERE / "dist" / f"OpenSeesStudio-Revit{version}.zip"
    target.parent.mkdir(exist_ok=True)
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as bundle:
        bundle.write(HERE / MANIFEST, MANIFEST)
        bundle.write(HERE / "bin" / version / FOLDER / ASSEMBLY, f"{FOLDER}/{ASSEMBLY}")
    return target


def main(versions: list[str]) -> int:
    unknown = [v for v in versions if v not in VERSIONS]
    if unknown:
        print(f"No add-in for Revit {', '.join(unknown)}: only {', '.join(VERSIONS)}.")
        return 2
    for version in versions or VERSIONS:
        print(package(version))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
