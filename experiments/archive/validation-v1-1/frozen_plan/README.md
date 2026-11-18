# Dondurulmuş plan: `validation-v1` (FAZ 8B; ÇALIŞTIRILMADI, ayrı onay gerekir)

72 deneme: `benchmark/validation-v1` içindeki 12 desteklenen vaka × Qwen2.5 3B ve 7B ×
`retry_no_feedback` × 3 tekrar. Protokol: `docs/validation-set-protocol.md` (bölüm C).

**Planın üretimi:**

    python scripts/run_benchmark.py --config experiments/configs/validation-v1.yaml \
        --dry-run --experiment-run-id validation-v1-1 --write-plan experiments/plans/validation-v1

**Çalıştırma** (ayrı onaydan sonra; planlanan sıra farklıysa yürütücü hiçbir şey yazmadan
reddeder):

    python scripts/run_benchmark.py --config experiments/configs/validation-v1.yaml \
        --experiment-run-id validation-v1-1 \
        --expect-schedule-sha256 5960398e7135738fd9abfc34253417f222f310e41e9840a85c0803b29cae9e74

| Alan | Değer |
|---|---|
| Benchmark | shpa-validation 1.0.0, manifest SHA-256 `db8e18eb875989a2394550fd9a769640aaf29c0706bdb1df90b891a5d54c6610` |
| Yapılandırma | `config_sha256` `a5ecd495c0d5bac7b87d6f9cdf5fe71102a6e5973eff5b17e6946c44d0c804e2`; dosya SHA-256 `3afcb2e9ebaa394e8689b932d3e5a34bb512206d20c29bd7d8c376b38754ecfa` |
| Plan | `schedule_sha256` `5960398e7135738fd9abfc34253417f222f310e41e9840a85c0803b29cae9e74`; sıra `model-blocks-v1`, `order_seed` 20261118 |
| Analiz | `model-analysis-v1`; küçük örneklem nedeniyle betimsel ve keşifsel |
| Tahmini süre | yaklaşık 2,5 saat (aralık 2–3,5 saat) |
