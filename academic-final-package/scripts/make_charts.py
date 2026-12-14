"""Data figures of the FAZ 9 package (fig06-fig09, fig11, fig12) from data/figure_data/*.csv.

Usage (project root)::

    python academic-final-package/scripts/make_charts.py

Reads only the CSV files written by build_data.py and writes editable SVG sources to
figures/source/. NO model call, no archive access.
"""

from __future__ import annotations

import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from common import FIG_DATA, PKG, five_numbers, read_csv
from svgkit import (
    AXIS,
    BLUE,
    DOUBLE_COL,
    GREEN,
    GRID,
    INK,
    INK2,
    ORANGE,
    SINGLE_COL,
    SVG,
    nice_ticks,
    text_width,
    tr_num,
)

OUT = PKG / "figures" / "source"
STRATS = [("single", "Tek", BLUE, "solid", "circle"),
          ("retry_no_feedback", "YD", ORANGE, "diag", "square"),
          ("retry_with_feedback", "YD+GB", GREEN, "dots", "triangle")]  # fmt: skip
MODELS = [
    ("qwen2.5-3b", "3B", BLUE, "solid", "circle"),
    ("qwen2.5-7b", "7B", ORANGE, "diag", "square"),
]


def save(svg: SVG, name: str) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"{name}.svg").write_text(svg.render(), "utf-8", newline="\n")
    print(OUT / f"{name}.svg")


def y_axis(s: SVG, x: float, y0: float, h: float, vmax: float, ticks: list[float], width: float,
           fmt_tick=lambda t: tr_num(t, 1), label: str | None = None) -> None:  # fmt: skip
    for t in ticks:
        y = y0 + h - t / vmax * h
        s.line(x, y, x + width, y, GRID, 0.4)
        s.text(x - 3, y + 2.5, fmt_tick(t), 7, INK2, "end")
    s.line(x, y0 + h, x + width, y0 + h, AXIS, 0.6)
    if label:
        s.text(x - 24, y0 + h / 2, label, 7.5, INK2, "middle", rotate=-90)


def rate_panel(s: SVG, x0: float, y0: float, w: float, h: float, groups: list[tuple[str, str]],
               series: list[tuple[str, str, str, str, str]], values: dict[tuple[str, str], tuple[int, int]],
               vmax: float, title: str) -> None:  # fmt: skip
    """Grouped bars (zero baseline) with the success count k printed above every bar."""
    s.text(x0 - 30, y0 - 8, title, 8, INK, weight="bold")
    ticks = nice_ticks(vmax, 5)
    vmax = ticks[-1]
    y_axis(s, x0, y0, h, vmax, ticks, w, label="Oran")
    gw = w / len(groups)
    bw = min(16.0, gw * 0.75 / len(series))
    fills = {key: s.hatch(f"p_{title[:3]}_{key}", color, kind) for key, _, color, kind, _ in series}
    for gi, (gkey, glabel) in enumerate(groups):
        cx = x0 + gw * (gi + 0.5)
        start = cx - bw * len(series) / 2
        for si, (skey, slabel, color, _, _) in enumerate(series):
            k, n = values[(skey, gkey)]
            rate = k / n
            bh = rate / vmax * h
            bx = start + si * bw
            s.rect(bx + 0.6, y0 + h - bh, bw - 1.2, bh, fill=fills[skey], stroke=color, sw=0.7,
                   tip=f"{slabel} {glabel}: {k}/{n} = {tr_num(rate, 3)}")  # fmt: skip
            s.text(bx + bw / 2, y0 + h - bh - 2.5, str(k), 6.8, INK, "middle")
        s.text(cx, y0 + h + 9, glabel, 7.5, INK, "middle")


def legend(s: SVG, x: float, y: float, series: list[tuple[str, str, str, str, str]], prefix: str,
           extra: str = "") -> float:  # fmt: skip
    for key, label, color, kind, _ in series:
        fill = s.hatch(f"lg_{prefix}_{key}", color, kind)
        s.rect(x, y - 6.5, 9, 7, fill=fill, stroke=color, sw=0.7)
        s.text(x + 12, y, label, 7.5)
        x += 18 + text_width(label, 7.5)
    if extra:
        s.text(x + 4, y, extra, 7, INK2)
    return x


