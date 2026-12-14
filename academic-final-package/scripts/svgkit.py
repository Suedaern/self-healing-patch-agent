"""Minimal dependency-free SVG toolkit for print-size academic figures.

Coordinates are in PostScript points (1/72 in): an IEEE column is 252 pt (3.5 in) wide, a
double column 516 pt (7.16 in). The SVG sets ``width``/``height`` in pt, so 8 units of font size
print as 8 pt.
"""

from __future__ import annotations

import math
import re
from xml.sax.saxutils import escape

FONT = "Arial, 'Liberation Sans', Helvetica, sans-serif"
INK = "#1a1a1a"
INK2 = "#4d4d4d"
GRID = "#d9d9d9"
AXIS = "#7a7a7a"
FILL = "#f4f4f2"
ACCENT = "#2a78d6"
# dataviz reference palette, fixed order (validated categorical slots)
BLUE, ORANGE, GREEN, YELLOW, PINK, DGREEN, VIOLET, RED = (
    "#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300", "#6250d6", "#e34948",
)  # fmt: skip
SINGLE_COL = 252.0
DOUBLE_COL = 516.0


def text_width(s: str, size: float) -> float:
    """Rough Arial advance estimate (good enough for layout margins)."""
    wide = sum(1 for c in s if c in "MWmw@%")
    narrow = sum(1 for c in s if c in "il.,:;|!'()[]ıI1 ")
    return size * (0.55 * (len(s) - wide - narrow) + 0.82 * wide + 0.3 * narrow)


