"""
DWG conversion adapter and licensing guide.

Tooling & Licensing Investigation (for Industrial Blueprint AI):
1. ODA File Converter (Open Design Alliance):
   - License: Freeware binary redistribution (proprietary ODA terms; not open-source).
   - Accuracy: Highest fidelity for AutoCAD DWG -> DXF across R12-2018+ formats.
   - Integration: Set env var `ODA_CONVERTER_PATH` to `ODAFileConverter.exe`.
2. LibreDWG (`dwg2dxf`):
   - License: GNU GPLv3 (copyleft: invoking as an isolated external CLI subprocess avoids
     linking GPL code into proprietary Python modules, or keep commercial deployments on ODA).
   - Integration: Set env var `LIBREDWG_DWG2DXF_PATH` or put `dwg2dxf` on PATH.

This module never invents DWG geometry when a converter binary is absent; it raises a clear,
actionable error so the pipeline records an uncertainty and asks the operator to convert or configure a converter.
"""

import os
from pathlib import Path
import shutil
import subprocess
from typing import Optional


class DwgConverterNotAvailableError(RuntimeError):
    """Raised when no external DWG->DXF converter binary is configured or installed."""


def find_dwg_converter() -> Optional[tuple[str, str]]:
    """Detect available external DWG->DXF converter ('oda' or 'libredwg')."""
    oda_env = os.environ.get("ODA_CONVERTER_PATH")
    if oda_env and Path(oda_env).exists():
        return ("oda", oda_env)

    libredwg_env = os.environ.get("LIBREDWG_DWG2DXF_PATH")
    if libredwg_env and Path(libredwg_env).exists():
        return ("libredwg", libredwg_env)

    dwg2dxf_bin = shutil.which("dwg2dxf")
    if dwg2dxf_bin:
        return ("libredwg", dwg2dxf_bin)

    return None


def convert_dwg_to_dxf(source_dwg: Path, output_dir: Path) -> Path:
    """Convert an AutoCAD DWG file into DXF in output_dir without modifying the original DWG."""
    found = find_dwg_converter()
    if not found:
        raise DwgConverterNotAvailableError(
            "No DWG->DXF converter binary found. Install ODA File Converter (set ODA_CONVERTER_PATH) "
            "or LibreDWG `dwg2dxf` (GPLv3 CLI), or export the drawing to DXF/PDF before uploading."
        )

    tool_kind, bin_path = found
    output_dir.mkdir(parents=True, exist_ok=True)
    target_dxf = output_dir / f"{source_dwg.stem}.dxf"

    if tool_kind == "oda":
        # ODAFileConverter syntax: <input_dir> <output_dir> <ACAD_VER> <DXF|DWG> <recurse:0|1> <audit:0|1> [filter]
        subprocess.run(
            [
                bin_path,
                str(source_dwg.parent),
                str(output_dir),
                "ACAD2018",
                "DXF",
                "0",
                "1",
                source_dwg.name,
            ],
            check=True,
            timeout=120,
        )
    else:
        subprocess.run(
            [bin_path, "-o", str(target_dxf), str(source_dwg)],
            check=True,
            timeout=120,
        )

    if not target_dxf.exists():
        raise RuntimeError(f"DWG conversion completed but expected DXF output was not found: {target_dxf}")
    return target_dxf
