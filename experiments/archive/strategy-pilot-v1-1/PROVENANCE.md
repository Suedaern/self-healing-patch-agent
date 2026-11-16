# Arşiv: `strategy-pilot-v1-1` (üç stratejili pilot, FAZ 7C-1)

Bu arşiv, `single`, `retry_no_feedback` ve `retry_with_feedback` stratejilerinin 14 vaka üzerinde
çalıştırıldığı pilotun kaydıdır.

- **Kapsam:** 14 vaka × 3 strateji × 1 tekrar = 42 deneme.
- **Amaç:** altyapı ve uygulanabilirlik kontrolü.
- **Yorum sınırı:** etki tahmini veya hipotez testi değildir ve ana deneyle birleştirilmez.
- **Kopyalama:** ham dosyalar `data/benchmarks/strategy-pilot-v1-1/` altından bayt düzeyinde
  kopyalanmıştır.
- **Dahil edilmeyenler:** `runs/` dizini (çalışma alanları, depolar, tam prompt artefaktları).
- **Türetilmiş dosyalar:** `pilot_cases.csv` ve `pilot_checks.json`, deney bittikten sonra salt
  okunur betiklerle üretilmiştir (`analysis_scripts/`). İzolasyon kontrolleri bu betikle tam
  prompt artefaktları üzerinde yapılmıştır.
- **Bütünlük:** tüm dosyalar `SHA256SUMS` ile korunur.

| Alan | Değer |
|---|---|
| `experiment_run_id` | `strategy-pilot-v1-1` |
| Yapılandırma | `config.yaml` (= `experiments/configs/strategy-pilot-v1.yaml`), `config_sha256` = `bf44d5b6972a30c3fdecc73113475994286ca61b0126210c56f7c4eaaffd0f10` |
| Benchmark | `shpa-bench` 1.0.0, `7b50d1f3cb044193403291d85b38fc0a6cc4657476576d3f864144552bbd2241` |
| Git commit | `a376f0e4a3e95fcf6e23e36c72f4e0482b13110d`, `git_dirty` = `False` |
| Sistem sürümü | context builder v2, classifier v1, `analysis-v1`, `patch-v2`, `attempt-feedback-v1`, `retry-neutral-v1` (şablon SHA-256 `a767fe3c857e872fdeaa981bd949ee4adc8b8342bcfea29bdb83d2a108336dd8`), `patch-diag-v1` |
| Model | `qwen2.5:3b-instruct-q4_K_M`, digest `357c53fb659c5076de1d65ccb0b397446227b71a42be9d1603d46168015c9e4b`; temperature 0, seed 42, num_ctx 8192, max_output_tokens 2048 |
| Ollama | `http://127.0.0.1:11434`, `llm_connection: per_request` |
| Docker | 29.9.2, `self-healing-test-runner:py3.13`, `sha256:6473efb1a24c0babb89a3adb79168716e858fddad2cc998a39567104de976b45` |
| Sıra | `counterbalanced-v1`, `order_seed` 20261116; planlanan sıra `schedule.json`, gerçek sıra `executions.csv` (aynı) |
| Zaman (UTC) | 2026-11-16 13:21:15 → 13:42:46 (1 291 s); ısınma 6,1 s (yükleme 5,6 s) |
| Kesinti / resume | Yok; 42/42 `COMPLETED`, tek oturum |
| PR / GitHub | `.env` yok, PR yayınlama kapalı |

## Sonuç özeti (betimsel)

- **Başarı:** `single` 1/14 (`att-07`); `retry_no_feedback` 2/14 (`syn-02` 1. denemede, `att-07`
  2. denemede); `retry_with_feedback` 1/14 (`syn-02` 1. denemede).
- **Yinelenen patch (`duplicate_patch`):** `retry_no_feedback`'te 6 denemede toplam 7 kez,
  `retry_with_feedback`'te 2 denemede toplam 3 kez.
- **Prompt önbelleği bulgusu:**
  - Analiz girdisi 14 vakanın 14'ünde üç stratejide aynıdır.
  - Analiz çıktısı 12 vakada "ABB" desenindedir: bloğun ilk çağrısı istemi tam değerlendirir
    (`prompt_eval` 2–9,5 s); 2. ve 3. çağrı önbellekten yararlanır (`prompt_eval` ≈ 20 ms) ve
    birbirine eş, ilkinden farklı bir çıktı üretir.
  - Sonuç: sıcaklık 0'da çıktı, blok içi konuma (Ollama prompt önbelleğine) bağlıdır.
- **Belirlenimsizlik:** birden çok kez görülen 28 LLM girdisinin 16'sı farklı çıktı vermiştir.

## Bilinen ölçüm boşlukları

- **cgroup:** 73 test kaydının 60'ında cgroup değeri doludur. Eksik 13 kayıt bağımlılık
  kurulumu başarısız olan (`dep-*`) koşulardır; bu koşularda pytest çalışmadı. Docker stats
  değerleri boştur (`null`).
- **LLM süreci CPU'su:** ölçülmüyor.
- **Ollama önbelleği:** önbellek kullanımı doğrudan ölçülmüyor; yalnızca çağrı başına
  `prompt_eval` süresinden çıkarılıyor.
