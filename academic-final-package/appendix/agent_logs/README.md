# EK-A: Örnek ajan günlükleri

Beş örnek, dondurulmuş deney veritabanlarından `scripts/build_appendix.py` ile salt okunur olarak (`mode=ro&immutable=1`) çıkarıldı. Kaynak veritabanları değiştirilmedi. Her dosyada kaynak veritabanının göreli yolu ve SHA256 değeri vardır (`source_database`, `source_database_sha256`).

Günlükler yalnızca **kaydedilmiş yapılandırılmış çıktıları ve gözlemlenebilir kararları** içerir. Gizli model akıl yürütmesi kaydedilmedi ve üretilmedi.

## Örnekler

| Dosya | Senaryo | Deney | Benchmark | Model | Sistem | Sonuç |
|---|---|---|---|---|---|---|
| `A1_successful_synthetic_repair.json` | Başarılı sentetik onarım (ilk denemede) | 7D-2 `model-comparison-v1-1` | shpa-bench 1.0.0, `ast-02-operator-precedence` | 7B | context v2, patch-v2, YD | VERIFIED (1 yama denemesi) |
| `A2_failed_real_world_repair.json` | Başarısız gerçek dünya onarımı | Final pilot r3, kol C | shpa-validation 1.0.0, `parse-microsecond-precision` (geliştirme vakası) | 7B | context v4, analysis-v2, safe-v2, istem bütçesi | FAILED: 3 denemede yama uygulandı, testler başarısız |
| `A3_security_rejection.json` | Güvenlik reddi | 7D-2 `model-comparison-v1-1` | shpa-bench 1.0.0, `ast-01-off-by-one-range` | 7B | context v2, patch-v2, YD | FAILED: son ret `test_file_forbidden` (test dosyası değiştirme) |
| `A4_classifier_fail_closed.json` | fail-closed: sınıflandırıcı reddi | Final pilot r3, kol A | shpa-validation 1.0.0, `schema-tuple-key-message` | 3B | context v2, patch-v2 | UNSUPPORTED: LLM çağrısı yapılmadı |
| `A5_prompt_budget_refusal.json` | Kaynak kısıtı: istem bütçesi | Final değerlendirme r3, kol C | shpa-validation 2.1.0, `pyasn1-…` | 3B | context v4, analysis-v2, safe-v2, istem bütçesi | FAILED (`prompt_budget_exceeded`, 6291 > 6144); LLM çağrısı yapılmadı |

Her dosyanın alanları:

- `experiment_id`, `benchmark`, `run_id`, `trial` (model, strateji, tekrar);
- `system_version`: arşivdeki `experiment_runs.config` içeriği; `config_sha256` ve `git_commit` dahil;
- `analysis_records`: analiz çıktısı;
- `patch_attempts`: yama önerileri ve güvenlik kararları;
- `test_records`: Docker test sonuçları;
- `repair_outcome`, `run`: nihai durum.

Özet dizin: `agent_logs_index.json`.

## Seçim gerekçesi

Örnekler brief'teki beş senaryoyu karşılayacak biçimde, senaryoya uyan kayıtlar arasından seçildi. Başarı oranını temsil etmezler; oranlar için `data/verified_metrics.csv` kullanılmalıdır. A2 bir geliştirme vakasıdır; bağımsız değerlendirme vakası değildir.

## Anonimleştirme

`build_appendix.py` içindeki `Anon` sınıfı her metin alanına şu kuralları uygular:

| Desen | Yerine |
|---|---|
| Windows/Unix kullanıcı dizini yolları (`X:\Users\…`, `/home/…`, `/c/Users/…`) ve proje kök yolu | `<LOCAL_PATH>` |
| E-posta adresleri | `<EMAIL>` |
| GitHub tokenları (`ghp_`, `gho_`, `github_pat_` …) ve `sk-`/`pk-` anahtarları | `<TOKEN>` |
| Yerel kullanıcı adı | `<USER>` |
| 4000 karakterden uzun alanlar | kısaltma notuyla kesilir |

**Sonuç:** beş dosyanın hiçbirinde değiştirme ya da kısaltma gerekmedi (her dosyadaki `anonymisation` alanı: `replacements = {}`, `truncated_fields = 0`). Kayıtlarda bu desenlere uyan içerik bulunmadı. Paket düzeyindeki hassas bilgi taraması `14_final_validation.md` içindedir.
