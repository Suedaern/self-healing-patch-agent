"""Build the verified metric table and the figure data of the FAZ 9 package (NO model call).

Usage (project root)::

    python academic-final-package/scripts/build_data.py

Inputs (read-only):

* FAZ 7C-2  experiments/archive/strategy-ablation-v1-1/  (strategy_analysis.json,
  supplementary_analysis.json, trials.csv)
* FAZ 7D-2  experiments/archive/model-comparison-v1-1/   (model_analysis.json, trials.csv,
  test.csv)
* FAZ 8B    experiments/archive/validation-v1-1/         (model_analysis.json, trials.csv)
* Final r3  experiments/final-results/results/            (results.json, trials_long.csv) and
  experiments/final-results/raw/*/trials.csv

Outputs: data/verified_metrics.csv, data/figure_data/*.csv, data/verification_checks.json.
Every archived statistic is copied, never recomputed; the only new computations are counts,
descriptive quantiles and the case-level intervals of fig08 (marked ``post_hoc_descriptive``).
"""

from __future__ import annotations

import json
import random
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

from common import (
    ARCHIVE,
    DATA,
    FIG_DATA,
    FINAL,
    five_numbers,
    load_json,
    read_csv,
    rel,
    true,
    wilson,
    write_csv,
)

STRAT = ARCHIVE / "strategy-ablation-v1-1"
MODEL = ARCHIVE / "model-comparison-v1-1"
VAL8B = ARCHIVE / "validation-v1-1"
BOOT_SEED = 20261214
BOOT_REPS = 10_000
STRATEGY_LABEL = {
    "single": "Tek deneme",
    "retry_no_feedback": "Geri bildirimsiz yeniden deneme",
    "retry_with_feedback": "Geri bildirimli yeniden deneme",
}
MODEL_LABEL = {"qwen2.5-3b": "Qwen2.5-3B", "qwen2.5-7b": "Qwen2.5-7B"}

METRICS: list[dict[str, Any]] = []
CHECKS: list[dict[str, Any]] = []


def metric(**row: Any) -> None:
    row["metric_id"] = f"M{len(METRICS) + 1:03d}"
    METRICS.append(row)


def check(name: str, expected: Any, actual: Any, source: str) -> None:
    ok = expected == actual
    CHECKS.append(
        {"check": name, "expected": expected, "actual": actual, "ok": ok, "source": source}
    )
    if not ok:
        print(f"CHECK FAILED: {name}: expected {expected!r}, got {actual!r}", file=sys.stderr)


def cluster_bootstrap(per_case: dict[str, list[bool]]) -> tuple[float, float]:
    """95 % percentile interval of the trial-level rate, resampling cases (post hoc)."""
    cases = sorted(per_case)
    rng = random.Random(BOOT_SEED)  # noqa: S311 - seeded bootstrap resampling, not cryptography
    stats = []
    for _ in range(BOOT_REPS):
        draw = [per_case[rng.choice(cases)] for _ in cases]
        k = sum(sum(x) for x in draw)
        n = sum(len(x) for x in draw)
        stats.append(k / n)
    stats.sort()
    return stats[int(0.025 * BOOT_REPS)], stats[int(0.975 * BOOT_REPS) - 1]