def forest(s: SVG, x0: float, y0: float, w: float, rows: list[dict[str, str]], lo: float, hi: float,
           label_w: float, text_w: float, title: str, row_h: float = 11.0) -> float:  # fmt: skip
    """Paired differences with archived 95 % CIs. Filled marker = pre-registered, hollow = post hoc."""
    s.text(x0, y0 - 8, title, 8, INK, weight="bold")
    px = x0 + label_w
    pw = w - label_w - text_w
    sx = lambda v: px + (v - lo) / (hi - lo) * pw  # noqa: E731
    n = len(rows)
    top = y0 + 2
    bottom = top + n * row_h
    step = 0.1
    ticks = [round(i * step, 2) for i in range(int(lo / step) - 1, int(hi / step) + 2)
             if lo - 1e-9 <= i * step <= hi + 1e-9]  # fmt: skip
    for t in ticks:
        s.line(sx(t), top, sx(t), bottom, GRID, 0.4)
        s.text(sx(t), bottom + 8, tr_num(t, 2), 6.8, INK2, "middle")
    s.line(sx(0), top - 2, sx(0), bottom, INK, 0.7)
    s.text(px + pw / 2, bottom + 17, "Fark (oran puanı, vaka düzeyi)", 7.2, INK2, "middle")
    has_holm = any(r.get("p_holm") for r in rows)
    s.text(px + pw + 4, top - 1.5, "p (Holm p)" if has_holm else "p", 6.8, INK2)
    for i, r in enumerate(rows):
        cy = top + row_h * (i + 0.5)
        if r.get("section"):
            s.text(x0, cy + 2.5, r["section"], 7.2, INK, weight="bold")
            continue
        s.text(x0 + 4, cy + 2.5, r["label"], 7.2, INK)
        d, a, b = float(r["difference"]), float(r["ci_low"]), float(r["ci_high"])
        s.line(sx(a), cy, sx(b), cy, INK, 0.9)
        s.line(sx(a), cy - 2, sx(a), cy + 2, INK, 0.9)
        s.line(sx(b), cy - 2, sx(b), cy + 2, INK, 0.9)
        pre = not r["status"].startswith("post")
        s.marker("circle" if pre else "diamond", sx(d), cy, 2.6, INK if pre else "white", INK, 0.9,
                 tip=f"{r['label']}: {d:+.4f} [{a:.4f}; {b:.4f}] p={r['p']}")  # fmt: skip
        ptxt = tr_num(float(r["p"]), 3)
        if r.get("p_holm"):
            ptxt += f" ({tr_num(float(r['p_holm']), 3)})"
        s.text(px + pw + 4, cy + 2.5, ptxt, 6.8, INK)
    return bottom + 22


# ------------------------------------------------------------------------------ fig06
def fig06() -> None:
    rates = read_csv(FIG_DATA / "fig06_strategy_rates.csv")
    con = read_csv(FIG_DATA / "fig06_strategy_contrasts.csv")
    values = {(r["strategy"], r["metric"]): (int(r["k"]), int(r["n"])) for r in rates}
    s = SVG(SINGLE_COL, 318, "Yeniden deneme stratejileri (FAZ 7C-2)")
    legend(s, 8, 12, STRATS, "f6")
    s.text(8, 23, "Tek: tek deneme; YD: geri bildirimsiz; YD+GB: geri bildirimli", 6.8, INK2)
    groups = [("e2e_rsr", "E2E"), ("strict_rsr", "Strict"), ("first_attempt_success", "İlk deneme")]
    rate_panel(
        s,
        38,
        46,
        205,
        92,
        groups,
        STRATS,
        values,
        0.5,
        "(a) Başarı oranı ve başarılı deneme sayısı",
    )
    s.text(140, 160, "n = 147 deneme/strateji (Strict: 144 / 144 / 146)", 6.8, INK2, "middle")
    name = {"single": "Tek", "retry_no_feedback": "YD", "retry_with_feedback": "YD+GB"}

    def lab(c: str) -> str:
        b, a = c.split(" - ")
        return f"{name[b]} − {name[a]}"

    rows: list[dict[str, str]] = [{"section": "E2E (önceden kayıtlı)"}]
    rows += [{**c, "label": lab(c["contrast"])} for c in con if c["metric"] == "e2e_rsr"]
    rows += [{"section": "Strict (deney sonrası)"}]
    rows += [{**c, "label": lab(c["contrast"])} for c in con if c["metric"] == "strict_success"]
    rows += [{"section": "İlk deneme (deney sonrası)"}]
    rows += [
        {**c, "label": lab(c["contrast"])} for c in con if c["metric"] == "first_attempt_success"
    ]
    for r in rows:  # Holm only where the archive gives it
        if r.get("p_holm") == "":
            r.pop("p_holm")
    end = forest(s, 8, 186, SINGLE_COL - 10, rows, -0.15, 0.20, 72, 62,
                 "(b) Eşleşik farklar ve %95 GA (49 vaka)")  # fmt: skip
    s.marker("circle", 12, end + 7, 2.4, INK, INK)
    s.text(18, end + 9.5, "önceden kayıtlı", 6.8, INK2)
    s.marker("diamond", 82, end + 7, 2.4, "white", INK, 0.9)
    s.text(88, end + 9.5, "deney sonrası (doğrulayıcı değil)", 6.8, INK2)
    s.h = end + 16
    save(s, "fig06_retry_strategy_comparison")


