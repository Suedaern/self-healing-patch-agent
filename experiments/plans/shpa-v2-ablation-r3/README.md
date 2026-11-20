# Dondurulmuş deney planı taslağı: SHPA-v2 A/B/C ablation, revizyon r3 (FAZ 8C-2D-1; ÇALIŞTIRILMADI)

Belge: `docs/faz8c2d1-system-fixes.md` §9. r2 planı (`experiments/plans/shpa-v2-ablation-r2/`,
`feb238f3…`) korunur. Plan, hiçbir model sonucu yokken donduruldu; çalıştırma ayrı onay gerektirir.

| Dosya | İçerik |
|---|---|
| `plan.json` | `abc-latin-blocks-v1`; r2 ile aynı tasarım, seed `20261120`, yuva sırası ve benchmark; kollar `shpa-v2-{a,b,c}-r3.yaml` |
| `schedule_a.json`, `schedule_b.json`, `schedule_c.json` | Kol başına 312 denemelik sıra |
| `cost_estimate.json` | Arşiv tabanlı tahmin (FAZ 8C-2A yöntemi; r2 ile aynı girdiler, aynı sonuç) |
| `cost_estimate_pilot_based.json`, `cost_estimate_pilot_based.py.txt` | Pilotta ölçülen deneme sürelerine dayalı tahmin |

- **Kimlik:** `plan_sha256` `987407ee61a47e34e4dfc7b0fa3ca98d55454f32d473e1c9cc1517a5281b0da1`;
  benchmark `shpa-validation` 2.1.0 (`80ae73ac…`).
- **r2'den farkı (bütün kollarda):** `patch_marker_escape: reversible-v2`,
  `prompt_diagnostics: true` (prompt-diag-v1), `memory_guard.version: memory-guard-v2`.
- **Kol bileşenleri:**
  - A: context builder v2, analysis-v1, exact-v1, istem bütçesi yok (r2 ile aynı bileşenler);
  - B: context builder **v4**, 3500 token, prompt-budget-v1;
  - C: B + analysis-v2 / **analysis-validation-v3** + safe-v2.
- **Süre (pilot tabanlı merkez):** tam ablation 936 deneme ≈ 63 saat (aralık 48–95).
- **Üretim:** `python scripts/freeze_ablation_plan.py --out experiments/plans/shpa-v2-ablation-r3
  --config-suffix=-r3`.