# ---------------------------------------------------------------------------- FAZ 7C-2
def strategy() -> None:
    src_a = STRAT / "strategy_analysis.json"
    src_s = STRAT / "supplementary_analysis.json"
    src_t = STRAT / "trials.csv"
    analysis = load_json(src_a)
    supp = load_json(src_s)["supplementary_contrasts"]
    trials = read_csv(src_t)
    rates = []
    for key, label in STRATEGY_LABEL.items():
        rows = [t for t in trials if t["feedback"] == key]
        k = sum(true(t["success"]) for t in rows)
        first = sum(true(t["first_attempt_success"]) for t in rows)
        strict = analysis["summary"][key]["strict_rsr"]
        check(f"7C-2 {key} trials", 147, len(rows), rel(src_t))
        check(
            f"7C-2 {key} E2E rate",
            analysis["summary"][key]["e2e_rsr_trials"],
            round(k / len(rows), 4),
            rel(src_a),
        )
        check(
            f"7C-2 {key} first attempt",
            analysis["summary"][key]["first_attempt_successes"],
            first,
            rel(src_a),
        )
        for name, kk, nn, status in (
            ("e2e_rsr", k, len(rows), "primary_preregistered"),
            ("strict_rsr", strict["numerator"], strict["denominator"], "descriptive_preregistered"),
            ("first_attempt_success", first, len(rows), "descriptive"),
        ):
            rates.append({"strategy": key, "label": label, "metric": name, "k": kk, "n": nn,
                          "rate": round(kk / nn, 4), "status": status})  # fmt: skip
            metric(experiment_id="strategy-ablation-v1-1", phase="FAZ 7C-2",
                   benchmark="shpa-bench 1.0.0 (sentetik, 49 desteklenen vaka)",
                   system_version="context v2, patch-v2, verify-v1", model="Qwen2.5-3B",
                   strategy=key, metric_name=name, numerator=kk, denominator=nn,
                   value=round(kk / nn, 4), unit="oran (deneme)", ci95="", statistical_test="",
                   source_file=rel(src_t if name != "strict_rsr" else src_a),
                   method="başarılı deneme / deneme (Strict: strict_eligible paydası)",
                   interpretation="49 vaka x 3 tekrar; tekrarlar bağımsız değildir",
                   limitations="tekrarlı ölçüm; oran için GA verilmedi (birincil çıkarım eşleşik vaka farkıdır)",
                   analysis_status=status)  # fmt: skip
    write_csv(FIG_DATA / "fig06_strategy_rates.csv", rates)

    contrasts = []
    for block, status in (
        ("primary", "primary_preregistered"),
        ("secondary", "secondary_preregistered"),
    ):
        for c in analysis[block]:
            s = c["success"]
            contrasts.append({"contrast": c["contrast"], "metric": "e2e_rsr", "difference": s["difference"],
                              "ci_low": s["ci95"][0], "ci_high": s["ci95"][1], "p": s["p_value"],
                              "p_holm": s.get("p_value_holm", ""), "cases": s["cases"], "units": s["units"],
                              "test": s["test"], "status": status, "source": rel(src_a)})  # fmt: skip
    for name, block in supp.items():
        for m in ("strict_success", "first_attempt_success"):
            s = block[m]
            contrasts.append({"contrast": name, "metric": m, "difference": s["difference"],
                              "ci_low": s["ci95"][0], "ci_high": s["ci95"][1], "p": s["p_value"],
                              "p_holm": s.get("p_value_holm", ""), "cases": s["cases"], "units": s["units"],
                              "test": s["test"], "status": "post_hoc", "source": rel(src_s)})  # fmt: skip
    for c in contrasts:
        metric(experiment_id="strategy-ablation-v1-1", phase="FAZ 7C-2",
               benchmark="shpa-bench 1.0.0 (sentetik)", system_version="context v2, patch-v2, verify-v1",
               model="Qwen2.5-3B", strategy=c["contrast"], metric_name=f"fark_{c['metric']}",
               numerator="", denominator=c["units"], value=c["difference"], unit="oran farkı (vaka ortalaması)",
               ci95=f"[{c['ci_low']}, {c['ci_high']}]",
               statistical_test=f"{c['test']}; p={c['p']}" + (f"; Holm p={c['p_holm']}" if c["p_holm"] != "" else ""),
               source_file=c["source"], method="vaka düzeyinde eşleşik fark; vaka = çıkarım birimi",
               interpretation={"primary_preregistered": "önceden kayıtlı birincil karşılaştırma",
                               "secondary_preregistered": "önceden kayıtlı ikincil karşılaştırma",
                               "post_hoc": "deney sonrası ek analiz (errata E2); doğrulayıcı değil"}[c["status"]],
               limitations="tek model, sentetik benchmark", analysis_status=c["status"])  # fmt: skip
    write_csv(FIG_DATA / "fig06_strategy_contrasts.csv", contrasts)


