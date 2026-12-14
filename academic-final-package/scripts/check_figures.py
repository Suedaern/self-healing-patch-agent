"""QC: every numeric label/tooltip in the data figures must come from the figure-data CSV.

For each data figure the (k, n) pairs in the SVG tooltips are compared, as a multiset, with the
(k, n) pairs of its CSV; box-plot tooltips (fig09) are compared with the five-number summary.
Writes ``data/figure_qc.json``.

Usage (project root)::

    python academic-final-package/scripts/check_figures.py
"""

from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path

from common import DATA, FIG_DATA, PKG, read_csv

SRC = PKG / "figures" / "source"
KN = re.compile(r"(\d+)/(\d+)")


def titles(svg: Path) -> list[str]:
    return re.findall(r"<title>([^<]*)</title>", svg.read_text("utf-8"))[1:]  # [0] = figure title


def kn_pairs(texts: list[str]) -> Counter[tuple[int, int]]:
    c: Counter[tuple[int, int]] = Counter()
    for t in texts:
        m = KN.search(t)
        if m:
            c[(int(m.group(1)), int(m.group(2)))] += 1
    return c


def csv_pairs(name: str, filt: dict[str, set[str]] | None = None) -> Counter[tuple[int, int]]:
    c: Counter[tuple[int, int]] = Counter()
    for r in read_csv(FIG_DATA / name):
        if filt and any(r[k] not in v for k, v in filt.items()):
            continue
        c[(int(r["k"]), int(r["n"]))] += 1
    return c


def compare(fig: str, svg_c: Counter, csv_c: Counter) -> dict[str, object]:
    extra = svg_c - csv_c
    missing = csv_c - svg_c
    return {
        "figure": fig,
        "svg_labels": sum(svg_c.values()),
        "csv_rows": sum(csv_c.values()),
        "labels_not_in_csv": [list(k) for k in extra.elements()],
        "csv_rows_not_drawn": [list(k) for k in missing.elements()],
        "ok": not extra and not missing,
    }


def main() -> None:
    out = []
    out.append(
        compare(
            "fig06",
            kn_pairs(titles(SRC / "fig06_retry_strategy_comparison.svg")),
            csv_pairs("fig06_strategy_rates.csv"),
        )
    )
    out.append(
        compare(
            "fig07",
            kn_pairs(titles(SRC / "fig07_model_performance.svg")),
            csv_pairs("fig07_model_rates.csv"),
        )
    )
    t08 = [t for t in titles(SRC / "fig08_synthetic_real_generalization.svg") if "·" in t]
    out.append(compare("fig08", kn_pairs(t08), csv_pairs("fig08_generalization.csv")))
    # fig11: zero rows have no bar (zero width) but a visible text label: "0" at trial level,
    # "0/n" at step level. Non-zero rows are compared through the bar tooltips.
    svg11 = (SRC / "fig11_repair_stage_analysis.svg").read_text("utf-8")
    rows11 = read_csv(FIG_DATA / "fig11_stages.csv")
    nonzero = Counter((int(r["k"]), int(r["n"])) for r in rows11 if int(r["k"]))
    res11 = compare("fig11", kn_pairs(titles(SRC / "fig11_repair_stage_analysis.svg")), nonzero)
    zero_trial = sum(1 for r in rows11 if not int(r["k"]) and r["level"] == "deneme")
    zero_step = Counter(f"0/{r['n']}" for r in rows11 if not int(r["k"]) and r["level"] != "deneme")
    res11["zero_rows_trial_level"] = zero_trial
    res11["zero_text_labels_trial_level"] = len(re.findall(r">0</text>", svg11))
    res11["zero_rows_step_level"] = dict(zero_step)
    res11["zero_text_labels_step_level"] = dict(Counter(re.findall(r">(0/\d+)</text>", svg11)))
    res11["ok"] = (
        res11["ok"]
        and res11["zero_rows_trial_level"] == res11["zero_text_labels_trial_level"]
        and res11["zero_rows_step_level"] == res11["zero_text_labels_step_level"]
    )
    out.append(res11)
    out.append(
        compare(
            "fig12",
            kn_pairs(titles(SRC / "fig12_failure_taxonomy.svg")),
            csv_pairs("fig12_outcomes.csv"),
        )
    )
    # fig09: medians / quartiles in box tooltips vs summary CSV
    summ = {(r["panel"], r["model"]): r for r in read_csv(FIG_DATA / "fig09_latency_summary.csv")}
    boxes = [t for t in titles(SRC / "fig09_latency_distribution.svg") if "medyan" in t]
    got = sorted(
        tuple(float(x) for x in re.findall(r"(?:medyan|Ç1|Ç3) ([\d.]+)", t))
        + (int(re.search(r", n (\d+)", t).group(1)),)  # type: ignore[union-attr]
        for t in boxes
    )
    want = sorted(
        (
            round(float(r["median"]), 2),
            round(float(r["q1"]), 2),
            round(float(r["q3"]), 2),
            int(r["n"]),
        )
        for r in summ.values()
    )
    out.append(
        {
            "figure": "fig09",
            "boxes": len(got),
            "csv_rows": len(want),
            "ok": [tuple(round(v, 2) for v in g[:3]) + (g[3],) for g in got] == want,
        }
    )
    (DATA / "figure_qc.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=1) + "\n", "utf-8", newline="\n"
    )
    for r in out:
        print(r)


if __name__ == "__main__":
    main()
