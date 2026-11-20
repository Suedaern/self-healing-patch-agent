# Dondurulmuş deney planı: SHPA-v2 A/B/C ablation (FAZ 8C-2A; ÇALIŞTIRILMADI)

Protokol: `docs/ablation-protocol-v2.md`. Plan, hiçbir model sonucu yokken donduruldu.

| Dosya | İçerik |
|---|---|
| `plan.json` | `abc-latin-blocks-v1` tasarımı: kollar, yapılandırma karmaları, 6 yuva, 18 blok çalıştırması, denetimler ve `plan_sha256` |
| `schedule_a.json`, `schedule_b.json`, `schedule_c.json` | Kol başına 210 denemelik sıra ve karması (`expected_schedule_sha256`) |
| `cost_estimate.json` | Pilot, orta ve tam seçenekler için süre tahmini (FAZ 7D-2 ve 8B arşivlerinden; ölçüm değildir) |

- **Üretim:** `scripts/freeze_ablation_plan.py` ve `scripts/estimate_ablation_cost.py`.
- **Kimlik:** `plan_sha256` `0120ae3892100c426b3b7a198f777dea8834a80cd425f3dcc721370a0e0d9ce8`;
  benchmark `shpa-validation` 2.0.0 (`175277cf45d5…`).
- **Çalıştırma:** `scripts/run_ablation.py`, `--i-have-approval` olmadan reddeder. Plan veya bir
  kolun yapılandırması değişmişse de reddeder. Gerçek çalıştırma ayrı onay gerektirir.