# ---------------------------------------------------------------------------- FAZ 7D-2
def model_comparison() -> dict[str, dict[str, list[bool]]]:
    src_a = MODEL / "model_analysis.json"
    src_t = MODEL / "trials.csv"
    analysis = load_json(src_a)
    trials = read_csv(src_t)
    per_case: dict[str, dict[str, list[bool]]] = defaultdict(lambda: defaultdict(list))
    rates = []
    for key, label in MODEL_LABEL.items():
        rows = [t for t in trials if t["model_key"] == key]
        k = sum(true(t["success"]) for t in rows)
        first = sum(true(t["first_attempt_success"]) for t in rows)
        for t in rows:
            per_case[key][t["case_id"]].append(true(t["success"]))
        summ = analysis["summary"][key]
        check(f"7D-2 {key} E2E", summ["e2e_rsr_trials"], round(k / len(rows), 4), rel(src_a))
        check(f"7D-2 {key} first attempt", summ["first_attempt_successes"], first, rel(src_a))
        strict = summ["strict_rsr"]
        for name, kk, nn, status in (
            ("e2e_rsr", k, len(rows), "primary_preregistered"),
            ("first_attempt_success", first, len(rows), "secondary_preregistered"),
            ("strict_rsr", strict["numerator"], strict["denominator"], "secondary_preregistered"),
        ):
            rates.append({"model": key, "label": label, "metric": name, "k": kk, "n": nn,
                          "rate": round(kk / nn, 4), "status": status})  # fmt: skip
            metric(experiment_id="model-comparison-v1-1", phase="FAZ 7D-2",
                   benchmark="shpa-bench 1.0.0 (sentetik, 49 desteklenen vaka)",
                   system_version="context v2, patch-v2, verify-v1", model=label,
                   strategy="retry_no_feedback", metric_name=name, numerator=kk, denominator=nn,
                   value=round(kk / nn, 4), unit="oran (deneme)", ci95="", statistical_test="",
                   source_file=rel(src_t if name != "strict_rsr" else src_a),
                   method="başarılı deneme / deneme", interpretation="49 vaka x 3 tekrar",
                   limitations="tekrarlı ölçüm; oran için GA verilmedi", analysis_status=status)  # fmt: skip
        for name, value, unit in (
            ("trial_s_median", summ["trial_s"]["median"], "s"),
            ("output_tokens_per_s_median", summ["output_tokens_per_s"]["median"], "token/s"),
            ("prompt_tokens_per_s_median", summ["prompt_tokens_per_s"]["median"], "token/s"),
            ("loaded_model_mib", summ["loaded_model_mib"]["median"], "MiB"),
            ("loaded_model_vram_mib", summ["loaded_model_vram_mib"]["median"], "MiB"),
            ("gpu_memory_used_mib_median", summ["gpu_memory_used_mib"]["median"], "MiB"),
            (
                "trial_s_per_successful_repair",
                summ["per_successful_repair"]["trial_s"],
                "s / başarılı onarım",
            ),
            (
                "tokens_per_successful_repair",
                summ["per_successful_repair"]["tokens"],
                "token / başarılı onarım",
            ),
            ("llm_logical_calls", summ["llm_logical_calls"], "çağrı"),
            ("llm_failed_calls", summ["llm_failed_calls"], "çağrı"),
        ):
            metric(experiment_id="model-comparison-v1-1", phase="FAZ 7D-2", benchmark="shpa-bench 1.0.0 (sentetik)",
                   system_version="context v2, patch-v2, verify-v1", model=label, strategy="retry_no_feedback",
                   metric_name=name, numerator="", denominator=summ["trials"], value=value, unit=unit, ci95="",
                   statistical_test="", source_file=rel(src_a), method="model_analysis.json özetinden kopyalandı",
                   interpretation="bu makinedeki dağıtıma özgü (CPU/GPU paylaşımı)",
                   limitations="tek donanım; model yükleme süresi hariç", analysis_status="descriptive")  # fmt: skip
    write_csv(FIG_DATA / "fig07_model_rates.csv", rates)

    contrasts = []
    p = analysis["primary"]["success"]
    contrasts.append({"contrast": "qwen2.5-7b - qwen2.5-3b", "metric": "e2e_rsr", "difference": p["difference"],
                      "ci_low": p["ci95"][0], "ci_high": p["ci95"][1], "p": p["p_value"], "cases": p["cases"],
                      "units": p["units"], "test": p["test"], "status": "primary_preregistered"})  # fmt: skip
    for m in ("first_attempt_success", "strict_success", "trial_s", "llm_provider_s", "tokens"):
        s = analysis["secondary"][m]
        contrasts.append({"contrast": "qwen2.5-7b - qwen2.5-3b", "metric": m, "difference": s["difference"],
                          "ci_low": s["ci95"][0], "ci_high": s["ci95"][1], "p": s["p_value"], "cases": s["cases"],
                          "units": s["units"], "test": s["test"],
                          "status": "secondary_preregistered_unadjusted"})  # fmt: skip
    for c in contrasts:
        metric(experiment_id="model-comparison-v1-1", phase="FAZ 7D-2", benchmark="shpa-bench 1.0.0 (sentetik)",
               system_version="context v2, patch-v2, verify-v1", model="7B - 3B", strategy="retry_no_feedback",
               metric_name=f"fark_{c['metric']}", numerator="", denominator=c["units"], value=c["difference"],
               unit="fark (vaka ortalaması)", ci95=f"[{c['ci_low']}, {c['ci_high']}]",
               statistical_test=f"{c['test']}; p={c['p']}", source_file=rel(src_a),
               method="vaka düzeyinde eşleşik fark",
               interpretation="birincil (E2E)" if c["status"].startswith("primary") else "ikincil, düzeltmesiz, keşifsel",
               limitations="sentetik benchmark; süre farkı donanım dağıtımını yansıtır",
               analysis_status=c["status"])  # fmt: skip
    write_csv(FIG_DATA / "fig07_model_contrasts.csv", contrasts)
    return per_case


