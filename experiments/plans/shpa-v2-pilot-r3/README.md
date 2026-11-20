# Dondurulmuş pilot planı taslağı: SHPA-v2 A/B/C r3 (FAZ 8C-2D-1; ÇALIŞTIRILMADI)

- **Amaç:** r3 bileşenlerinin (U+200B düzeltmesi, istem teşhisi, bellek koruması v2, context
  builder v4, analysis-validation-v3) gerçek model çıktısıyla teknik denetimi.
- **Ne değildir:** bağımsız doğrulama veya istatistiksel genelleme değildir; ablation ile
  birleştirilmez. Gerçek LLM pilotu ayrı onay gerektirir.
- **Vakalar:** FAZ 8C-2B pilotuyla aynı 5 geliştirme vakası (`benchmark/validation-v1`; 4
  desteklenen, 1 desteklenmeyen). Bağımsız benchmark vakası yok.
- **Boyut:** 3 kol × 5 vaka × 2 model × 1 tekrar = 30 deneme.

| Kol | Yapılandırma | `config_sha256` | `schedule_sha256` | Deney kimliği |
|---|---|---|---|---|
| A | `shpa-v2-pilot-a-r3.yaml` | `0e6c02eb005c…` | `4a510cbd847a…` | `shpa-v2-pilot-a-r3-1` |
| B | `shpa-v2-pilot-b-r3.yaml` | `1da36a7da491…` | `18b56d5dbd0c…` | `shpa-v2-pilot-b-r3-1` |
| C | `shpa-v2-pilot-c-r3.yaml` | `13a440147c1d…` | `7d0ee96f0802…` | `shpa-v2-pilot-c-r3-1` |

**Ön kontrol (`precheck.json`, LLM çağrısı yok):** geçti.
- Kollar yalnızca bileşen alanlarında ayrılıyor ve bileşenleri r3 ablation kollarıyla aynı.
- Sıralar dondurulmuş sıralarla aynı; toplam 30 deneme.
- Model özetleri eşleşiyor; ön kontrol anında yüklü model yoktu.
- Her kolda iki modelin tokenizer'ı okundu (B/C istem bütçesi, bütün kollarda istem teşhisi).
- `fail-closed-v1`, model yalıtımı, `memory-guard-v2`, `reversible-v2` doğrulandı.

**Çalıştırma (yalnızca onaydan sonra):**

    python scripts/run_benchmark.py --config experiments/configs/shpa-v2-pilot-<kol>-r3.yaml \
        --experiment-run-id shpa-v2-pilot-<kol>-r3-1 --expect-schedule-sha256 <karma>

**Yeniden ön kontrol:** `python scripts/pilot_precheck.py --plans experiments/plans/shpa-v2-pilot-r3
--out <dosya> --pilot-suffix=-r3 --main-suffix=-r3`.
