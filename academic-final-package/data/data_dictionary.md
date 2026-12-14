# Veri sözlüğü

Bütün CSV dosyaları UTF-8 kodlamalıdır. Ondalık ayırıcı noktadır (`0.2993`). Belgelerde Türkçe yazımla virgül kullanılır (`0,2993`). Boş hücre "uygulanmaz" ya da "kayıt yok" anlamına gelir; hiçbir boş hücre tahminle doldurulmadı.

Bütün dosyalar arşivlerden salt okunur olarak `scripts/build_data.py` (metrikler, şekil verileri) ve `scripts/build_appendix.py` (ekler) ile üretildi.

## `verified_metrics.csv` (87 metrik)

| Sütun | Anlam |
|---|---|
| `metric_id` | M001–M087; belgelerde köşeli parantezle atıf yapılır |
| `experiment_id` | Arşiv adı (ör. `strategy-ablation-v1-1`) ya da final r3 grubu |
| `phase` | FAZ 7C-2, 7D-2, 8B, final r3 |
| `benchmark` | Benchmark adı, sürümü ve desteklenen vaka sayısı |
| `system_version` | Bağlam oluşturucu, istem, doğrulama ve uygulama politikası sürümleri |
| `model` | Qwen2.5-3B, Qwen2.5-7B ya da iki model birlikte |
| `strategy` | `single` (Tek), `retry_no_feedback` (YD), `retry_with_feedback` (YD+GB) |
| `metric_name` | Ölçüt kodu (aşağıda) |
| `numerator`, `denominator` | Oranlar için pay ve payda; diğer ölçütlerde boş olabilir |
| `value` | Hesaplanan değer. Tanımsızsa `TANIMSIZ` (İng. UNDEFINED) |
| `unit` | `oran (deneme)`, `oran (desteklenen deneme)`, `oran (adım)`, `oran farkı (vaka ortalaması)`, `fark (vaka ortalaması)`, `s`, `token/s`, `MiB`, `çağrı`, `s / başarılı onarım`, `token / başarılı onarım` |
| `ci95` | %95 güven aralığı `[alt, üst]` (ör. `[0.015, 0.3637]`); aralık verilmeyen ölçütlerde boş |
| `statistical_test` | Test adı, yöntem (`exact` / `monte_carlo`), p ve varsa Holm p. Boş, `yok` ya da `yok (betimsel)`: test yapılmadı |
| `source_file` | Değerin okunduğu arşiv dosyası (depo köküne göre) |
| `method` | Hesaplama yöntemi |
| `interpretation` | Yorumlama notu |
| `limitations` | Ölçüte özgü sınırlılık |
| `analysis_status` | Aşağıdaki tablo |

**`analysis_status` değerleri:**

| Değer | Anlam | Sayı |
|---|---|---|
| `primary_preregistered` | Önceden kayıtlı birincil ölçüt | 10 |
| `secondary_preregistered` | Önceden kayıtlı ikincil ölçüt, çoklu karşılaştırma düzeltmeli | 5 |
| `secondary_preregistered_unadjusted` | Önceden kayıtlı ikincil ölçüt, düzeltmesiz | 5 |
| `descriptive_preregistered` | Önceden kayıtlı betimsel ölçüt | 19 |
| `descriptive` | Betimsel ölçüt | 33 |
| `post_hoc` | Sonradan eklenen analiz (ör. 7C-2 Strict, errata E2) | 6 |
| `post_hoc_descriptive` | Sonradan eklenen betimsel analiz (ör. vaka düzeyi Wilson aralıkları) | 9 |

**Başlıca `metric_name` değerleri:**

| Kod | Anlam |
|---|---|
| `e2e_rsr` | Desteklenen bütün denemelerde doğrulanmış onarım oranı |
| `strict_rsr` | Altyapı, desteklenmeyen, yeniden üretilemeyen ve geçersiz çıktı sonuçları paydadan çıkarılmış oran |
| `first_attempt_success` | İlk yama denemesinde doğrulanmış onarım oranı |
| `fark_*` | Eşleşik vaka ortalaması farkı |
| `*_median` | Medyan |
| `*_per_successful_repair` | Toplam / başarılı onarım sayısı |
| `cost_per_successful_repair` | Sıfır başarıda `TANIMSIZ` (M069, M078) |
| `e2e_verified`, `analysis_valid`, `analysis_correct_file`, `trials_with_patch_step`, `trials_with_applied_patch`, `patch_schema_valid_steps`, `patch_applied_steps` | Final r3 aşama ölçütleri |
| `e2e_rsr_case_level_ci` | Vaka düzeyi aralık (fig08) |

Tanımlar: `docs/metrics-definition.md`.

## `figure_data/`

| Dosya | Şekil | Sütunlar |
|---|---|---|
| `fig06_strategy_rates.csv` | fig06 (a) | `strategy`, `label`, `metric`, `k`, `n`, `rate`, `status` |
| `fig06_strategy_contrasts.csv` | fig06 (b), Tablo 6 | `contrast`, `metric`, `difference`, `ci_low`, `ci_high`, `p`, `p_holm`, `cases`, `units`, `test`, `status`, `source` |
| `fig07_model_rates.csv` | fig07 (a) | `model`, `label`, `metric`, `k`, `n`, `rate`, `status` |
| `fig07_model_contrasts.csv` | fig07 (b), Tablo 6 | `contrast`, `metric`, `difference`, `ci_low`, `ci_high`, `p`, `cases`, `units`, `test`, `status` |
| `fig08_generalization.csv` | fig08 | `group`, `label`, `benchmark`, `system`, `model`, `k`, `n`, `cases`, `rate`, `ci_low`, `ci_high`, `ci_method` (serbest metin: vaka kümeli bootstrap, 10 000 örnek, seed 20261214; ya da sıfır başarıda vaka düzeyi Wilson), `status`, `source` |
| `fig09_latency.csv` | fig09 (ham değerler) | `panel` (`trial_s`, `llm_provider_s`, `docker_test_s`, `model_load_s`), `model`, `value` (s), `source` |
| `fig09_latency_summary.csv` | fig09 (kutu istatistikleri) | `panel`, `model`, `n`, `min`, `q1`, `median`, `q3`, `max` |
| `fig11_stages.csv` | fig11 | `phase` (`pilot` / `eval`), `arm` (A/B/C), `level` (`deneme` / `yama adımı`), `stage`, `label`, `k`, `n` |
| `fig12_outcomes.csv` | fig12 | `experiment`, `model`, `outcome_family`, `k`, `n`, `source` |

`fig12_outcomes.csv` içindeki `outcome_family` değerleri: `repaired`, `invalid_patch`, `patch_apply_failed`, `test_failure`, `schema_invalid`, `model_declined`, `llm_limit`, `llm_timeout`, `provider_error`, `infrastructure`, `not_attempted`. Eşleme kuralı `scripts/build_data.py` içindedir.

## Diğer dosyalar

| Dosya | İçerik |
|---|---|
| `verification_checks.json` | Önceki faz raporlarındaki değerlerle 19 çapraz kontrol (`expected`, `actual`, `ok`, `source`) |
| `integrity_report.json` | Depo durumu, SHA256SUMS ve dondurma manifesti doğrulaması (`scripts/verify_integrity.py`) |
| `figure_qc.json` | Şekil etiketleri ile CSV satırlarının karşılaştırması (`scripts/check_figures.py`) |
| `test_collection_by_file.csv` | `file`, `collected_all_markers`: dosya başına toplanan test sayısı (`pytest --collect-only -m ""`) |
| `static_checks.txt` | ruff ve mypy çıktısı |