# ---------------------------------------------------------------------------- latency (fig09)
def latency() -> None:
    src_t = MODEL / "trials.csv"
    src_test = MODEL / "test.csv"
    trials = read_csv(src_t)
    tests = read_csv(src_test)
    run_model = {t["run_id"]: t["model_key"] for t in trials}
    rows: list[dict[str, Any]] = []
    for t in trials:
        rows.append({"panel": "trial_s", "model": t["model_key"], "value": int(t["trial_ms"]) / 1000,
                     "source": rel(src_t)})  # fmt: skip
        rows.append({"panel": "llm_provider_s", "model": t["model_key"],
                     "value": int(t["llm_provider_total_ms"]) / 1000, "source": rel(src_t)})  # fmt: skip
    missing = 0
    for r in tests:
        if r["duration_ms"] == "":
            missing += 1
            continue
        rows.append({"panel": "docker_test_s", "model": run_model[r["run_id"]],
                     "value": int(r["duration_ms"]) / 1000, "source": rel(src_test)})  # fmt: skip
    check("7D-2 test runs without duration (install failures)", 61, missing, rel(src_test))
    loads = 0
    for phase in ("pilot", "eval"):
        for arm in "abc":
            src = FINAL / "raw" / f"shpa-v2-{phase}-{arm}-r3-1" / "trials.csv"
            for t in read_csv(src):
                if t["llm_load_ms"]:
                    loads += 1
                    rows.append({"panel": "model_load_s", "model": t["model_key"],
                                 "value": int(t["llm_load_ms"]) / 1000, "source": rel(src)})  # fmt: skip
    write_csv(FIG_DATA / "fig09_latency.csv", rows)
    summary = []
    for panel in ("trial_s", "llm_provider_s", "docker_test_s", "model_load_s"):
        for model in MODEL_LABEL:
            vals = [r["value"] for r in rows if r["panel"] == panel and r["model"] == model]
            f = five_numbers(vals)
            summary.append(
                {"panel": panel, "model": model, **{k: round(v, 2) for k, v in f.items()}}
            )
            metric(experiment_id="model-comparison-v1-1" if panel != "model_load_s" else "shpa-v2-{pilot,eval}-*-r3-1",
                   phase="FAZ 7D-2" if panel != "model_load_s" else "Final r3",
                   benchmark="shpa-bench 1.0.0" if panel != "model_load_s" else "shpa-validation 1.0.0 / 2.1.0",
                   system_version="context v2, verify-v1" if panel != "model_load_s" else "SHPA-v2 r3",
                   model=MODEL_LABEL[model], strategy="retry_no_feedback", metric_name=f"{panel}_median",
                   numerator="", denominator=f["n"], value=round(f["median"], 2), unit="s",
                   ci95="", statistical_test="", source_file=rows[0]["source"] if panel != "docker_test_s" else rel(src_test),
                   method=f"medyan; Ç1={f['q1']:.2f}, Ç3={f['q3']:.2f}; n={f['n']}",
                   interpretation="betimsel dağılım", limitations="tek donanım; aykırı değer çıkarılmadı",
                   analysis_status="descriptive")  # fmt: skip
    write_csv(FIG_DATA / "fig09_latency_summary.csv", summary)


