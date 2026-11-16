# Dondurulmuş plan: `strategy-ablation-v1` (441 deneme; ÇALIŞTIRILMADI, ayrı onay gerekir)

Bu dizin, ana deneyin gerçek çalıştırmadan **önce** sabitlenen planını içerir. Plan şu komutla
üretilmiştir:

    python scripts/run_benchmark.py --config experiments/configs/strategy-ablation-v1.yaml \
        --dry-run --experiment-run-id strategy-ablation-v1-1 --write-plan experiments/plans/strategy-ablation-v1

Onaylanırsa deney, yalnızca bu plan ile çalıştırılır. Planlanan sıra farklıysa yürütücü deneyi
hiçbir şey yazmadan reddeder:

    python scripts/run_benchmark.py --config experiments/configs/strategy-ablation-v1.yaml \
        --experiment-run-id strategy-ablation-v1-1 \
        --expect-schedule-sha256 28e611b739dd47986f92919ac33b18436c54a89d5098b75ae106639553e5cc64

| Alan | Değer |
|---|---|
| Kod | commit `c2e0d6a` (bu planı içeren commit'in üst commit'i) |
| Yapılandırma | `config_sha256` `1f0defde86d5bb5762706a219392183c9dc3c6d83682fbce823f36008e9513c1` |
| Benchmark | `shpa-bench` 1.0.0, `7b50d1f3…` |
| Model | `qwen2.5:3b-instruct-q4_K_M`, digest `357c53fb…` (deney başında yeniden doğrulanır) |
| Docker imajı | `self-healing-test-runner:py3.13`, `sha256:6473efb1…` |
| Sıra | `interleaved-v1`, seed 20261116, `min_case_gap` 3; `schedule.json`, `schedule_sha256` `28e611b7…` |
| Analiz | `strategy-analysis-v2`, `outcome-taxonomy-v1`; plan: `docs/experimental-protocol.md` §12.7 ve §12.12 |
| Önceden kayıtlı karşılaştırmalar | B − A (ek deneme bütçesi + nötr tekrar protokolü) ve C − B (eşit bütçede ayrıntılı geri bildirim koşulu; hata bilgisi, prompt uzunluğu ve içerik çeşitliliği birlikte). Holm düzeltmesi bu iki karşılaştırma üzerinde uygulanır. C − A ikincildir. |

## Deney öncesi kabul kriterleri

| # | Kriter | Durum ve kanıt |
|---|---|---|
| 1 | 441 kombinasyon eksiksiz ve tekrarsız planlanıyor | `plan.json` → `plan_check`: 441 / 441 / 441 tekil; birim testi `test_main_configuration_plans_441_unique_balanced_trials` |
| 2 | Koşulların sırası dengeli | Her strateji ve her tekrar erken / orta / geç dilimde 49'ar kez; aynı vaka art arda gelmiyor (en küçük aralık 3) |
| 3 | İlk deneme prompt'u stratejiye özgü geri bildirim içermiyor | Testler (`test_attempt_one_prompt_is_identical_across_strategies`); pilotta artefakt denetimi 0 ihlal |
| 4 | B'ye test çıktısı veya ret kodu sızmıyor | Testler ve pilot denetimi: 0 ihlal; bildirim metni ve hash'i eşleşiyor |
| 5 | C'ye doğru geri bildirim gidiyor | Pilot: tanı kaydı ile prompt ve `feedback_chars` eşleşiyor |
| 6 | Planlanan ve gerçek sıra denetlenebilir | `schedule.json` + `trial_executions` / `executions.csv`; 441'lik sahte LLM doğrulamasında birebir aynı (`experiments/archive/oracle-validation-441-r2`) |
| 7 | Model ve prompt sürümleri kaydediliyor | `system_version` (yukarıda), model digest ve prompt hash'leri her kayıtta |
| 8 | Eski arşivler değişmiyor | SHA256SUMS testleri (tüm arşivler) |
| 9 | Resume doğru çalışıyor | 150 + 291 oturumlu 441'lik doğrulama: her deneme bir kez, harness hatası yok. İlk doğrulamada bulunan dizin yeniden kullanım hatası düzeltildi (regresyon testi var) |
| 10 | Plan ve analiz yöntemi önceden donduruldu | Bu dizin ve yerel etiket `strategy-ablation-v1-plan` |

## Açık karar (onay sırasında seçilmeli)

`llm_reset` değeri: `none` (bu planda) veya `unload_before_trial`. Seçim yapılandırma
hash'ini ve planı değiştirir; plan bu durumda yeniden dondurulur. Ayrıntı: protokol §12.12.
