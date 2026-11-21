# ruff: noqa: RUF001, E501 - Turkish labels and long table headers of the paper outputs are intentional
"""Dependency-free SVG figures of the final experiments (reads final_analysis.py outputs and the
host samples; NO model call). Every figure has a table equivalent in tables.md.

Usage (project root)::

    python experiments/final-results/scripts/final_figures.py <results_dir> <figures_dir> [host]
"""

from __future__ import annotations

import csv
import json
import sys
from datetime import datetime
from html import escape
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
HOST = ROOT / "data" / "benchmarks" / "shpa-final-host" / "host_samples.jsonl"
# reference palette of the dataviz method (light mode, validated order; slots 1-3 all-pairs safe)
SURFACE, INK, INK2, GRID = "#fcfcfb", "#0b0b0b", "#52514e", "#e4e3df"
SLOTS = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300", "#6250d6", "#e34948"]
ARM_COLOR = {"A": SLOTS[0], "B": SLOTS[1], "C": SLOTS[2]}
FAMILIES = [  # fixed order -> fixed slot (colour follows the entity)
    ("repaired", "doğrulanmış onarım"),
    ("test_failure", "test başarısız"),
    ("patch_apply_failed", "yama uygulanamadı"),
    ("invalid_patch", "geçersiz yama"),
    ("schema_invalid", "şema geçersiz"),
    ("model_declined", "model reddetti"),
    ("llm_limit", "çıktı sınırı"),
    ("other", "sınıflandırıcı reddi / diğer"),
]
MODEL_LABEL = {"qwen2.5-3b": "3B", "qwen2.5-7b": "7B"}
PHASE_LABEL = {"pilot": "Geliştirme pilotu", "eval": "Bağımsız değerlendirme"}
FONT = "font-family='Helvetica, Arial, sans-serif'"


def svg(width: int, height: int, body: list[str], title: str) -> str:
    return (
        f"<svg xmlns='http://www.w3.org/2000/svg' width='{width}' height='{height}' "
        f"viewBox='0 0 {width} {height}' role='img' {FONT}>\n"
        f"<title>{escape(title)}</title>\n"
        f"<rect width='{width}' height='{height}' fill='{SURFACE}'/>\n"
        + "\n".join(body)
        + "\n</svg>\n"
    )


def text(x: float, y: float, s: str, size: int = 12, color: str = INK, anchor: str = "start",
         weight: str = "normal") -> str:  # fmt: skip
    return (
        f"<text x='{x:.1f}' y='{y:.1f}' font-size='{size}' fill='{color}' "
        f"text-anchor='{anchor}' font-weight='{weight}'>{escape(s)}</text>"
    )


def load_rows(results: Path) -> list[dict[str, str]]:
    with (results / "trials_long.csv").open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def outcome_figure(rows: list[dict[str, str]], phase: str) -> str:
    """Stacked horizontal bars: outcome family of the supported trials per arm x model."""
    sup = [r for r in rows if r["phase"] == phase and r["supported"] == "True"]
    groups = [(a, m) for a in "ABC" for m in MODEL_LABEL]
    known = {f for f, _ in FAMILIES}
    n_max = max((sum(1 for r in sup if r["arm"] == a and r["model_key"] == m) for a, m in groups),
                default=1)  # fmt: skip
    left, top, bar_h, gap, width = 120, 70, 22, 12, 460
    unit = width / max(n_max, 1)
    body = [text(20, 28, f"{PHASE_LABEL[phase]}: desteklenen denemelerin sonucu (kol × model)",
                 15, weight="bold"),
            text(20, 48, "Her blok bir deneme; renk = sonuç ailesi (outcome-taxonomy-v1)", 12, INK2)]  # fmt: skip
    for i, (arm, model) in enumerate(groups):
        y = top + i * (bar_h + gap)
        body.append(text(left - 10, y + bar_h * 0.7, f"{arm} · {MODEL_LABEL[model]}", 12,
                         anchor="end"))  # fmt: skip
        x = float(left)
        cell = [r for r in sup if r["arm"] == arm and r["model_key"] == model]
        for slot, (family, label) in enumerate(FAMILIES):
            k = sum(1 for r in cell if (r["outcome_family"] if r["outcome_family"] in known
                                         else "other") == family)  # fmt: skip
            if not k:
                continue
            w = k * unit
            body.append(
                f"<rect x='{x + 1:.1f}' y='{y}' width='{max(w - 2, 1):.1f}' height='{bar_h}' "
                f"rx='3' fill='{SLOTS[slot]}'><title>{arm} {MODEL_LABEL[model]}: {label} = {k}"
                f"</title></rect>"
            )
            if w >= 18:
                body.append(text(x + w / 2, y + bar_h * 0.7, str(k), 11, SURFACE, "middle", "bold"))
            x += w
        body.append(text(x + 8, y + bar_h * 0.7, f"n={len(cell)}", 11, INK2))
    # legend (always present; identity never colour-alone: counts are written on the bars)
    ly = top + len(groups) * (bar_h + gap) + 16
    present = {r["outcome_family"] if r["outcome_family"] in known else "other" for r in sup}
    lx = 20.0
    for slot, (family, label) in enumerate(FAMILIES):
        if family not in present:
            continue
        item_w = 24 + 6.6 * len(label)
        if lx + item_w > 630:  # wrap the legend instead of overflowing the canvas
            lx, ly = 20.0, ly + 20
        body.append(
            f"<rect x='{lx:.1f}' y='{ly}' width='12' height='12' rx='2' fill='{SLOTS[slot]}'/>"
        )
        body.append(text(lx + 17, ly + 10, label, 11, INK2))
        lx += item_w
    return svg(640, ly + 34, body, f"{PHASE_LABEL[phase]} sonuç dağılımı")


