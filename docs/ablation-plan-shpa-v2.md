# SHPA-v2 ablation planı (FAZ 8C-1C; hazırlandı, ÇALIŞTIRILMADI)

Bu plan, sonraki gerçek LLM deneyinde FAZ 8C değişikliklerinin etkilerini ayrı ayrı ölçmek
için sürümleri ve yapılandırmaları tanımlar. **Çalıştırılması ayrı onay ve önceden kayıt
gerektirir.**

## 1. Sürümler

| Sürüm | Tanım | Yapılandırma |
|---|---|---|
| SHPA-v1 | FAZ 8B'de değerlendirilen dondurulmuş sistem (commit `0403ea1` kodu; v2 bağlam, analysis-v1, patch-v2, exact-v1, fail-closed yok) | `experiments/configs/validation-v1.yaml`; sonuçlar `experiments/archive/validation-v1-1` |
| SHPA-v2-A | v1 + `fail-closed-v1` doğrulama (FAZ 8C-1A) | `experiments/configs/shpa-v2-a-dev.yaml` |
| SHPA-v2-B | v2-A + context builder v3 (bağlam bütçesi 3500) + `prompt-budget-v1` (6144) | `experiments/configs/shpa-v2-b-dev.yaml` |
| SHPA-v2-C | v2-B + `analysis-v2` / `analysis-validation-v2` + `safe-v2` | `experiments/configs/shpa-v2-c-dev.yaml` |

**Yapılandırma kimliği farkları** (`ExperimentConfig.identity()`; testle sabitlendi):

| Karşılaştırma | Farklı alanlar (ad ve açıklama dışında) |
|---|---|
| v1 → v2-A | yok |
| v2-A → v2-B | `context_builder` (v2 → v3), `context_max_tokens` (3500), `prompt_budget` (8192/2048) |
| v2-B → v2-C | `analysis_prompt_version` (analysis-v2), `patch_apply_policy` (safe-v2) |

**Ortak ayarlar:** üç yapılandırmada da modeller (qwen2.5 3B/7B, digest'ler), `num_ctx` 8192,
`max_output_tokens` 2048, `retry_no_feedback`, `block_replacement`, `patch-v2`, 3 tekrar,
`model_blocks` sırası, sıra tohumu, model izolasyonu, bellek koruması ve Docker çalıştırıcısı
FAZ 8B ile aynıdır.

### SHPA-v1 ile v2-A arasındaki sınır

- `fail-closed-v1` mevcut kodda koşulsuzdur; SHPA-v1 aynen yeniden çalıştırılamaz.
- v1 → v2-A karşılaştırması, arşivlenmiş sonuçlar ile yeni çalıştırma arasındadır.
- FAZ 8B ile bu çalıştırma arasında zaman ve ortam farkları vardır. Ollama, sürücü ve donanım
  durumu kaydedilir ama eşitlenemez.
- **Beklenen fark:** baseline'ı değerlendirilemeyen denemeler (8B'de yalnızca pozisyon 71)
  LLM'e gitmeden `infra_error` olur. Başarı ölçütü değişmez.

## 2. Benchmark ve veri sızıntısı

- **Geliştirme ölçümü:** yapılandırmalar `benchmark/validation-v1`'i kullanır. Bu vakalar FAZ
  8C-0/1B/1C'de incelendiği için sonuçlar **geliştirme ölçümüdür** (dosya adlarındaki `-dev`
  eki bunu belirtir).
- **Doğrulayıcı iddia için:** FAZ 8C-0 §8.3'teki gibi yeni, önceden kayıtlı bağımsız bir küme
  (`validation-v2`) gerekir. Bu kümenin seçimi bu planın parçası değildir.

## 3. Karşılaştırmalar ve ölçütler (önerilen)

**Birincil karşılaştırmalar** (vaka düzeyinde eşleştirilmiş):
1. v2-A ile v2-B: bağlam ve istem bütçesinin etkisi.
2. v2-B ile v2-C: analiz ve patch güvenilirliğinin etkisi.

**İkincil karşılaştırma:** v1 (arşiv) ile v2-A, yalnızca tanımlayıcı amaçla (bkz. §1 sınırı).

**Ölçütler** (mevcut `outcome-taxonomy-v1` ve analiz araçlarıyla):
- E2E başarı oranı (yalnızca `VERIFIED`); Strict oranı.
- Analiz sonuçları:
  - şema geçerliliği;
  - testi suçlama ve test dosyası hedefleme oranı (v2 doğrulayıcısı ile her sürüm için sonradan
    ölçülebilir);
  - gerekçeli ret.
- Patch sonuçları:
  - `block_not_found`, `syntax_error_after_patch`, `test_file_forbidden`,
    `block_outside_shown_context`;
  - uygulanan patch'lerin test sonucu.
- İstem:
  - `prompt_fit.reduced` / reddedilen istek sayısı;
  - gönderilen isteklerin en büyük tokenı (≤ 6144 olmalı);
  - JSON onarım oranı ve çıktı kesilme oranı.
- Maliyet: istem ve çıktı tokenı, gecikme.

**İstatistik:**
- Birim vakadır; tekrarlar bağımsız gözlem sayılmaz.
- Daha önceki fazlarda olduğu gibi işaret testi ve küme bootstrap kullanılır.
- Çoklu karşılaştırma için Holm düzeltmesi uygulanır.
- 11–12 vaka ile güç düşüktür; sonuçlar etki büyüklüğü ve güven aralığıyla raporlanmalıdır.

## 4. Çalıştırma öncesi gerekenler (onay sırasında)

- **Önceden kayıt:** yapılandırma karmaları, sıra karması, durdurma kuralları ve birincil
  ölçütler dondurulur.
- **Tokenizer:** bütçe için her modelin GGUF dosyası yerelde bulunmalı ve manifest
  yapılandırmadaki digest'i içermelidir; yoksa deney başlamaz.
- **Süre tahmini:** her yapılandırma 72 deneme (12 vaka × 2 model × 3 tekrar). FAZ 8B süresine
  göre kabaca birkaç saat; ön ölçümle güncellenmelidir.
- **Sıra:** üç yapılandırmanın sırası ve aralarındaki model durumu (prompt önbelleği) önceden
  belirlenmelidir.
