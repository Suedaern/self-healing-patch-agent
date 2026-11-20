# Dondurulmuş deney planı: SHPA-v2 A/B/C ablation, revizyon r2 (FAZ 8C-2B; ÇALIŞTIRILMADI)

Protokol: `docs/ablation-protocol-v2.md` ve ek `docs/ablation-protocol-v2-r2.md`. Plan, hiçbir
model sonucu yokken donduruldu. Eski plan `experiments/plans/shpa-v2-ablation/` korunur.

| Dosya | İçerik |
|---|---|
| `plan.json` | `abc-latin-blocks-v1` tasarımı: kollar, yapılandırma karmaları, 6 yuva, 18 blok çalıştırması, denetimler ve `plan_sha256` |
| `schedule_a.json`, `schedule_b.json`, `schedule_c.json` | Kol başına 312 denemelik sıra (52 vaka × 2 model × 3 tekrar) |
| `cost_estimate.json` | Pilot, orta ve tam seçenekler için süre tahmini (FAZ 7D-2 ve 8B arşivlerinden; ölçüm değildir) |

- **Üretim:** `scripts/freeze_ablation_plan.py --out experiments/plans/shpa-v2-ablation-r2
  --config-suffix=-r2` ve `scripts/estimate_ablation_cost.py`.
- **Kimlik:** `plan_sha256` `feb238f3799b4ce8c96dfb5c3327bd5b3ef75018481cda7e82cac60eb502b7c3`;
  benchmark `shpa-validation` 2.1.0 (`80ae73ac402c…`); yapılandırmalar
  `experiments/configs/shpa-v2-{a,b,c}-r2.yaml`.
- **Değişen tek şey benchmark:** tasarım, seed `20261120`, yuva sırası, analiz
  (`ablation-analysis-v1`) ve bileşenler eski planla aynıdır.
- **Çalıştırma:** `scripts/run_ablation.py`, `--i-have-approval` olmadan reddeder. Plan veya bir
  kolun yapılandırması değişmişse de reddeder. Tam ablation ayrı onay gerektirir.