# ---------------------------------------------------------------------------- FAZ 8B
def faz8b() -> dict[str, dict[str, list[bool]]]:
    src_a = VAL8B / "model_analysis.json"
    src_t = VAL8B / "trials.csv"
    analysis = load_json(src_a)
    trials = read_csv(src_t)
    per_case: dict[str, dict[str, list[bool]]] = defaultdict(lambda: defaultdict(list))
    for key, label in MODEL_LABEL.items():
        rows = [t for t in trials if t["model_key"] == key]
        k = sum(true(t["success"]) for t in rows)
        for t in rows:
            per_case[key][t["case_id"]].append(true(t["success"]))
        check(f"8B {key} trials", analysis["summary"][key]["trials"], len(rows), rel(src_a))
        check(f"8B {key} successes", 0, k, rel(src_t))
        metric(experiment_id="validation-v1-1", phase="FAZ 8B", benchmark="shpa-validation 1.0.0 (gerçek OSS, 12 desteklenen)",
               system_version="context v2, patch-v2, verify-v1", model=label, strategy="retry_no_feedback",
               metric_name="e2e_rsr", numerator=k, denominator=len(rows), value=round(k / len(rows), 4),
               unit="oran (deneme)", ci95="", statistical_test="", source_file=rel(src_t),
               method="başarılı deneme / deneme", interpretation="12 vaka x 3 tekrar",
               limitations="bu vakalar sonraki geliştirmede incelendi; son sistem için bağımsız holdout değildir",
               analysis_status="primary_preregistered")  # fmt: skip
    return per_case


# ---------------------------------------------------------------------------- final r3
def final_r3() -> list[dict[str, str]]:
    src = FINAL / "results" / "trials_long.csv"
    res = load_json(FINAL / "results" / "results.json")
    rows = read_csv(src)
    check("final trials", 54, len(rows), rel(src))
    for phase, label in (("pilot", "Geliştirme pilotu r3"), ("eval", "Bağımsız değerlendirme r3")):
        o = res["phases"][phase]["overall"]
        for name in ("e2e_verified", "first_attempt_success", "analysis_valid", "analysis_correct_file",
                     "trials_with_patch_step", "trials_with_applied_patch", "patch_schema_valid_steps",
                     "patch_applied_steps"):  # fmt: skip
            w = o[name]
            metric(experiment_id=f"shpa-v2-{phase}-{{a,b,c}}-r3-1", phase=label,
                   benchmark="shpa-validation 1.0.0 (geliştirme)" if phase == "pilot" else "shpa-validation 2.1.0 alt kümesi",
                   system_version="SHPA-v2 r3 (A/B/C birleşik)", model="3B+7B", strategy="retry_no_feedback",
                   metric_name=name, numerator=w["k"], denominator=w["n"], value=w["rate"],
                   unit="oran (adım)" if "steps" in name else "oran (desteklenen deneme)",
                   ci95=f"[{w['ci95'][0]}, {w['ci95'][1]}] Wilson (deneme bağımsız varsayımı)",
                   statistical_test="yok (betimsel)", source_file=rel(FINAL / "results" / "results.json"),
                   method="final_analysis.py", interpretation="kollar ve modeller birleşik",
                   limitations="kollar arası aynı vakalar tekrarlanır; Wilson aralığı iyimser dar olabilir",
                   analysis_status="descriptive_preregistered")  # fmt: skip
        metric(experiment_id=f"shpa-v2-{phase}-{{a,b,c}}-r3-1", phase=label,
               benchmark="shpa-validation 1.0.0 (geliştirme)" if phase == "pilot" else "shpa-validation 2.1.0 alt kümesi",
               system_version="SHPA-v2 r3", model="3B+7B", strategy="retry_no_feedback",
               metric_name="cost_per_successful_repair", numerator="", denominator=0, value="TANIMSIZ",
               unit="s / başarılı onarım", ci95="", statistical_test="", source_file=rel(src),
               method="toplam süre / başarılı onarım; başarılı onarım 0", interpretation="payda sıfır: tanımsız",
               limitations="sıfır olarak raporlanmamalıdır", analysis_status="descriptive")  # fmt: skip
    return rows


