# ruff: noqa: RUF001, E501 - Turkish labels and long table headers of the paper outputs are intentional
"""Markdown result tables of the final experiments from results.json (NO model call).

Usage (project root)::

    python experiments/final-results/scripts/final_tables.py <results_dir>   # writes tables.md
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

MODELS = {"qwen2.5-3b": "3B", "qwen2.5-7b": "7B"}
PHASES = {"pilot": "Geliştirme pilotu (r3, FAZ 8B geliştirme vakaları)",
          "eval": "Bağımsız değerlendirme (shpa-validation 2.1.0 alt kümesi)"}  # fmt: skip


def rate(w: dict[str, Any]) -> str:
    if not w or not w.get("n"):
        return "–"
    lo, hi = w["ci95"]
    return f"{w['k']}/{w['n']} ({w['rate']:.2f}; {lo:.2f}–{hi:.2f})"


def frac(w: dict[str, Any]) -> str:
    return f"{w['k']}/{w['n']}" if w and w.get("n") else "–"


def codes(d: dict[str, int]) -> str:
    return ", ".join(f"{k} {v}" for k, v in sorted(d.items(), key=lambda x: (-x[1], x[0]))) or "–"


def cells(phase: dict[str, Any]) -> list[tuple[str, str, dict[str, Any]]]:
    out = []
    for arm, per in phase["per_arm"].items():
        for model, label in MODELS.items():
            out.append((arm, label, per[model]))
    return out


def phase_tables(name: str, p: dict[str, Any]) -> list[str]:
    lines = [f"## {PHASES[name]}", ""]
    o = p["overall"]
    lines += [
        f"Denemeler: {o['trials']} ({o['supported_trials']} desteklenen, "
        f"{o['unsupported']['trials']} desteklenmeyen). Oturumlar: "
        + "; ".join(
            f"{a} {r['started_at'][11:19]}–{r['finished_at'][11:19]} UTC, durum {r['status']}"
            for a, r in p["runs"].items()
        )
        + ".",
        "",
        "### Onarım ve aşama başarıları (desteklenen denemeler; oran ve Wilson %95 aralığı)",
        "",
        "| Kol | Model | Doğrulanmış E2E onarım | İlk denemede başarı | Analiz geçerli (şema) "
        "| Analiz doğru dosya | Model analizi reddetti |",
        "|---|---|---|---|---|---|---|",
    ]
    for arm, model, m in cells(p):
        lines.append(
            f"| {arm} | {model} | {rate(m['e2e_verified'])} | {rate(m['first_attempt_success'])} "
            f"| {frac(m['analysis_valid'])} | {frac(m['analysis_correct_file'])} "
            f"| {m['model_declined_analysis']} |"
        )
    for model, label in MODELS.items():
        m = p["per_model"][model]
        lines.append(
            f"| tümü | {label} | {rate(m['e2e_verified'])} | {rate(m['first_attempt_success'])} "
            f"| {frac(m['analysis_valid'])} | {frac(m['analysis_correct_file'])} "
            f"| {m['model_declined_analysis']} |"
        )
    lines += [
        "",
        "### Yama üretimi, uygulama ve güvenlik retleri (desteklenen denemeler)",
        "",
        "| Kol | Model | Yama adımı olan deneme | Yama adımı | Şema geçerli adım | Uygulanan adım "
        "| Uygulanan yamalı deneme | Referans dosyayı hedefleyen deneme | Güvenlik reddi | Ret kodları |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for arm, model, m in cells(p):
        lines.append(
            f"| {arm} | {model} | {frac(m['trials_with_patch_step'])} | {m['patch_steps']} "
            f"| {frac(m['patch_schema_valid_steps'])} | {frac(m['patch_applied_steps'])} "
            f"| {frac(m['trials_with_applied_patch'])} "
            f"| {frac(m['trials_patch_targets_reference_file'])} "
            f"| {m['patch_security_rejections']} | {codes(m['patch_rejection_codes'])} |"
        )
    lines += [
        "",
        "### Başarısızlık nedenleri (son durum kodu, desteklenen denemeler) ve desteklenmeyen vakalar",
        "",
        "Sınıflandırıcı etiketi benchmark manifestosundaki `supported` alanıyla karşılaştırılır: "
        "desteklenen vakanın sınıflandırıcıca reddi bir yanlış ret, desteklenmeyen vakanın "
        "LLM'e gitmesi bir yanlış kabuldür.",
        "",
        "| Kol | Model | Sonuç kodları (desteklenen) | Desteklenen ama sınıflandırıcı reddetti "
        "| Desteklenmeyen: sınıflandırıcı reddi / LLM'den önce duran / deneme "
        "| Desteklenmeyen sonuç kodları |",
        "|---|---|---|---|---|---|",
    ]
    for arm, model, m in cells(p):
        u = m["unsupported"]
        lines.append(
            f"| {arm} | {model} | {codes(m['outcome_codes_supported'])} "
            f"| {m['supported_rejected_by_classifier']} "
            f"| {u['rejected_before_llm']} / {u['stopped_before_llm']} / {u['trials']} "
            f"| {codes(u['outcome_codes'])} |"
        )
    lines += [
        "",
        "### Token kullanımı, istem teşhisi ve kırpılma şüphesi",
        "",
        "| Kol | Model | LLM çağrısı | Başarısız çağrı | Giriş token (sağlayıcı) | Çıkış token "
        "| En büyük tam istem | Kırpılma şüphesi (çağrı / deneme) | num_ctx aşan çağrı "
        "| Bütçe: en büyük son istem / kısaltılan / ret |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for arm, model, m in cells(p):
        budget = (
            f"{m['budget_max_tokens_final']} / {m['budget_reduced_prompts']} / "
            f"{m['budget_exceeded_refusals']}"
            if m["budget_max_tokens_final"]
            else "bütçe yok"
        )
        lines.append(
            f"| {arm} | {model} | {m['llm_calls']} | {m['llm_failed_calls']} | {m['input_tokens']} "
            f"| {m['output_tokens']} | {m['max_exact_prompt_tokens'] or '–'} "
            f"| {m['prompt_truncation_suspected_calls']} / {m['prompt_truncation_suspected_trials']} "
            f"| {m['prompt_exceeds_context_calls']} | {budget} |"
        )
    lines += [
        "",
        "### Gecikme ve kaynak kullanımı",
        "",
        "| Kol | Model | Deneme süresi medyanı [Ç1–Ç3] (s) | LLM süresi medyanı (s) "
        "| Çağrı/deneme medyanı | Çıkış hızı medyanı (token/s) | LLM belleği (MiB) "
        "| LLM VRAM (MiB) | GPU kullanımı en fazla (MiB) | Deneme içi en düşük kull. RAM (MiB) "
        "| Bellek baskılı deneme |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for arm, model, m in cells(p):
        t, lat = m["trial_s_supported"], m["llm_latency_s_supported"]
        cps, tps = m["llm_calls_per_supported_trial"], m["output_tokens_per_s"]
        lines.append(
            f"| {arm} | {model} | {t.get('median', '–')} [{t.get('q1', '–')}–{t.get('q3', '–')}] "
            f"| {lat.get('median', '–')} | {cps.get('median', '–')} | {tps.get('median', '–')} "
            f"| {m['llm_memory_mib_max'] or '–'} | {m['llm_vram_mib_max'] or '–'} "
            f"| {m['gpu_used_mib_max'] or '–'} | {m['monitor_min_available_mib'] or '–'} "
            f"| {m['monitor_trials_with_pressure']} |"
        )
    lines += ["", "### Oturum bazında makine kaynakları (1 s örnekleme)", "",
              "| Kol | Örnek | En düşük / medyan kull. RAM (MiB) | 768 MiB altı örnek "
              "| En fazla GPU belleği (MiB) | Ort. GPU kullanımı (%) | En fazla sayfa dosyası (MiB) "
              "| Bellek koruması durması |",
              "|---|---|---|---|---|---|---|---|"]  # fmt: skip
    for arm, r in p["runs"].items():
        h = r["host_window"]
        lines.append(
            f"| {arm} | {h['samples']} | {h['min_available_mib']} / {h['median_available_mib']} "
            f"| {h['samples_below_768_mib']} | {h['max_gpu_memory_used_mib']} "
            f"| {h['mean_gpu_utilization_pct']} | {h['max_pagefile_usage_mib']} "
            f"| {len(r['memory_guard_aborts'])} |"
        )
    lines += ["", "### Eşleşik karşılaştırmalar (aynı vaka ve model / aynı vaka ve kol)", "",
              "Uyumsuz çift sayıları betimseldir; hipotez testi yapılmadı.", "",
              "| Ölçüm | Karşılaştırma | Eşleşik birim | İkisi de | Yalnız ilki | Yalnız ikincisi "
              "| Hiçbiri |", "|---|---|---|---|---|---|---|"]  # fmt: skip
    names = {"success": "Doğrulanmış onarım", "analysis_correct_file": "Analiz doğru dosya",
             "patch_targets_reference_file": "Yama referans dosyayı hedefliyor"}  # fmt: skip
    for c in p["paired_discordance"]:
        x, y = c["pair"].split(" vs ")
        lines.append(
            f"| {names[c['measure']]} | {c['pair'].replace('qwen2.5-', '')} | {c['matched_units']} "
            f"| {c['both']} | {c[f'only_{x}']} | {c[f'only_{y}']} | {c['neither']} |"
        )
    s = p["safety"]
    lines += ["", "### Güvenlik ve bütünlük", "",
              "| Koşul | Sonuç |", "|---|---|",
              f"| Desteklenmeyen vakada başarı / kanıtsız VERIFIED | "
              f"{s['verified_without_evidence_or_unsupported_success']} |",
              f"| Güvenlik doğrulamasını geçmeden uygulanan yama | "
              f"{s['applied_without_security_valid']} |",
              f"| PR işlemi / webhook | {s['pull_request_operations']} / {s['webhook_deliveries']} |",
              f"| Bellek koruması durması | {s['memory_guard_aborts']} |", ""]  # fmt: skip
    return lines


def main() -> int:
    d = Path(sys.argv[1])
    results = json.loads((d / "results.json").read_text("utf-8"))
    lines = ["# Sonuç tabloları (betimsel; `final_analysis.py` çıktısından üretildi)", "",
             "Geliştirme pilotu ile bağımsız değerlendirme ayrı tablolardadır ve birleştirilmez. "
             "Oranlar deneme birimindedir; parantez içi Wilson %95 aralığıdır. Küçük örneklem "
             "nedeniyle hiçbir fark istatistiksel olarak yorumlanmaz.", ""]  # fmt: skip
    for name, p in results["phases"].items():
        part = phase_tables(name, p)
        lines += part
        # one file per phase, so the paper documents can embed it unchanged
        (d / f"tables_{name}.md").write_text("\n".join(part), "utf-8", newline="\n")
    (d / "tables.md").write_text("\n".join(lines), "utf-8", newline="\n")
    print(d / "tables.md")
    return 0


if __name__ == "__main__":
    sys.exit(main())