def latency_figure(rows: list[dict[str, str]]) -> str:
    """Strip plot of trial duration (supported trials), one panel per phase x model."""
    panels = [(p, m) for p in PHASE_LABEL for m in MODEL_LABEL]
    sup = [r for r in rows if r["supported"] == "True"]
    pw, ph, left, top = 270, 210, 60, 70
    body = [text(20, 28, "Deneme süresi (desteklenen denemeler, saniye)", 15, weight="bold"),
            text(20, 48, "Nokta = deneme; çizgi = medyan; ayrı ölçekler. ~0 s: LLM'den önce "
                 "sınıflandırıcı reddi.", 12, INK2)]  # fmt: skip
    for i, (phase, model) in enumerate(panels):
        ox = left + (i % 2) * (pw + 70)
        oy = top + (i // 2) * (ph + 60)
        vals = [float(r["trial_s"]) for r in sup if r["phase"] == phase and r["model_key"] == model]
        body.append(text(ox, oy - 8, f"{PHASE_LABEL[phase]} · {MODEL_LABEL[model]}", 12,
                         weight="bold"))  # fmt: skip
        if not vals:
            body.append(text(ox + 10, oy + ph / 2, "veri yok", 12, INK2))
            continue
        vmax = max(vals) * 1.1
        step = nice_step(vmax)
        tick = 0.0
        while tick <= vmax:
            y = oy + ph - tick / vmax * ph
            body.append(
                f"<line x1='{ox}' x2='{ox + pw}' y1='{y:.1f}' y2='{y:.1f}' stroke='{GRID}'/>"
            )
            body.append(text(ox - 6, y + 4, f"{tick:.0f}", 10, INK2, "end"))
            tick += step
        for j, arm in enumerate("ABC"):
            cx = ox + (j + 0.5) * pw / 3
            arm_vals = sorted(float(r["trial_s"]) for r in sup if r["phase"] == phase
                              and r["model_key"] == model and r["arm"] == arm)  # fmt: skip
            for k, v in enumerate(arm_vals):
                jitter = (k - (len(arm_vals) - 1) / 2) * 7
                y = oy + ph - v / vmax * ph
                body.append(
                    f"<circle cx='{cx + jitter:.1f}' cy='{y:.1f}' r='5' fill='{ARM_COLOR[arm]}' "
                    f"stroke='{SURFACE}' stroke-width='2'><title>{arm} {MODEL_LABEL[model]}: "
                    f"{v:.0f} s</title></circle>"
                )
            if arm_vals:
                med = (
                    arm_vals[len(arm_vals) // 2]
                    if len(arm_vals) % 2
                    else (arm_vals[len(arm_vals) // 2 - 1] + arm_vals[len(arm_vals) // 2]) / 2
                )
                y = oy + ph - med / vmax * ph
                body.append(f"<line x1='{cx - 22:.1f}' x2='{cx + 22:.1f}' y1='{y:.1f}' "
                            f"y2='{y:.1f}' stroke='{INK}' stroke-width='2'/>")  # fmt: skip
            body.append(text(cx, oy + ph + 16, f"Kol {arm}", 11, INK2, "middle"))
    return svg(left + 2 * pw + 100, top + 2 * (ph + 60) + 10, body, "Deneme süreleri")


def nice_step(vmax: float) -> float:
    for s in (10, 20, 50, 100, 200, 250, 500, 1000, 2000, 5000):
        if vmax / s <= 6:
            return float(s)
    return 10000.0


def host_figure(results: dict[str, Any], host: Path) -> str:
    """Two panels on a shared time axis: available RAM (with the 768 MiB guard) and GPU memory.
    Two separate y-scales in two panels (never a dual axis)."""
    samples = [json.loads(x) for x in host.read_text("utf-8").splitlines() if x.strip()]
    runs = [(phase, arm, run) for phase, p in results["phases"].items()
            for arm, run in p["runs"].items()]  # fmt: skip
    if not runs or not samples:
        return svg(400, 80, [text(20, 40, "veri yok")], "Kaynak kullanımı")
    t0 = min(datetime.fromisoformat(r["started_at"]) for _, _, r in runs)
    t1 = max(datetime.fromisoformat(r["finished_at"]) for _, _, r in runs)

    def ts(x: dict[str, Any]) -> datetime:
        return datetime.fromisoformat(x["ts"][:26] + "+00:00")

    pts = [x for x in samples if t0 <= ts(x) <= t1]
    span = max((t1 - t0).total_seconds(), 1.0)
    left, width, top, ph, gap = 70, 760, 70, 150, 50
    body = [text(20, 28, "Kaynak kullanımı (1 s örnekleme; gölgeli bant = deney oturumu)", 15,
                 weight="bold"),
            text(20, 48, f"Başlangıç {t0:%Y-%m-%d %H:%M} UTC; yatay eksen = geçen dakika", 12,
                 INK2)]  # fmt: skip
    panels = [
        ("Kullanılabilir RAM (MiB)", [(ts(x), x["mem_available_kb"] / 1024) for x in pts
                                      if x.get("mem_available_kb")], 768.0),
        ("GPU belleği kullanımı (MiB, 4096 toplam)",
         [(ts(x), float(x["gpu"]["memory_used_mib"])) for x in pts
          if x.get("gpu") and x["gpu"].get("memory_used_mib") is not None], None),
    ]  # fmt: skip
    for i, (label, series, threshold) in enumerate(panels):
        oy = top + i * (ph + gap)
        body.append(text(left, oy - 8, label, 12, weight="bold"))
        vmax = max([v for _, v in series] + [threshold or 0, 1]) * 1.05
        for phase, arm, run in runs:
            x0 = (
                left
                + (datetime.fromisoformat(run["started_at"]) - t0).total_seconds() / span * width
            )
            x1 = (
                left
                + (datetime.fromisoformat(run["finished_at"]) - t0).total_seconds() / span * width
            )
            body.append(f"<rect x='{x0:.1f}' y='{oy}' width='{max(x1 - x0, 1):.1f}' height='{ph}' "
                        f"fill='{GRID}' opacity='0.45'/>")  # fmt: skip
            if i == 0:
                tag = ("P" if phase == "pilot" else "D") + arm
                body.append(text((x0 + x1) / 2, oy + 12, tag, 10, INK2, "middle"))
        step = nice_step(vmax) if vmax > 60 else 10.0
        tick = 0.0
        while tick <= vmax:
            y = oy + ph - tick / vmax * ph
            body.append(f"<line x1='{left}' x2='{left + width}' y1='{y:.1f}' y2='{y:.1f}' "
                        f"stroke='{GRID}' stroke-width='0.6'/>")  # fmt: skip
            body.append(text(left - 6, y + 4, f"{tick:.0f}", 10, INK2, "end"))
            tick += step * (2 if vmax / step > 6 else 1)
        if threshold is not None:
            y = oy + ph - threshold / vmax * ph
            body.append(f"<line x1='{left}' x2='{left + width}' y1='{y:.1f}' y2='{y:.1f}' "
                        f"stroke='{INK}' stroke-dasharray='4 3' stroke-width='1'/>")  # fmt: skip
            body.append(text(left + width - 4, y - 4, "bellek koruması eşiği 768 MiB", 10, INK,
                             "end"))  # fmt: skip
        path = " ".join(
            f"{'M' if k == 0 else 'L'}{left + (t - t0).total_seconds() / span * width:.1f},"
            f"{oy + ph - v / vmax * ph:.1f}"
            for k, (t, v) in enumerate(series)
        )
        body.append(f"<path d='{path}' fill='none' stroke='{SLOTS[0]}' stroke-width='1.2'/>")
    oy = top + 2 * (ph + gap) - gap
    minutes = span / 60
    step = nice_step(minutes) if minutes > 60 else 10.0
    m = 0.0
    while m <= minutes:
        x = left + m * 60 / span * width
        body.append(text(x, oy + 16, f"{m:.0f}", 10, INK2, "middle"))
        m += step
    body.append(text(left + width / 2, oy + 34, "dakika", 11, INK2, "middle"))
    body.append(text(20, oy + 52, "P = geliştirme pilotu, D = bağımsız değerlendirme; harf = kol.",
                     10, INK2))  # fmt: skip
    return svg(left + width + 30, oy + 64, body, "Kaynak kullanımı")


def prompt_figure(rows: list[dict[str, str]]) -> str:
    """Largest exact full prompt per trial (prompt-diag-v1) against 6144 and num_ctx 8192."""
    data = [r for r in rows if r["max_exact_prompt_tokens"]]
    left, top, width, rh = 160, 70, 520, 26
    groups = [(p, a) for p in PHASE_LABEL for a in "ABC"]
    vmax = max([float(r["max_exact_prompt_tokens"]) for r in data] + [8192]) * 1.05
    body = [text(20, 28, "Denemedeki en büyük tam istem (yerel tokenizer, token)", 15,
                 weight="bold"),
            text(20, 48, "Nokta = bir deneme (daire 3B, kare 7B). Kesik çizgiler: B/C bütçesi 6144 "
                 "ve num_ctx 8192.", 12, INK2)]  # fmt: skip
    h = len(groups) * rh
    for limit, label in ((6144, "6144"), (8192, "num_ctx 8192")):
        x = left + limit / vmax * width
        body.append(f"<line x1='{x:.1f}' x2='{x:.1f}' y1='{top - 6}' y2='{top + h}' stroke='{INK}' "
                    f"stroke-dasharray='4 3'/>")  # fmt: skip
        body.append(text(x, top + h + 16, label, 10, INK, "middle"))
    for i, (phase, arm) in enumerate(groups):
        y = top + i * rh + rh / 2
        body.append(text(left - 10, y + 4, f"{PHASE_LABEL[phase].split()[0]} · Kol {arm}", 11,
                         anchor="end"))  # fmt: skip
        body.append(
            f"<line x1='{left}' x2='{left + width}' y1='{y:.1f}' y2='{y:.1f}' stroke='{GRID}'/>"
        )
        for r in data:
            if r["phase"] != phase or r["arm"] != arm:
                continue
            v = float(r["max_exact_prompt_tokens"])
            x = left + v / vmax * width
            tip = f"<title>{arm} {MODEL_LABEL[r['model_key']]} {r['case_id']}: {v:.0f}</title>"
            if r["model_key"] == "qwen2.5-3b":
                body.append(f"<circle cx='{x:.1f}' cy='{y - 4:.1f}' r='5' fill='{ARM_COLOR[arm]}' "
                            f"stroke='{SURFACE}' stroke-width='2'>{tip}</circle>")  # fmt: skip
            else:
                body.append(f"<rect x='{x - 5:.1f}' y='{y:.1f}' width='10' height='10' "
                            f"fill='{ARM_COLOR[arm]}' stroke='{SURFACE}' stroke-width='2'>{tip}"
                            f"</rect>")  # fmt: skip
    return svg(left + width + 40, top + h + 36, body, "Tam istem boyutları")


def main() -> int:
    results_dir, figures = Path(sys.argv[1]), Path(sys.argv[2])
    host = Path(sys.argv[3]) if len(sys.argv) > 3 else HOST
    figures.mkdir(parents=True, exist_ok=True)
    rows = load_rows(results_dir)
    results = json.loads((results_dir / "results.json").read_text("utf-8"))
    out = {f"fig1_outcomes_{p}.svg": outcome_figure(rows, p) for p in results["phases"]}
    out["fig2_trial_duration.svg"] = latency_figure(rows)
    out["fig3_host_resources.svg"] = host_figure(results, host)
    out["fig4_prompt_tokens.svg"] = prompt_figure(rows)
    for name, content in out.items():
        (figures / name).write_text(content, "utf-8", newline="\n")
        print(figures / name)
    return 0


if __name__ == "__main__":
    sys.exit(main())