def generalization(m7d: dict[str, dict[str, list[bool]]], m8b: dict[str, dict[str, list[bool]]],
                   final_rows: list[dict[str, str]]) -> None:  # fmt: skip
    out = []
    strat_trials = read_csv(STRAT / "trials.csv")
    strat_case: dict[str, list[bool]] = defaultdict(list)
    for t in strat_trials:
        if t["feedback"] == "retry_no_feedback":
            strat_case[t["case_id"]].append(true(t["success"]))

    def add(
        group: str,
        label: str,
        bench: str,
        system: str,
        model: str,
        per_case: dict[str, list[bool]],
        src: str,
    ) -> None:
        k = sum(sum(v) for v in per_case.values())
        n = sum(len(v) for v in per_case.values())
        cases = len(per_case)
        if k == 0:
            lo, hi = wilson(0, cases)
            method = f"sıfır başarı: vaka düzeyinde Wilson (0/{cases} vaka)"
        else:
            lo, hi = cluster_bootstrap(per_case)
            method = f"vaka kümeli bootstrap, {BOOT_REPS} örnek, seed {BOOT_SEED}"
        out.append({"group": group, "label": label, "benchmark": bench, "system": system, "model": model,
                    "k": k, "n": n, "cases": cases, "rate": round(k / n, 4), "ci_low": round(lo, 4),
                    "ci_high": round(hi, 4), "ci_method": method, "status": "post_hoc_descriptive",
                    "source": src})  # fmt: skip

    add("sentetik", "FAZ 7C-2", "shpa-bench 1.0.0", "context v2 / verify-v1", "3B", strat_case,
        rel(STRAT / "trials.csv"))  # fmt: skip
    for m in MODEL_LABEL:
        add("sentetik", "FAZ 7D-2", "shpa-bench 1.0.0", "context v2 / verify-v1", m[-2:].upper(), m7d[m],
            rel(MODEL / "trials.csv"))  # fmt: skip
    for m in MODEL_LABEL:
        add("gerçek", "FAZ 8B", "shpa-validation 1.0.0", "context v2 / verify-v1", m[-2:].upper(), m8b[m],
            rel(VAL8B / "trials.csv"))  # fmt: skip
    for phase, label, bench in (("pilot", "Pilot r3", "shpa-validation 1.0.0"),
                                ("eval", "Değerlendirme r3", "shpa-validation 2.1.0")):  # fmt: skip
        for m in MODEL_LABEL:
            per_case: dict[str, list[bool]] = defaultdict(list)
            for r in final_rows:
                if r["phase"] == phase and r["model_key"] == m and true(r["supported"]):
                    per_case[r["case_id"]].append(true(r["success"]))
            add("gerçek", label, bench, "SHPA-v2 r3, A/B/C birleşik", m[-2:].upper(), per_case,
                rel(FINAL / "results" / "trials_long.csv"))  # fmt: skip
    write_csv(FIG_DATA / "fig08_generalization.csv", out)
    for r in out:
        metric(experiment_id=r["label"], phase=r["label"], benchmark=r["benchmark"], system_version=r["system"],
               model=r["model"], strategy="retry_no_feedback", metric_name="e2e_rsr_case_level_ci",
               numerator=r["k"], denominator=r["n"], value=r["rate"], unit="oran (deneme)",
               ci95=f"[{r['ci_low']}, {r['ci_high']}]", statistical_test="yok", source_file=r["source"],
               method=r["ci_method"], interpretation="benchmark ve sistem sürümleri farklı; nedensel karşılaştırma değil",
               limitations="deney sonrası betimsel aralık", analysis_status="post_hoc_descriptive")  # fmt: skip