class SVG:
    def __init__(self, width: float, height: float, title: str) -> None:
        self.w = width
        self.h = height
        self.title = title
        self.defs: list[str] = []
        self.body: list[str] = []
        self._arrow = False

    # ---------------------------------------------------------------- defs
    def hatch(self, pid: str, color: str, kind: str) -> str:
        """Pattern fill so bars stay distinguishable in black-and-white print."""
        pid = re.sub(r"[^A-Za-z0-9_-]", "_", pid)
        if kind == "solid":
            return color
        if kind == "diag":
            inner = (f"<rect width='4' height='4' fill='white'/>"
                     f"<path d='M-1,1 l2,-2 M0,4 l4,-4 M3,5 l2,-2' stroke='{color}' stroke-width='1.3'/>")  # fmt: skip
        elif kind == "dots":
            inner = (f"<rect width='4' height='4' fill='white'/>"
                     f"<circle cx='2' cy='2' r='1.05' fill='{color}'/>")  # fmt: skip
        else:  # horizontal lines
            inner = (f"<rect width='4' height='4' fill='white'/>"
                     f"<path d='M0,2 h4' stroke='{color}' stroke-width='1.2'/>")  # fmt: skip
        self.defs.append(
            f"<pattern id='{pid}' width='4' height='4' patternUnits='userSpaceOnUse'>{inner}</pattern>"
        )
        return f"url(#{pid})"

    def _arrow_def(self) -> None:
        if not self._arrow:
            self.defs.append(
                f"<marker id='ah' viewBox='0 0 8 8' refX='7.2' refY='4' markerWidth='5.5' "
                f"markerHeight='5.5' orient='auto-start-reverse'><path d='M0,0.6 L7.6,4 L0,7.4 z' "
                f"fill='{INK}'/></marker>"
            )
            self._arrow = True

    # ---------------------------------------------------------------- primitives
    def rect(self, x: float, y: float, w: float, h: float, fill: str = "none", stroke: str = "none",
             sw: float = 0.6, rx: float = 0, dash: str | None = None, tip: str | None = None) -> None:  # fmt: skip
        d = f" stroke-dasharray='{dash}'" if dash else ""
        t = f"<title>{escape(tip)}</title>" if tip else ""
        self.body.append(
            f"<rect x='{x:.2f}' y='{y:.2f}' width='{max(w, 0):.2f}' height='{max(h, 0):.2f}' rx='{rx}' "
            f"fill='{fill}' stroke='{stroke}' stroke-width='{sw}'{d}>{t}</rect>"
        )

    def line(self, x1: float, y1: float, x2: float, y2: float, stroke: str = INK, sw: float = 0.6,
             dash: str | None = None, arrow: bool = False) -> None:  # fmt: skip
        d = f" stroke-dasharray='{dash}'" if dash else ""
        a = ""
        if arrow:
            self._arrow_def()
            a = " marker-end='url(#ah)'"
        self.body.append(
            f"<line x1='{x1:.2f}' y1='{y1:.2f}' x2='{x2:.2f}' y2='{y2:.2f}' stroke='{stroke}' "
            f"stroke-width='{sw}'{d}{a}/>"
        )

    def path(self, d: str, stroke: str = INK, sw: float = 0.6, fill: str = "none", arrow: bool = False,
             dash: str | None = None) -> None:  # fmt: skip
        a = ""
        if arrow:
            self._arrow_def()
            a = " marker-end='url(#ah)'"
        ds = f" stroke-dasharray='{dash}'" if dash else ""
        self.body.append(
            f"<path d='{d}' stroke='{stroke}' stroke-width='{sw}' fill='{fill}'{a}{ds}/>"
        )

    def text(self, x: float, y: float, s: str, size: float = 8, color: str = INK, anchor: str = "start",
             weight: str = "normal", italic: bool = False, rotate: float | None = None,
             lh: float = 1.18) -> None:  # fmt: skip
        """Text; ``\\n`` starts a new line (first baseline at ``y``)."""
        lines = s.split("\n")
        style = " font-style='italic'" if italic else ""
        rot = f" transform='rotate({rotate} {x:.2f} {y:.2f})'" if rotate is not None else ""
        if len(lines) == 1:
            self.body.append(
                f"<text x='{x:.2f}' y='{y:.2f}' font-size='{size}' fill='{color}' text-anchor='{anchor}' "
                f"font-weight='{weight}'{style}{rot}>{escape(s)}</text>"
            )
            return
        spans = "".join(
            f"<tspan x='{x:.2f}' dy='{0 if i == 0 else size * lh:.2f}'>{escape(t)}</tspan>"
            for i, t in enumerate(lines)
        )
        self.body.append(
            f"<text x='{x:.2f}' y='{y:.2f}' font-size='{size}' fill='{color}' text-anchor='{anchor}' "
            f"font-weight='{weight}'{style}{rot}>{spans}</text>"
        )

    def marker(self, kind: str, x: float, y: float, r: float, fill: str, stroke: str = "white",
               sw: float = 0.6, tip: str | None = None) -> None:  # fmt: skip
        t = f"<title>{escape(tip)}</title>" if tip else ""
        if kind == "circle":
            el = f"<circle cx='{x:.2f}' cy='{y:.2f}' r='{r:.2f}'"
        elif kind == "square":
            s = r * 0.9
            el = f"<rect x='{x - s:.2f}' y='{y - s:.2f}' width='{2 * s:.2f}' height='{2 * s:.2f}'"
        elif kind == "triangle":
            s = r * 1.15
            pts = f"{x:.2f},{y - s:.2f} {x + s * 0.95:.2f},{y + s * 0.65:.2f} {x - s * 0.95:.2f},{y + s * 0.65:.2f}"
            el = f"<polygon points='{pts}'"
        else:  # diamond
            s = r * 1.15
            pts = f"{x:.2f},{y - s:.2f} {x + s:.2f},{y:.2f} {x:.2f},{y + s:.2f} {x - s:.2f},{y:.2f}"
            el = f"<polygon points='{pts}'"
        self.body.append(
            f"{el} fill='{fill}' stroke='{stroke}' stroke-width='{sw}'>{t}</{el.split()[0][1:]}>"
        )

    # ---------------------------------------------------------------- composites
    def box(self, x: float, y: float, w: float, h: float, label: str, size: float = 7.5,
            fill: str = "white", stroke: str = INK, dash: str | None = None, weight: str = "normal",
            sw: float = 0.7, rx: float = 2.5, color: str = INK) -> None:  # fmt: skip
        self.rect(x, y, w, h, fill=fill, stroke=stroke, sw=sw, rx=rx, dash=dash)
        lines = label.split("\n")
        total = size * 1.18 * (len(lines) - 1)
        self.text(
            x + w / 2, y + h / 2 - total / 2 + size * 0.36, label, size, color, "middle", weight
        )

    def diamond(
        self, cx: float, cy: float, w: float, h: float, label: str, size: float = 7
    ) -> None:
        pts = f"{cx:.2f},{cy - h / 2:.2f} {cx + w / 2:.2f},{cy:.2f} {cx:.2f},{cy + h / 2:.2f} {cx - w / 2:.2f},{cy:.2f}"
        self.body.append(
            f"<polygon points='{pts}' fill='{FILL}' stroke='{INK}' stroke-width='0.7'/>"
        )
        lines = label.split("\n")
        total = size * 1.15 * (len(lines) - 1)
        self.text(cx, cy - total / 2 + size * 0.36, label, size, INK, "middle", lh=1.15)

    def render(self) -> str:
        defs = f"<defs>{''.join(self.defs)}</defs>" if self.defs else ""
        return (
            "<?xml version='1.0' encoding='UTF-8'?>\n"
            f"<svg xmlns='http://www.w3.org/2000/svg' width='{self.w}pt' height='{self.h}pt' "
            f"viewBox='0 0 {self.w} {self.h}' font-family=\"{FONT}\" role='img'>"
            f"<title>{escape(self.title)}</title>{defs}"
            f"<rect width='{self.w}' height='{self.h}' fill='white'/>"
            + "\n".join(self.body)
            + "</svg>\n"
        )


def wrap(s: str, width: float, size: float) -> list[str]:
    """Greedy word wrap using :func:`text_width`."""
    lines: list[str] = []
    cur = ""
    for word in s.split(" "):
        cand = f"{cur} {word}".strip()
        if cur and text_width(cand, size) > width:
            lines.append(cur)
            cur = word
        else:
            cur = cand
    if cur:
        lines.append(cur)
    return lines


def nice_ticks(vmax: float, target: int = 5) -> list[float]:
    raw = vmax / max(target, 1)
    mag = 10 ** math.floor(math.log10(raw)) if raw > 0 else 1
    step = next(m * mag for m in (1, 2, 2.5, 5, 10) if m * mag >= raw)
    ticks = [0.0]
    while ticks[-1] < vmax - 1e-9:  # last tick always >= vmax
        ticks.append(round(ticks[-1] + step, 10))
    return ticks


def tr_num(x: float, digits: int = 2) -> str:
    """Turkish decimal comma."""
    return f"{x:.{digits}f}".replace(".", ",")