# ------------------------------------------------------------------------------ fig07
def fig07() -> None:
    rates = read_csv(FIG_DATA / "fig07_model_rates.csv")
    con = read_csv(FIG_DATA / "fig07_model_contrasts.csv")
    values = {(r["model"], r["metric"]): (int(r["k"]), int(r["n"])) for r in rates}
    s = SVG(SINGLE_COL, 250, "Model karşılaştırması (FAZ 7D-2)")
    legend(s, 8, 12, MODELS, "f7", "Qwen2.5, Q4_K_M; geri bildirimsiz yeniden deneme")
    groups = [("e2e_rsr", "E2E"), ("first_attempt_success", "İlk deneme"), ("strict_rsr", "Strict")]
    rate_panel(
        s,
        38,
        36,
        205,
        92,
        groups,
        MODELS,
        values,
        0.7,
        "(a) Başarı oranı ve başarılı deneme sayısı",
    )
    s.text(140, 150, "n = 147 deneme/model (Strict: 141 / 147)", 6.8, INK2, "middle")
    label = {"e2e_rsr": "E2E", "first_attempt_success": "İlk deneme", "strict_success": "Strict"}
    rows: list[dict[str, str]] = [{"section": "Birincil (önceden kayıtlı)"}]
    rows += [{**c, "label": "E2E: 7B − 3B"} for c in con if c["metric"] == "e2e_rsr"]
    rows += [{"section": "İkincil (düzeltmesiz, keşifsel)"}]
    rows += [{**c, "label": f"{label[c['metric']]}: 7B − 3B"} for c in con
             if c["metric"] in ("first_attempt_success", "strict_success")]  # fmt: skip
    end = forest(s, 8, 176, SINGLE_COL - 10, rows, -0.1, 0.5, 80, 46,
                 "(b) Eşleşik farklar ve %95 GA (49 vaka)")  # fmt: skip
    s.h = end + 4
    save(s, "fig07_model_performance")


# ------------------------------------------------------------------------------ fig08
def fig08() -> None:
    rows = read_csv(FIG_DATA / "fig08_generalization.csv")
    s = SVG(SINGLE_COL, 230, "Sentetik ve gerçek benchmark sonuçları")
    label_w, text_w = 104, 40
    px, pw = 6 + label_w, SINGLE_COL - 6 - label_w - text_w
    sx = lambda v: px + v * pw  # noqa: E731
    top, rh = 22, 15.5
    marker = {"3B": ("circle", BLUE), "7B": ("square", ORANGE)}
    y = top
    groups = [("sentetik", "Sentetik: shpa-bench 1.0.0 (49 vaka)"),
              ("gerçek", "Gerçek OSS: shpa-validation")]  # fmt: skip
    positions = []
    for g, title in groups:
        s.text(6, y + 8, title, 7.5, INK, weight="bold")
        y += 12
        for r in [r for r in rows if r["group"] == g]:
            positions.append((y + rh / 2, r))
            y += rh
        y += 4
    bottom = y
    for t in (0, 0.2, 0.4, 0.6, 0.8, 1.0):
        s.line(sx(t), top + 8, sx(t), bottom, GRID, 0.4)
        s.text(sx(t), bottom + 9, tr_num(t, 1), 7, INK2, "middle")
    s.line(sx(0), top + 8, sx(0), bottom, AXIS, 0.7)
    s.text(px + pw / 2, bottom + 19, "Doğrulanmış E2E onarım oranı", 7.5, INK2, "middle")
    for cy, r in positions:
        dev = r["label"] in ("FAZ 8B", "Pilot r3")
        name = f"{r['label']}{'†' if dev else ''} · {r['model']}"
        s.text(10, cy + 2.6, name, 7.2, INK)
        lo, hi, v = float(r["ci_low"]), float(r["ci_high"]), float(r["rate"])
        s.line(sx(lo), cy, sx(hi), cy, INK, 0.9)
        s.line(sx(hi), cy - 2, sx(hi), cy + 2, INK, 0.9)
        if lo > 0:
            s.line(sx(lo), cy - 2, sx(lo), cy + 2, INK, 0.9)
        kind, color = marker[r["model"]]
        s.marker(kind, sx(v), cy, 2.9, color, INK, 0.6,
                 tip=f"{name}: {r['k']}/{r['n']} [{lo}; {hi}] {r['ci_method']}")  # fmt: skip
        s.text(px + pw + 4, cy + 2.6, f"{r['k']}/{r['n']}", 7, INK)
    s.text(px + pw + 4, top + 5, "k/n", 6.8, INK2)
    note = bottom + 30
    s.marker("circle", 10, note - 2.5, 2.6, BLUE, INK, 0.6)
    s.text(16, note, "3B", 7, INK)
    s.marker("square", 34, note - 2.5, 2.6, ORANGE, INK, 0.6)
    s.text(40, note, "7B", 7, INK)
    s.text(58, note, "† geliştirmede incelendi (bağımsız holdout değil)", 6.8, INK2)
    s.h = note + 6
    save(s, "fig08_synthetic_real_generalization")