# ---------------------------------------------------------------------------- stages (fig11)
def stages(final_rows: list[dict[str, str]]) -> None:
    patched: dict[tuple[str, str, str], int] = {}
    for phase in ("pilot", "eval"):
        for arm in "abc":
            for t in read_csv(FINAL / "raw" / f"shpa-v2-{phase}-{arm}-r3-1" / "trials.csv"):
                patched[(phase, arm.upper(), t["trial_id"])] = int(t["patched_test_runs"] or 0)
    trial_ids = {}
    for phase in ("pilot", "eval"):
        for arm in "abc":
            for t in read_csv(FINAL / "raw" / f"shpa-v2-{phase}-{arm}-r3-1" / "trials.csv"):
                trial_ids[(phase, arm.upper(), t["model_key"], t["case_id"])] = t["trial_id"]
    out = []
    stage_defs = [
        ("planned_supported", "Desteklenen deneme", lambda r: True),
        ("reached_llm", "LLM'e ulaştı", lambda r: true(r["analysis_reached_llm"])),
        ("analysis_valid", "Şema geçerli analiz", lambda r: true(r["analysis_valid"])),
        ("analysis_correct_file", "Analiz doğru dosya", lambda r: true(r["analysis_correct_file"])),
        ("patch_step", "≥1 yama adımı", lambda r: int(r["patch_steps"]) > 0),
        ("patch_applied", "≥1 uygulanan yama", lambda r: int(r["patch_applied_steps"]) > 0),
        ("patched_tests", "Yamalı test koşusu", None),
        ("verified", "VERIFIED", lambda r: true(r["success"])),
    ]
    for phase in ("pilot", "eval"):
        for arm in "ABC":
            sup = [
                r
                for r in final_rows
                if r["phase"] == phase and r["arm"] == arm and true(r["supported"])
            ]
            for key, label, fn in stage_defs:
                if fn is None:
                    k = sum(patched[(phase, arm, trial_ids[(phase, arm, r["model_key"], r["case_id"])])] > 0
                            for r in sup)  # fmt: skip
                else:
                    k = sum(fn(r) for r in sup)
                out.append({"phase": phase, "arm": arm, "level": "deneme", "stage": key, "label": label,
                            "k": k, "n": len(sup)})  # fmt: skip
            steps = sum(int(r["patch_steps"]) for r in sup)
            for key, label, field in (("schema_valid_steps", "Şema geçerli adım", "patch_schema_valid_steps"),
                                      ("applied_steps", "Uygulanan adım", "patch_applied_steps"),
                                      ("security_rejected_steps", "Güvenlik reddi", "patch_security_rejections")):  # fmt: skip
                out.append({"phase": phase, "arm": arm, "level": "yama adımı", "stage": key, "label": label,
                            "k": sum(int(r[field]) for r in sup), "n": steps})  # fmt: skip
    write_csv(FIG_DATA / "fig11_stages.csv", out)


# ---------------------------------------------------------------------------- outcomes (fig12)
def outcomes(final_rows: list[dict[str, str]]) -> None:
    groups: list[tuple[str, str, list[dict[str, str]], str]] = []
    for key, label in MODEL_LABEL.items():
        rows = [t for t in read_csv(MODEL / "trials.csv") if t["model_key"] == key]
        groups.append(("FAZ 7D-2", label, rows, rel(MODEL / "trials.csv")))
    for key, label in MODEL_LABEL.items():
        rows = [t for t in read_csv(VAL8B / "trials.csv") if t["model_key"] == key]
        groups.append(("FAZ 8B", label, rows, rel(VAL8B / "trials.csv")))
    for phase, label in (("pilot", "Pilot r3"), ("eval", "Değerlendirme r3")):
        rows = [r for r in final_rows if r["phase"] == phase and true(r["supported"])]
        groups.append((label, "birleşik", rows, rel(FINAL / "results" / "trials_long.csv")))
    out = []
    for exp, model, rows, src in groups:
        counts = Counter(r["outcome_family"] for r in rows)
        for fam, k in sorted(counts.items()):
            out.append({"experiment": exp, "model": model, "outcome_family": fam, "k": k, "n": len(rows),
                        "source": src})  # fmt: skip
    write_csv(FIG_DATA / "fig12_outcomes.csv", out)


def main() -> int:
    strategy()
    m7d = model_comparison()
    latency()
    m8b = faz8b()
    final_rows = final_r3()
    generalization(m7d, m8b, final_rows)
    stages(final_rows)
    outcomes(final_rows)
    fields = ["metric_id", "experiment_id", "phase", "benchmark", "system_version", "model", "strategy",
              "metric_name", "numerator", "denominator", "value", "unit", "ci95", "statistical_test",
              "source_file", "method", "interpretation", "limitations", "analysis_status"]  # fmt: skip
    write_csv(DATA / "verified_metrics.csv", METRICS, fields)
    (DATA / "verification_checks.json").write_text(
        json.dumps(CHECKS, ensure_ascii=False, indent=1), "utf-8", newline="\n"
    )
    failed = [c for c in CHECKS if not c["ok"]]
    print(f"{len(METRICS)} metrics, {len(CHECKS)} checks, {len(failed)} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
