"""Render the selected SVG figures to PDF (vector, embedded fonts) and PNG (300 DPI).

Usage (project root)::

    python academic-final-package/scripts/render_figures.py [--only fig06,fig07]

Uses the locally installed Microsoft Edge in headless mode (no network, no extra package):

* PDF: ``--print-to-pdf`` of an HTML page whose ``@page`` size equals the figure size, so the
  text stays vector text with embedded font subsets;
* PNG: ``--screenshot`` with device scale factor 3.125 (96 CSS px/in x 3.125 = 300 px/in); a
  ``pHYs`` chunk recording 300 DPI is added afterwards.

The SVG source is copied unchanged next to the PDF/PNG in figures/selected/.
"""

from __future__ import annotations

import math
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import zlib
from pathlib import Path

PKG = Path(__file__).resolve().parents[1]
SOURCE = PKG / "figures" / "source"
SELECTED = PKG / "figures" / "selected"
EDGE_CANDIDATES = [
    Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
    Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"),
]
SELECTION = [
    "fig01_system_architecture",
    "fig02_repair_workflow",
    "fig04_context_builder",
    "fig05_security_guardrails",
    "fig06_retry_strategy_comparison",
    "fig07_model_performance",
    "fig08_synthetic_real_generalization",
    "fig09_latency_distribution",
    "fig11_repair_stage_analysis",
    "fig12_failure_taxonomy",
]
SCALE = 3.125  # 300 DPI


def edge() -> Path:
    for p in EDGE_CANDIDATES:
        if p.is_file():
            return p
    raise SystemExit("Microsoft Edge not found; cannot render")


def size_pt(svg: str) -> tuple[float, float]:
    m = re.search(r"width='([\d.]+)pt' height='([\d.]+)pt'", svg)
    if not m:
        raise ValueError("svg without pt size")
    return float(m.group(1)), float(m.group(2))


def add_phys(png: Path, dpi: int = 300) -> None:
    data = png.read_bytes()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError(f"{png} is not a PNG")
    out = bytearray(data[:8])
    pos = 8
    inserted = False
    ppm = round(dpi / 0.0254)
    while pos < len(data):
        length = struct.unpack(">I", data[pos : pos + 4])[0]
        ctype = data[pos + 4 : pos + 8]
        chunk = data[pos : pos + 12 + length]
        pos += 12 + length
        if ctype == b"pHYs":
            continue  # replaced below
        out += chunk
        if ctype == b"IHDR" and not inserted:
            body = struct.pack(">IIB", ppm, ppm, 1)
            out += struct.pack(">I", len(body)) + b"pHYs" + body
            out += struct.pack(">I", zlib.crc32(b"pHYs" + body) & 0xFFFFFFFF)
            inserted = True
    png.write_bytes(bytes(out))


def png_size(png: Path) -> tuple[int, int]:
    data = png.read_bytes()
    return struct.unpack(">II", data[16:24])


def render(name: str, exe: Path, tmp: Path) -> dict[str, object]:
    svg_path = SOURCE / f"{name}.svg"
    svg = svg_path.read_text("utf-8")
    w, h = size_pt(svg)
    body = svg.split("?>", 1)[1] if svg.startswith("<?xml") else svg
    html = (
        "<!DOCTYPE html><html><head><meta charset='utf-8'><style>"
        f"@page{{size:{w}pt {h}pt;margin:0}}html,body{{margin:0;padding:0;background:white}}"
        "svg{display:block}</style></head><body>" + body + "</body></html>"
    )
    page = tmp / f"{name}.html"
    page.write_text(html, "utf-8")
    url = page.resolve().as_uri()
    SELECTED.mkdir(parents=True, exist_ok=True)
    pdf = SELECTED / f"{name}.pdf"
    png = SELECTED / f"{name}.png"
    common = [str(exe), "--headless", "--disable-gpu", "--no-first-run", "--disable-extensions",
              f"--user-data-dir={tmp / 'profile'}"]  # fmt: skip
    subprocess.run(common + ["--no-pdf-header-footer", f"--print-to-pdf={pdf}", url],
                   check=True, capture_output=True, timeout=120)  # fmt: skip
    css_w, css_h = math.ceil(w * 96 / 72), math.ceil(h * 96 / 72)
    subprocess.run(common + ["--hide-scrollbars", f"--force-device-scale-factor={SCALE}",
                             f"--window-size={css_w},{css_h}", f"--screenshot={png}", url],
                   check=True, capture_output=True, timeout=120)  # fmt: skip
    add_phys(png)
    shutil.copyfile(svg_path, SELECTED / f"{name}.svg")
    px = png_size(png)
    return {"name": name, "width_pt": w, "height_pt": h, "width_in": round(w / 72, 3),
            "png_px": px, "png_dpi": round(px[0] / (w / 72))}  # fmt: skip


def main() -> int:
    only = None
    if "--only" in sys.argv:
        only = set(sys.argv[sys.argv.index("--only") + 1].split(","))
    exe = edge()
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        for name in SELECTION:
            if only and not any(name.startswith(o) for o in only):
                continue
            if not (SOURCE / f"{name}.svg").is_file():
                print(f"missing source {name}")
                continue
            print(render(name, exe, tmp))
    return 0


if __name__ == "__main__":
    sys.exit(main())