# ------------------------------------------------------------------------------ fig09
def fig09() -> None:
    rows = read_csv(FIG_DATA / "fig09_latency.csv")
    data: dict[tuple[str, str], list[float]] = defaultdict(list)
    for r in rows:
        data[(r["panel"], r["model"])].append(float(r["value"]))
    panels = [("trial_s", "(a) Deneme süresi", "FAZ 7D-2, deneme başına"),
              ("llm_provider_s", "(b) LLM sağlayıcı süresi", "FAZ 7D-2, deneme başına"),
              ("docker_test_s", "(c) Docker test koşusu", "FAZ 7D-2, koşu başına"),
              ("model_load_s", "(d) Model yükleme", "final r3, deneme başına")]  # fmt: skip
    s = SVG(SINGLE_COL, 300, "Gecikme dağılımları")
    pw, ph = 88, 92
    for i, (key, title, sub) in enumerate(panels):
        ox = 36 + (i % 2) * (pw + 40)
        oy = 30 + (i // 2) * (ph + 50)
        s.text(ox - 28, oy - 16, title, 7.8, INK, weight="bold")
        s.text(ox - 28, oy - 7, sub, 6.8, INK2)
        vmax = max(max(data[(key, m)]) for m, *_ in MODELS)
        ticks = nice_ticks(vmax * 1.05, 4)
        y_axis(s, ox, oy, ph, ticks[-1], ticks, pw, fmt_tick=lambda t: f"{t:g}".replace(".", ","))
        s.text(ox - 22, oy + ph / 2, "s", 7.2, INK2, "middle")
        for j, (m, mlabel, color, _, kind) in enumerate(MODELS):
            vals = data[(key, m)]
            f = five_numbers(vals)
            cx = ox + pw * (j + 0.5) / 2
            sy = lambda v: oy + ph - v / ticks[-1] * ph  # noqa: E731
            bw = 22
            # whiskers = 1.5 IQR (Tukey); every point is still drawn, nothing is removed
            iqr = f["q3"] - f["q1"]
            lo_w = min(v for v in vals if v >= f["q1"] - 1.5 * iqr)
            hi_w = max(v for v in vals if v <= f["q3"] + 1.5 * iqr)
            s.line(cx, sy(lo_w), cx, sy(f["q1"]), INK, 0.6)
            s.line(cx, sy(f["q3"]), cx, sy(hi_w), INK, 0.6)
            s.line(cx - 5, sy(lo_w), cx + 5, sy(lo_w), INK, 0.6)
            s.line(cx - 5, sy(hi_w), cx + 5, sy(hi_w), INK, 0.6)
            s.rect(cx - bw / 2, sy(f["q3"]), bw, sy(f["q1"]) - sy(f["q3"]), fill="white", stroke=INK, sw=0.7,
                   tip=f"{mlabel}: medyan {f['median']:.2f}, Ç1 {f['q1']:.2f}, Ç3 {f['q3']:.2f}, n {f['n']}")  # fmt: skip
            s.line(cx - bw / 2, sy(f["median"]), cx + bw / 2, sy(f["median"]), INK, 1.3)
            # jittered points (deterministic jitter by index)
            for k, v in enumerate(sorted(vals)):
                jx = cx + bw / 2 + 3 + (k * 37 % 11) * 0.55
                s.marker(kind, jx, sy(v), 0.95, color, color, 0.2)
            s.text(cx + 2, oy + ph + 9, mlabel, 7.5, INK, "middle")
            s.text(cx + 2, oy + ph + 17, f"n={f['n']}", 6.6, INK2, "middle")
    s.h = 30 + 2 * (ph + 50) - 18
    save(s, "fig09_latency_distribution")


# ------------------------------------------------------------------------------ fig11
def fig11() -> None:
    rows = read_csv(FIG_DATA / "fig11_stages.csv")
    arms = [("A", BLUE, "solid"), ("B", ORANGE, "diag"), ("C", GREEN, "dots")]
    s = SVG(DOUBLE_COL, 330, "Onarım aşamaları, kol ve bölüme göre")
    fills = {a: s.hatch(f"f11_{a}", c, k) for a, c, k in arms}
    x = 8.0
    s.text(x, 12, "SHPA-v2 r3 yapılandırması:", 7.5, INK)
    x += text_width("SHPA-v2 r3 yapılandırması:", 7.5) + 8
    for a, c, _ in arms:
        s.rect(x, 5.5, 9, 7, fill=fills[a], stroke=c, sw=0.7)
        s.text(x + 12, 12, f"Kol {a}", 7.5)
        x += 44
    s.text(
        x + 6,
        12,
        "Etiket: deneme düzeyinde k, adım düzeyinde k/n. Aşamalar iç içe bir huni değildir.",
        7,
        INK2,
    )
    label_w = 92
    panel_w = (DOUBLE_COL - 16 - 2 * label_w - 40 - 26) / 2
    configs = [("pilot", "Geliştirme pilotu", 8), ("eval", "Bağımsız değerlendirme", 6)]
    bar_h, gap = 6.4, 4.0
    for col, (phase, title, n_trials) in enumerate(configs):
        ox = 8 + col * (label_w + panel_w + 40) + label_w
        # trial level
        trial = [r for r in rows if r["phase"] == phase and r["level"] == "deneme"]
        stages = list(dict.fromkeys(r["stage"] for r in trial))
        labels = {r["stage"]: r["label"] for r in trial}
        oy = 40
        s.text(
            ox - label_w,
            oy - 10,
            f"(a{col + 1}) {title}: deneme düzeyi, n = {n_trials} / kol",
            7.8,
            INK,
            weight="bold",
        )
        grp = 3 * bar_h + gap
        height = len(stages) * grp
        for t in (0, 0.25, 0.5, 0.75, 1.0):
            gx = ox + t * panel_w
            s.line(gx, oy - 2, gx, oy + height, GRID, 0.4)
            s.text(gx, oy + height + 8, tr_num(t, 2), 6.8, INK2, "middle")
        s.line(ox, oy - 2, ox, oy + height, AXIS, 0.7)
        s.text(ox + panel_w / 2, oy + height + 17, "Oran (k / n)", 7.2, INK2, "middle")
        for si, st in enumerate(stages):
            gy = oy + si * grp
            s.text(ox - 4, gy + grp / 2 + 1.5, labels[st], 7.2, INK, "end")
            for ai, (a, c, _) in enumerate(arms):
                r = next(r for r in trial if r["stage"] == st and r["arm"] == a)
                k, n = int(r["k"]), int(r["n"])
                w = k / n * panel_w
                by = gy + ai * bar_h
                if k:
                    s.rect(ox, by + 0.4, w, bar_h - 0.8, fill=fills[a], stroke=c, sw=0.5,
                           tip=f"{title} kol {a} {labels[st]}: {k}/{n}")  # fmt: skip
                s.text(ox + w + 2, by + bar_h - 0.9, str(k), 6.2, INK)
        # step level
        steps = [r for r in rows if r["phase"] == phase and r["level"] == "yama adımı"]
        st2 = list(dict.fromkeys(r["stage"] for r in steps))
        oy2 = oy + height + 42
        s.text(
            ox - label_w,
            oy2 - 10,
            f"(b{col + 1}) {title}: yama adımı düzeyi",
            7.8,
            INK,
            weight="bold",
        )
        height2 = len(st2) * grp
        for t in (0, 0.25, 0.5, 0.75, 1.0):
            gx = ox + t * panel_w
            s.line(gx, oy2 - 2, gx, oy2 + height2, GRID, 0.4)
            s.text(gx, oy2 + height2 + 8, tr_num(t, 2), 6.8, INK2, "middle")
        s.line(ox, oy2 - 2, ox, oy2 + height2, AXIS, 0.7)
        for si, st in enumerate(st2):
            gy = oy2 + si * grp
            lab = next(r["label"] for r in steps if r["stage"] == st)
            s.text(ox - 4, gy + grp / 2 + 1.5, lab, 7.2, INK, "end")
            for ai, (a, c, _) in enumerate(arms):
                r = next(r for r in steps if r["stage"] == st and r["arm"] == a)
                k, n = int(r["k"]), int(r["n"])
                w = (k / n * panel_w) if n else 0
                by = gy + ai * bar_h
                if k:
                    s.rect(ox, by + 0.4, w, bar_h - 0.8, fill=fills[a], stroke=c, sw=0.5,
                           tip=f"{title} kol {a} {lab}: {k}/{n}")  # fmt: skip
                s.text(ox + w + 2, by + bar_h - 0.9, f"{k}/{n}", 6.2, INK)
        s.h = oy2 + height2 + 14
    save(s, "fig11_repair_stage_analysis")


# ------------------------------------------------------------------------------ fig12
FAMILY_TR = [
    ("repaired", "Doğrulanmış onarım"),
    ("test_failure", "Test başarısız"),
    ("patch_apply_failed", "Yama uygulanamadı"),
    ("invalid_patch", "Geçersiz/reddedilen yama"),
    ("schema_invalid", "Analiz şeması geçersiz"),
    ("model_declined", "Model reddetti"),
    ("llm_limit", "Çıktı sınırı"),
    ("llm_timeout", "LLM zaman aşımı"),
    ("provider_error", "Sağlayıcı / bütçe reddi"),
    ("infrastructure", "Altyapı hatası"),
    ("not_attempted", "Sınıflandırıcı reddi"),
]


def fig12() -> None:
    rows = read_csv(FIG_DATA / "fig12_outcomes.csv")
    groups = list(dict.fromkeys((r["experiment"], r["model"]) for r in rows))
    s = SVG(DOUBLE_COL, 260, "Son durum ailelerinin dağılımı")
    label_w = 102
    cols = 3
    pw = (DOUBLE_COL - 10 - label_w - (cols - 1) * 14) / cols
    rh = 8.6
    for gi, (exp, model) in enumerate(groups):
        col, row = gi % cols, gi // cols
        ox = 6 + label_w + col * (pw + 14)
        oy = 20 + row * (len(FAMILY_TR) * rh + 40)
        sub = [r for r in rows if r["experiment"] == exp and r["model"] == model]
        n = int(sub[0]["n"])
        s.text(ox, oy - 6, f"{exp} · {model} (n = {n})", 7.6, INK, weight="bold")
        height = len(FAMILY_TR) * rh
        for t in (0, 0.25, 0.5, 0.75):
            gx = ox + t / 0.75 * (pw - 26)
            s.line(gx, oy, gx, oy + height, GRID, 0.4)
            s.text(gx, oy + height + 8, tr_num(t, 2), 6.6, INK2, "middle")
        s.line(ox, oy, ox, oy + height, AXIS, 0.7)
        for fi, (fam, flabel) in enumerate(FAMILY_TR):
            cy = oy + fi * rh
            if col == 0:
                s.text(ox - 4, cy + rh * 0.72, flabel, 7, INK, "end")
            k = next((int(r["k"]) for r in sub if r["outcome_family"] == fam), 0)
            w = k / n / 0.75 * (pw - 26)
            color = GREEN if fam == "repaired" else BLUE
            if k:
                s.rect(
                    ox, cy + 1.2, w, rh - 2.4, fill=color, tip=f"{exp} {model} {flabel}: {k}/{n}"
                )
            s.text(ox + w + 2, cy + rh * 0.72, str(k), 6.4, INK if k else INK2)
        if row == 1 or gi >= len(groups) - cols:
            s.text(ox + (pw - 26) / 2, oy + height + 17, "Oran (deneme)", 7, INK2, "middle")
    s.h = 20 + 2 * (len(FAMILY_TR) * rh + 40) - 6
    save(s, "fig12_failure_taxonomy")


def main() -> int:
    fig06()
    fig07()
    fig08()
    fig09()
    fig11()
    fig12()
    return 0


if __name__ == "__main__":
    sys.exit(main())
