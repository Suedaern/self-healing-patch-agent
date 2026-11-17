# Dondurulmuş plan: `model-comparison-v1` (294 deneme; ÇALIŞTIRILMADI, ayrı onay gerekir)

Bu dizin, 3B–7B model karşılaştırmasının gerçek çalıştırmadan **önce** sabitlenen planıdır.

**Planın üretimi:**

    python scripts/run_benchmark.py --config experiments/configs/model-comparison-v1.yaml \
        --dry-run --experiment-run-id model-comparison-v1-1 --write-plan experiments/plans/model-comparison-v1

**Çalıştırma** (planlanan sıra farklıysa yürütücü hiçbir şey yazmadan reddeder):

    python scripts/run_benchmark.py --config experiments/configs/model-comparison-v1.yaml \
        --experiment-run-id model-comparison-v1-1 \
        --expect-schedule-sha256 94e589d5c3a665d15903fdff900ee2a35e070d892c0d63c418cb8a70ea6badee

| Alan | Değer |
|---|---|
| Kod | commit `855a25f` |
| Yapılandırma | `experiments/configs/model-comparison-v1.yaml`; `config_sha256` `532aae67112632b2dc799c8114acbc87c35629cacd5fa7ed0ffe805f06abefff`; dosya SHA-256 `cc0366b662efaa8cb0302ef0c52efa3dbf073d5bcf363311f070787493ee2789` |
| Plan | `schedule_sha256` `94e589d5c3a665d15903fdff900ee2a35e070d892c0d63c418cb8a70ea6badee` |
| Matris | 49 vaka × {`qwen2.5-3b`, `qwen2.5-7b`} × `retry_no_feedback` × 3 tekrar = 294 |
| Modeller | 3B `357c53fb659c5076de1d65ccb0b397446227b71a42be9d1603d46168015c9e4b`; 7B `845dbda0ea48ed749caafd9e6037047aa19acfcfd82e704d7ca97d631a0b697e` |
| Sıra | `model-blocks-v1`: 3B, 7B, 7B, 3B, 3B, 7B; `order_seed` 20261117; `min_case_gap` 3 (planlanan en küçük aralık 5) |
| Koruma | model izolasyonu açık; bellek koruması 768 MiB / 15 s / 4 yeniden okuma |
| Analiz | `model-analysis-v1` (birincil E2E RSR, vaka düzeyinde eşleştirilmiş); `docs/model-comparison-protocol.md` §8 |
| Ön doğrulama | sahte LLM 294/294, kesinti + resume: `experiments/archive/model-comparison-v1-oracle-validation-r1` |
| Teknik ön kontrol | gerçek modeller, model başına 1 çağrı: `experiments/archive/model-comparison-v1-precheck-1` |
| Yerel etiket | `model-comparison-v1-plan` |

Dosyaların SHA-256 değerleri FAZ 7D-1 raporunda verilmiştir.
